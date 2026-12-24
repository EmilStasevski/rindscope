//! Fixed-size hashed abundance profile of canonical k-mers.
//!
//! Counting every distinct 21-mer exactly would need a hash map that grows with the data. Hashing
//! into a fixed number of bins keeps memory flat and the feature space the same width for every
//! sample, which is what a model needs. The cost is collisions, which [`Sketch::bits`] trades
//! against memory.

use crate::kmer::{canonical_kmers, Canonical};
use std::hash::{BuildHasher, Hasher};

/// A hashed k-mer abundance profile with `2^bits` bins.
#[derive(Debug, Clone)]
pub struct Sketch {
    k: usize,
    bits: u32,
    counts: Vec<u32>,
    total_kmers: u64,
    /// K-mer windows skipped because they contained an ambiguous base.
    skipped_windows: u64,
    hasher: ahash::RandomState,
}

/// Statistics worth reporting next to a profile, so the numbers can be sanity-checked.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SketchStats {
    pub k: usize,
    pub bits: u32,
    pub bins: usize,
    pub occupied_bins: usize,
    pub total_kmers: u64,
    pub skipped_windows: u64,
}

impl SketchStats {
    /// Share of bins that hold at least one k-mer. Near 1.0 means the sketch is saturated and
    /// collisions are destroying signal, so `bits` should go up.
    #[must_use]
    pub fn load_factor(&self) -> f64 {
        if self.bins == 0 {
            0.0
        } else {
            self.occupied_bins as f64 / self.bins as f64
        }
    }
}

impl Sketch {
    /// A sketch over `2^bits` bins counting canonical k-mers of length `k`.
    ///
    /// The hash is seeded deterministically, not randomly: two runs of the pipeline must put a
    /// k-mer in the same bin, or profiles from different days would not be comparable.
    ///
    /// # Panics
    /// If `k` is outside `1..=32`, or `bits` outside `1..=32`.
    #[must_use]
    pub fn new(k: usize, bits: u32) -> Self {
        assert!(k > 0 && k <= crate::kmer::MAX_K, "k must be in 1..=32");
        assert!(bits > 0 && bits <= 32, "bits must be in 1..=32");
        Self {
            k,
            bits,
            counts: vec![0; 1usize << bits],
            total_kmers: 0,
            skipped_windows: 0,
            hasher: deterministic_hasher(),
        }
    }

    #[must_use]
    pub fn k(&self) -> usize {
        self.k
    }

    #[must_use]
    pub fn bits(&self) -> u32 {
        self.bits
    }

    #[must_use]
    pub fn counts(&self) -> &[u32] {
        &self.counts
    }

    /// The bin a canonical k-mer falls in. Deterministic across runs and machines.
    #[inline]
    #[must_use]
    pub fn bin_of(&self, kmer: Canonical) -> usize {
        let mut h = self.hasher.build_hasher();
        h.write_u64(kmer.0);
        // Take the high bits: ahash's low bits are fine too, but the high ones are the
        // best-mixed part of the 64-bit output for any power-of-two mask.
        (h.finish() >> (64 - self.bits)) as usize
    }

    /// Add every canonical k-mer of one read.
    pub fn add_sequence(&mut self, seq: &[u8]) {
        if seq.len() < self.k {
            return;
        }
        let windows = (seq.len() - self.k + 1) as u64;
        let mut counted = 0u64;
        for kmer in canonical_kmers(seq, self.k) {
            let bin = self.bin_of(kmer);
            self.counts[bin] = self.counts[bin].saturating_add(1);
            counted += 1;
        }
        self.total_kmers += counted;
        self.skipped_windows += windows - counted;
    }

    /// Fold another sketch of the same shape into this one.
    ///
    /// # Panics
    /// If the two sketches disagree on `k` or `bits`: summing profiles of different shapes would
    /// silently produce nonsense.
    pub fn merge(&mut self, other: &Sketch) {
        assert_eq!(self.k, other.k, "cannot merge sketches with different k");
        assert_eq!(
            self.bits, other.bits,
            "cannot merge sketches with different bits"
        );
        for (a, b) in self.counts.iter_mut().zip(other.counts.iter()) {
            *a = a.saturating_add(*b);
        }
        self.total_kmers += other.total_kmers;
        self.skipped_windows += other.skipped_windows;
    }

    #[must_use]
    pub fn stats(&self) -> SketchStats {
        SketchStats {
            k: self.k,
            bits: self.bits,
            bins: self.counts.len(),
            occupied_bins: self.counts.iter().filter(|&&c| c > 0).count(),
            total_kmers: self.total_kmers,
            skipped_windows: self.skipped_windows,
        }
    }

    /// Non-empty bins as `(bin, count)`, for sparse output.
    ///
    /// `min_count` drops bins at or below the threshold. A single-copy 21-mer in amplicon data is
    /// usually a sequencing error: one wrong base invents up to k novel k-mers, so `min_count = 2`
    /// removes most of that noise. It also discards genuinely rare organisms, which is a real
    /// trade-off and the reason the default is exposed rather than hidden.
    pub fn nonzero(&self, min_count: u32) -> impl Iterator<Item = (u32, u32)> + '_ {
        self.counts
            .iter()
            .enumerate()
            .filter(move |(_, &c)| c >= min_count.max(1))
            .map(|(i, &c)| (i as u32, c))
    }
}

/// A hasher with a fixed seed, so binning is reproducible.
fn deterministic_hasher() -> ahash::RandomState {
    ahash::RandomState::with_seeds(
        0x5269_6e64_7363_6f70, // "Rindscop"
        0x6500_0000_0000_0001,
        0x0123_4567_89ab_cdef,
        0xfedc_ba98_7654_3210,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::kmer::reverse_complement;

    #[test]
    fn counts_every_window_of_a_clean_read() {
        let mut s = Sketch::new(4, 10);
        s.add_sequence(b"ACGTACGTAC"); // 7 windows
        let stats = s.stats();
        assert_eq!(stats.total_kmers, 7);
        assert_eq!(stats.skipped_windows, 0);
        assert_eq!(s.counts().iter().map(|&c| u64::from(c)).sum::<u64>(), 7);
    }

    #[test]
    fn reports_windows_skipped_for_ambiguity() {
        let mut s = Sketch::new(4, 10);
        s.add_sequence(b"ACGTACGNACGTACG"); // 12 windows, 8 countable
        let stats = s.stats();
        assert_eq!(stats.total_kmers, 8);
        assert_eq!(stats.skipped_windows, 4);
    }

    #[test]
    fn a_read_shorter_than_k_contributes_nothing() {
        let mut s = Sketch::new(21, 10);
        s.add_sequence(b"ACGTACG");
        assert_eq!(s.stats().total_kmers, 0);
        assert_eq!(s.stats().occupied_bins, 0);
    }

    #[test]
    fn profile_is_identical_for_a_read_and_its_reverse_complement() {
        let seq = b"ACGGTTACGATCGATTACAGGTCATTGACC";
        let rc = reverse_complement(seq).unwrap();
        let mut a = Sketch::new(21, 12);
        let mut b = Sketch::new(21, 12);
        a.add_sequence(seq);
        b.add_sequence(&rc);
        assert_eq!(
            a.counts(),
            b.counts(),
            "the profile must not depend on the strand"
        );
    }

    #[test]
    fn binning_is_stable_across_instances() {
        let a = Sketch::new(21, 20);
        let b = Sketch::new(21, 20);
        for kmer in canonical_kmers(b"ACGGTTACGATCGATTACAGGTCATTGACC", 21) {
            assert_eq!(a.bin_of(kmer), b.bin_of(kmer));
        }
    }

    #[test]
    fn merge_sums_counts_and_totals() {
        let seq = b"ACGTACGTACGTACGTACGTACGT";
        let mut a = Sketch::new(8, 10);
        let mut b = Sketch::new(8, 10);
        a.add_sequence(seq);
        b.add_sequence(seq);
        let expected: Vec<u32> = a.counts().iter().map(|&c| c * 2).collect();
        a.merge(&b);
        assert_eq!(a.counts(), expected.as_slice());
        assert_eq!(a.stats().total_kmers, 2 * b.stats().total_kmers);
    }

    #[test]
    #[should_panic(expected = "different k")]
    fn merge_refuses_a_different_k() {
        let mut a = Sketch::new(8, 10);
        let b = Sketch::new(9, 10);
        a.merge(&b);
    }

    #[test]
    #[should_panic(expected = "different bits")]
    fn merge_refuses_a_different_width() {
        let mut a = Sketch::new(8, 10);
        let b = Sketch::new(8, 11);
        a.merge(&b);
    }

    #[test]
    fn nonzero_applies_the_minimum_count() {
        let mut s = Sketch::new(4, 8);
        s.add_sequence(b"AAAAAAAA"); // AAAA appears 5 times in one bin
        s.add_sequence(b"ACGTACG"); // several bins once each
        let kept: Vec<_> = s.nonzero(2).collect();
        assert!(kept.iter().all(|&(_, c)| c >= 2));
        assert!(
            kept.len() < s.nonzero(1).count(),
            "singletons should be dropped"
        );
    }

    #[test]
    fn load_factor_reports_saturation() {
        let mut s = Sketch::new(4, 4); // only 16 bins
        for _ in 0..50 {
            s.add_sequence(b"ACGTTGCAACGTTGCAACGT");
        }
        let lf = s.stats().load_factor();
        assert!((0.0..=1.0).contains(&lf));
    }

    use crate::kmer::canonical_kmers;
}
