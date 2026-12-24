//! Streaming canonical k-mer sketching for rindscope.
//!
//! The hot path of the pipeline: FASTQ in, a fixed-width hashed abundance profile out, with peak
//! memory independent of the input size.
//!
//! ```
//! use rindkmer::{Sketch, canonical_kmers};
//!
//! let mut sketch = Sketch::new(21, 12);
//! sketch.add_sequence(b"ACGTACGTACGTACGTACGTACGT");
//! assert_eq!(sketch.stats().total_kmers, 4);
//!
//! // A k-mer and its reverse complement are one feature.
//! let forward: Vec<_> = canonical_kmers(b"ACGTACGTACGTACGTACGTACGT", 21).collect();
//! let reverse: Vec<_> = canonical_kmers(b"ACGTACGTACGTACGTACGTACGT", 21).collect();
//! assert_eq!(forward, reverse);
//! ```

pub mod kmer;
pub mod output;
pub mod qc;
pub mod reads;
pub mod sketch;

pub use kmer::{
    canonical_kmers, decode_kmer, reverse_complement, Canonical, CanonicalKmers, MAX_K,
};
pub use output::{profile_schema, ProfileWriter};
pub use qc::{mask_low_quality, mean_quality, DEFAULT_MIN_QUALITY};
pub use reads::{
    sketch_file, sketch_file_with, sketch_files, sketch_files_with, FileSummary, Parallelism,
    QualityFilter, SketchError,
};
pub use sketch::{Sketch, SketchStats};
