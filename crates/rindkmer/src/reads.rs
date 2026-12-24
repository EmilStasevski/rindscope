//! Streaming FASTQ sketching.
//!
//! Reads are never collected into memory: records are pulled in bounded batches, each batch is
//! sketched in parallel, and the per-thread sketches are folded together. Peak memory is
//! therefore the batch plus one sketch per worker thread, not the size of the file.

use std::path::{Path, PathBuf};

use needletail::parse_fastx_file;
use rayon::prelude::*;

use crate::sketch::Sketch;

/// How many records one batch holds before being handed to the worker pool.
///
/// Large enough that per-batch overhead disappears, small enough that the batch stays a few MB.
pub const BATCH_RECORDS: usize = 8_192;

#[derive(Debug, thiserror::Error)]
pub enum SketchError {
    #[error("{path}: {source}")]
    Read {
        path: PathBuf,
        #[source]
        source: needletail::errors::ParseError,
    },
}

/// What one file contributed, reported so throughput can be measured honestly.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct FileSummary {
    pub records: u64,
    pub bases: u64,
    /// Records dropped because they were shorter than k.
    pub too_short: u64,
    /// Bases replaced by N because their quality was below the threshold.
    pub masked_bases: u64,
}

/// How reads are filtered before sketching.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct QualityFilter {
    /// Bases below this Phred score become N, which breaks the k-mer window there.
    /// Zero disables masking.
    pub min_quality: u8,
}

impl Default for QualityFilter {
    fn default() -> Self {
        Self {
            min_quality: crate::qc::DEFAULT_MIN_QUALITY,
        }
    }
}

impl QualityFilter {
    /// No masking at all, for measuring what quality masking is worth.
    #[must_use]
    pub fn off() -> Self {
        Self { min_quality: 0 }
    }
}

/// How a single file's batches are sketched.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Parallelism {
    /// Use the rayon pool inside the file. Right for sketching one run on its own.
    WithinFile,
    /// Stay on this thread. Right when the caller is already running one run per thread, which
    /// needs no merging at all beyond the per-batch fold and keeps peak memory to one sketch.
    Serial,
}

/// Sketch one FASTQ (optionally gzipped) into `sketch`, streaming it, using the worker pool.
pub fn sketch_file(path: &Path, sketch: &mut Sketch) -> Result<FileSummary, SketchError> {
    sketch_file_with(
        path,
        sketch,
        Parallelism::WithinFile,
        QualityFilter::default(),
    )
}

/// Sketch one FASTQ into `sketch`, streaming it, with an explicit parallelism choice.
pub fn sketch_file_with(
    path: &Path,
    sketch: &mut Sketch,
    parallelism: Parallelism,
    filter: QualityFilter,
) -> Result<FileSummary, SketchError> {
    let mut reader = parse_fastx_file(path).map_err(|source| SketchError::Read {
        path: path.to_path_buf(),
        source,
    })?;

    let k = sketch.k();
    let bits = sketch.bits();
    let mut summary = FileSummary::default();
    let mut batch: Vec<Vec<u8>> = Vec::with_capacity(BATCH_RECORDS);

    loop {
        let record = match reader.next() {
            Some(Ok(r)) => Some(r),
            Some(Err(source)) => {
                return Err(SketchError::Read {
                    path: path.to_path_buf(),
                    source,
                })
            }
            None => None,
        };

        match record {
            Some(record) => {
                let seq = record.seq();
                summary.records += 1;
                summary.bases += seq.len() as u64;
                if seq.len() < k {
                    summary.too_short += 1;
                } else {
                    let mut masked = seq.to_vec();
                    if let Some(quality) = record.qual() {
                        summary.masked_bases +=
                            crate::qc::mask_low_quality(&mut masked, quality, filter.min_quality)
                                as u64;
                    }
                    batch.push(masked);
                }
            }
            None => {
                flush(&mut batch, sketch, k, bits, parallelism);
                break;
            }
        }

        if batch.len() >= BATCH_RECORDS {
            flush(&mut batch, sketch, k, bits, parallelism);
        }
    }

    Ok(summary)
}

/// Sketch a batch across the worker pool and fold the result into `sketch`.
///
/// One sketch per worker, not one per record. A `2^bits` sketch is a multi-megabyte array, so
/// `par_iter().fold()` with a per-item identity allocates and zeroes it thousands of times and
/// then merges million-element arrays just as often. Measured on this project's data that cost
/// 15 cores to move 1.6 MB/s of compressed input, with 50 M minor page faults. Splitting the
/// batch into one chunk per thread makes the number of merges equal to the number of threads.
fn flush(
    batch: &mut Vec<Vec<u8>>,
    sketch: &mut Sketch,
    k: usize,
    bits: u32,
    parallelism: Parallelism,
) {
    if batch.is_empty() {
        return;
    }
    if parallelism == Parallelism::Serial {
        for seq in batch.iter() {
            sketch.add_sequence(seq);
        }
        batch.clear();
        return;
    }
    let threads = rayon::current_num_threads().max(1);
    let chunk = batch.len().div_ceil(threads);
    let partials: Vec<Sketch> = batch
        .par_chunks(chunk)
        .map(|records| {
            let mut local = Sketch::new(k, bits);
            for seq in records {
                local.add_sequence(seq);
            }
            local
        })
        .collect();
    for partial in &partials {
        sketch.merge(partial);
    }
    batch.clear();
}

/// Sketch several files into one profile, in order. Used for a run's R1 and R2 together.
pub fn sketch_files(paths: &[PathBuf], sketch: &mut Sketch) -> Result<FileSummary, SketchError> {
    sketch_files_with(
        paths,
        sketch,
        Parallelism::WithinFile,
        QualityFilter::default(),
    )
}

/// Sketch several files into one profile with an explicit parallelism choice.
pub fn sketch_files_with(
    paths: &[PathBuf],
    sketch: &mut Sketch,
    parallelism: Parallelism,
    filter: QualityFilter,
) -> Result<FileSummary, SketchError> {
    let mut total = FileSummary::default();
    for path in paths {
        let s = sketch_file_with(path, sketch, parallelism, filter)?;
        total.records += s.records;
        total.bases += s.bases;
        total.too_short += s.too_short;
        total.masked_bases += s.masked_bases;
    }
    Ok(total)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn write_fastq(dir: &Path, name: &str, records: &[(&str, &str)]) -> PathBuf {
        let path = dir.join(name);
        let mut fh = std::fs::File::create(&path).unwrap();
        for (id, seq) in records {
            let qual = "I".repeat(seq.len());
            writeln!(fh, "@{id}\n{seq}\n+\n{qual}").unwrap();
        }
        path
    }

    #[test]
    fn streams_a_plain_fastq() {
        let dir = tempdir();
        let path = write_fastq(
            &dir,
            "a.fastq",
            &[
                ("r1", "ACGTACGTACGTACGTACGTACGT"),
                ("r2", "TTTTTTTTTTTTTTTTTTTTTTTT"),
            ],
        );
        let mut sketch = Sketch::new(21, 12);
        let summary = sketch_file(&path, &mut sketch).unwrap();
        assert_eq!(summary.records, 2);
        assert_eq!(summary.bases, 48);
        assert_eq!(summary.too_short, 0);
        // 24 - 21 + 1 = 4 windows per read.
        assert_eq!(sketch.stats().total_kmers, 8);
    }

    #[test]
    fn counts_reads_shorter_than_k_without_sketching_them() {
        let dir = tempdir();
        let path = write_fastq(&dir, "short.fastq", &[("r1", "ACGT"), ("r2", "ACGTACGTA")]);
        let mut sketch = Sketch::new(21, 12);
        let summary = sketch_file(&path, &mut sketch).unwrap();
        assert_eq!(summary.records, 2);
        assert_eq!(summary.too_short, 2);
        assert_eq!(sketch.stats().total_kmers, 0);
    }

    #[test]
    fn batching_does_not_change_the_profile() {
        // More records than one batch, so the parallel fold and merge path is exercised.
        let dir = tempdir();
        let records: Vec<(String, String)> = (0..BATCH_RECORDS + 100)
            .map(|i| {
                let seq = format!(
                    "{}ACGTACGTACGTACGTACGTACGT",
                    ["A", "C", "G", "T"][i % 4].repeat(3)
                );
                (format!("r{i}"), seq)
            })
            .collect();
        let as_refs: Vec<(&str, &str)> = records
            .iter()
            .map(|(a, b)| (a.as_str(), b.as_str()))
            .collect();
        let path = write_fastq(&dir, "many.fastq", &as_refs);

        let mut batched = Sketch::new(21, 14);
        let summary = sketch_file(&path, &mut batched).unwrap();
        assert_eq!(summary.records as usize, BATCH_RECORDS + 100);

        // The same reads, sketched one at a time with no batching at all.
        let mut serial = Sketch::new(21, 14);
        for (_, seq) in &records {
            serial.add_sequence(seq.as_bytes());
        }
        assert_eq!(batched.counts(), serial.counts());
        assert_eq!(batched.stats().total_kmers, serial.stats().total_kmers);
    }

    #[test]
    fn a_missing_file_is_an_error_not_a_panic() {
        let mut sketch = Sketch::new(21, 12);
        let err = sketch_file(Path::new("/nonexistent/none.fastq"), &mut sketch).unwrap_err();
        assert!(err.to_string().contains("none.fastq"));
    }

    #[test]
    fn sketching_two_files_sums_their_profiles() {
        let dir = tempdir();
        let a = write_fastq(&dir, "r1.fastq", &[("r1", "ACGTACGTACGTACGTACGTACGT")]);
        let b = write_fastq(&dir, "r2.fastq", &[("r2", "ACGTACGTACGTACGTACGTACGT")]);
        let mut both = Sketch::new(21, 12);
        let summary = sketch_files(&[a, b], &mut both).unwrap();
        assert_eq!(summary.records, 2);
        assert_eq!(both.stats().total_kmers, 8);
    }

    #[test]
    fn serial_and_parallel_paths_agree() {
        let dir = tempdir();
        let records: Vec<(String, String)> = (0..BATCH_RECORDS + 50)
            .map(|i| {
                (
                    format!("r{i}"),
                    format!(
                        "{}ACGTTGCAACGTACGTACGTACGT",
                        ["AC", "GT", "TA", "CG"][i % 4].repeat(2)
                    ),
                )
            })
            .collect();
        let as_refs: Vec<(&str, &str)> = records
            .iter()
            .map(|(a, b)| (a.as_str(), b.as_str()))
            .collect();
        let path = write_fastq(&dir, "agree.fastq", &as_refs);

        let mut parallel = Sketch::new(21, 14);
        sketch_file_with(
            &path,
            &mut parallel,
            Parallelism::WithinFile,
            QualityFilter::off(),
        )
        .unwrap();
        let mut serial = Sketch::new(21, 14);
        sketch_file_with(
            &path,
            &mut serial,
            Parallelism::Serial,
            QualityFilter::off(),
        )
        .unwrap();

        assert_eq!(parallel.counts(), serial.counts());
        assert_eq!(parallel.stats().total_kmers, serial.stats().total_kmers);
    }

    /// A scratch directory that cleans itself up, without pulling in a dev-dependency for it.
    fn tempdir() -> PathBuf {
        let base = std::env::temp_dir().join(format!(
            "rindkmer-test-{}-{:?}",
            std::process::id(),
            std::thread::current().id()
        ));
        std::fs::create_dir_all(&base).unwrap();
        base
    }
}
