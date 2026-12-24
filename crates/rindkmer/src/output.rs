//! Parquet output for sparse k-mer profiles.
//!
//! The profile is written long and sparse: one row per occupied bin, carrying the run it belongs
//! to. A 2^20-wide dense profile for every sample would be mostly zeros for amplicon data, where
//! one gene region is amplified and the k-mer diversity is low relative to the feature space.

use std::fs::File;
use std::path::Path;
use std::sync::Arc;

use arrow::array::{ArrayRef, StringArray, UInt32Array};
use arrow::datatypes::{DataType, Field, Schema};
use arrow::record_batch::RecordBatch;
use parquet::arrow::ArrowWriter;
use parquet::basic::{Compression, ZstdLevel};
use parquet::file::properties::WriterProperties;

use crate::sketch::Sketch;

/// Columns of `profiles.parquet`.
#[must_use]
pub fn profile_schema() -> Arc<Schema> {
    Arc::new(Schema::new(vec![
        Field::new("run_accession", DataType::Utf8, false),
        Field::new("bin", DataType::UInt32, false),
        Field::new("count", DataType::UInt32, false),
    ]))
}

/// Writes sparse profiles, one run at a time, without holding them all in memory.
pub struct ProfileWriter {
    writer: ArrowWriter<File>,
    schema: Arc<Schema>,
    rows_written: u64,
}

impl ProfileWriter {
    /// Create a Parquet file for profiles. The k-mer settings go into the file's key-value
    /// metadata, so a profile can never be read back without knowing how it was built.
    pub fn create(path: &Path, k: usize, bits: u32, min_count: u32) -> anyhow::Result<Self> {
        let schema = profile_schema();
        let props = WriterProperties::builder()
            .set_compression(Compression::ZSTD(ZstdLevel::try_new(3)?))
            .set_key_value_metadata(Some(vec![
                kv("rindkmer.k", &k.to_string()),
                kv("rindkmer.bits", &bits.to_string()),
                kv("rindkmer.min_count", &min_count.to_string()),
                kv("rindkmer.version", env!("CARGO_PKG_VERSION")),
            ]))
            .build();
        let file = File::create(path)?;
        Ok(Self {
            writer: ArrowWriter::try_new(file, schema.clone(), Some(props))?,
            schema,
            rows_written: 0,
        })
    }

    /// Append one run's occupied bins. Returns how many rows were written for it.
    pub fn write_profile(
        &mut self,
        run_accession: &str,
        sketch: &Sketch,
        min_count: u32,
    ) -> anyhow::Result<u64> {
        let (bins, counts): (Vec<u32>, Vec<u32>) = sketch.nonzero(min_count).unzip();
        if bins.is_empty() {
            return Ok(0);
        }
        let n = bins.len();
        let runs = StringArray::from(vec![run_accession; n]);
        let batch = RecordBatch::try_new(
            self.schema.clone(),
            vec![
                Arc::new(runs) as ArrayRef,
                Arc::new(UInt32Array::from(bins)) as ArrayRef,
                Arc::new(UInt32Array::from(counts)) as ArrayRef,
            ],
        )?;
        self.writer.write(&batch)?;
        self.rows_written += n as u64;
        Ok(n as u64)
    }

    #[must_use]
    pub fn rows_written(&self) -> u64 {
        self.rows_written
    }

    /// Finish the file. Dropping the writer without calling this leaves the footer unwritten.
    pub fn finish(self) -> anyhow::Result<u64> {
        let rows = self.rows_written;
        self.writer.close()?;
        Ok(rows)
    }
}

fn kv(key: &str, value: &str) -> parquet::file::metadata::KeyValue {
    parquet::file::metadata::KeyValue {
        key: key.to_string(),
        value: Some(value.to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use parquet::file::reader::{FileReader, SerializedFileReader};

    fn scratch(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("rindkmer-out-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        dir.join(name)
    }

    #[test]
    fn writes_rows_and_records_how_it_was_built() {
        let path = scratch("profiles.parquet");
        let mut sketch = Sketch::new(21, 12);
        sketch.add_sequence(b"ACGTACGTACGTACGTACGTACGTACGTTGCA");

        let mut w = ProfileWriter::create(&path, 21, 12, 1).unwrap();
        let rows = w.write_profile("ERR000001", &sketch, 1).unwrap();
        assert!(rows > 0);
        assert_eq!(w.finish().unwrap(), rows);

        let reader = SerializedFileReader::new(File::open(&path).unwrap()).unwrap();
        let meta = reader.metadata().file_metadata();
        assert_eq!(meta.num_rows() as u64, rows);
        let kvs = meta.key_value_metadata().expect("metadata must be present");
        let get = |key: &str| {
            kvs.iter()
                .find(|kv| kv.key == key)
                .and_then(|kv| kv.value.clone())
                .unwrap()
        };
        assert_eq!(get("rindkmer.k"), "21");
        assert_eq!(get("rindkmer.bits"), "12");
        assert_eq!(get("rindkmer.min_count"), "1");
    }

    #[test]
    fn an_empty_profile_writes_no_rows() {
        let path = scratch("empty.parquet");
        let sketch = Sketch::new(21, 12);
        let mut w = ProfileWriter::create(&path, 21, 12, 1).unwrap();
        assert_eq!(w.write_profile("ERR000002", &sketch, 1).unwrap(), 0);
        assert_eq!(w.finish().unwrap(), 0);
    }

    #[test]
    fn several_runs_land_in_one_file() {
        let path = scratch("many.parquet");
        let mut a = Sketch::new(8, 10);
        a.add_sequence(b"ACGTACGTACGTACGT");
        let mut b = Sketch::new(8, 10);
        b.add_sequence(b"TTGCAATTGCAATTGC");

        let mut w = ProfileWriter::create(&path, 8, 10, 1).unwrap();
        let ra = w.write_profile("ERR1", &a, 1).unwrap();
        let rb = w.write_profile("ERR2", &b, 1).unwrap();
        let total = w.finish().unwrap();
        assert_eq!(total, ra + rb);

        let reader = SerializedFileReader::new(File::open(&path).unwrap()).unwrap();
        assert_eq!(reader.metadata().file_metadata().num_rows() as u64, total);
    }
}
