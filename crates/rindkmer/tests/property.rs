//! Property tests for the invariants a k-mer sketch has to hold for any input.
//!
//! These are the properties the GPU path in milestone 6 must also satisfy, which is the point of
//! writing them against the public API rather than the internals.

use proptest::prelude::*;
use rindkmer::{canonical_kmers, decode_kmer, reverse_complement, Sketch};

/// Sequences over ACGT only.
fn clean_dna(max_len: usize) -> impl Strategy<Value = Vec<u8>> {
    prop::collection::vec(
        prop::sample::select(vec![b'A', b'C', b'G', b'T']),
        0..max_len,
    )
}

/// Sequences that may contain ambiguous bases, as real reads do.
fn messy_dna(max_len: usize) -> impl Strategy<Value = Vec<u8>> {
    prop::collection::vec(
        prop::sample::select(vec![b'A', b'C', b'G', b'T', b'N', b'a', b'c', b'g', b't']),
        0..max_len,
    )
}

proptest! {
    /// The canonical form cannot depend on which strand the read came off.
    #[test]
    fn strand_does_not_change_the_kmer_multiset(seq in clean_dna(120), k in 1usize..32) {
        let rc = reverse_complement(&seq).expect("clean DNA has a reverse complement");
        let mut forward: Vec<u64> = canonical_kmers(&seq, k).map(|c| c.0).collect();
        let mut reverse: Vec<u64> = canonical_kmers(&rc, k).map(|c| c.0).collect();
        forward.sort_unstable();
        reverse.sort_unstable();
        prop_assert_eq!(forward, reverse);
    }

    /// A clean sequence yields exactly one k-mer per window, and none when it is too short.
    #[test]
    fn window_count_is_exact(seq in clean_dna(120), k in 1usize..32) {
        let expected = seq.len().saturating_sub(k - 1) * usize::from(seq.len() >= k);
        prop_assert_eq!(canonical_kmers(&seq, k).count(), expected);
    }

    /// An ambiguous base may only ever remove windows, never add or alter them.
    #[test]
    fn ambiguity_only_removes_windows(seq in messy_dna(120), k in 1usize..32) {
        let counted = canonical_kmers(&seq, k).count();
        let windows = seq.len().saturating_sub(k - 1) * usize::from(seq.len() >= k);
        prop_assert!(counted <= windows);
    }

    /// Every canonical code must decode to either the k-mer or its reverse complement.
    #[test]
    fn canonical_codes_decode_to_one_of_the_two_strands(seq in clean_dna(60), k in 1usize..16) {
        prop_assume!(seq.len() >= k);
        for (i, canon) in canonical_kmers(&seq, k).enumerate() {
            let window = &seq[i..i + k];
            let decoded = decode_kmer(canon.0, k);
            let rc = reverse_complement(window).unwrap();
            prop_assert!(
                decoded == window || decoded == rc.as_slice(),
                "decoded {:?} is neither {:?} nor its reverse complement",
                String::from_utf8_lossy(&decoded),
                String::from_utf8_lossy(window),
            );
        }
    }

    /// Counts in the sketch must account for exactly the k-mers that were added.
    #[test]
    fn counts_sum_to_the_kmers_counted(seqs in prop::collection::vec(messy_dna(80), 0..20)) {
        let mut sketch = Sketch::new(11, 12);
        for seq in &seqs {
            sketch.add_sequence(seq);
        }
        let stats = sketch.stats();
        let summed: u64 = sketch.counts().iter().map(|&c| u64::from(c)).sum();
        prop_assert_eq!(summed, stats.total_kmers);
        prop_assert!(stats.occupied_bins <= stats.bins);
    }

    /// Merging is how the parallel path combines work, so it must equal sketching in one pass.
    #[test]
    fn merging_equals_sketching_together(
        left in prop::collection::vec(clean_dna(80), 0..10),
        right in prop::collection::vec(clean_dna(80), 0..10),
    ) {
        let mut a = Sketch::new(11, 12);
        let mut b = Sketch::new(11, 12);
        let mut together = Sketch::new(11, 12);
        for seq in &left {
            a.add_sequence(seq);
            together.add_sequence(seq);
        }
        for seq in &right {
            b.add_sequence(seq);
            together.add_sequence(seq);
        }
        a.merge(&b);
        prop_assert_eq!(a.counts(), together.counts());
        prop_assert_eq!(a.stats().total_kmers, together.stats().total_kmers);
    }

    /// Order cannot matter: the pool hands batches back in whatever order they finish.
    #[test]
    fn sketching_is_order_independent(seqs in prop::collection::vec(clean_dna(80), 0..15)) {
        let mut forward = Sketch::new(11, 12);
        for seq in &seqs {
            forward.add_sequence(seq);
        }
        let mut backward = Sketch::new(11, 12);
        for seq in seqs.iter().rev() {
            backward.add_sequence(seq);
        }
        prop_assert_eq!(forward.counts(), backward.counts());
    }

    /// A wider sketch cannot occupy fewer bins than a narrower one for the same input.
    #[test]
    fn more_bits_never_means_more_collisions(seqs in prop::collection::vec(clean_dna(80), 1..10)) {
        let occupied = |bits| {
            let mut s = Sketch::new(11, bits);
            for seq in &seqs {
                s.add_sequence(seq);
            }
            s.stats().occupied_bins
        };
        prop_assert!(occupied(14) >= occupied(8));
    }
}
