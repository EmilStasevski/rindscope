//! Quality masking, the cheapest defence against error-driven k-mer inflation.
//!
//! A single wrong base invents up to `k` k-mers that exist in no genome. On a 2 x 251 bp MiSeq
//! amplicon run that is millions of spurious features per sample, which is what saturated the
//! hashed sketch: measured load factors were 94-99.7% at 2^20 bins (see `docs/results.md`).
//!
//! Masking a low-quality base to `N` makes [`crate::kmer::CanonicalKmers`] break its window there,
//! so no k-mer spanning a doubtful base is ever counted. This discards real sequence too, which is
//! the trade-off, and is why the threshold is a parameter rather than a constant.

/// Phred offset for Illumina FASTQ (Phred+33). Older Phred+64 data would need converting first.
pub const PHRED_OFFSET: u8 = 33;

/// Quality below which a base is treated as unreadable. Q20 is a 1-in-100 error rate.
pub const DEFAULT_MIN_QUALITY: u8 = 20;

/// Phred score of one quality character.
#[inline]
#[must_use]
pub fn phred(quality_char: u8) -> u8 {
    quality_char.saturating_sub(PHRED_OFFSET)
}

/// Replace every base whose quality is below `min_quality` with `N`, in place.
///
/// `seq` and `quality` must be the same length; a shorter quality string leaves the remaining
/// bases untouched rather than panicking, because a truncated record should not take down a run.
pub fn mask_low_quality(seq: &mut [u8], quality: &[u8], min_quality: u8) -> usize {
    if min_quality == 0 {
        return 0;
    }
    let mut masked = 0;
    for (base, &q) in seq.iter_mut().zip(quality.iter()) {
        if phred(q) < min_quality {
            *base = b'N';
            masked += 1;
        }
    }
    masked
}

/// Mean Phred score of a read, for reporting rather than filtering.
#[must_use]
pub fn mean_quality(quality: &[u8]) -> f64 {
    if quality.is_empty() {
        return 0.0;
    }
    let total: u64 = quality.iter().map(|&q| u64::from(phred(q))).sum();
    total as f64 / quality.len() as f64
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{canonical_kmers, Sketch};

    #[test]
    fn phred_decodes_illumina_quality_characters() {
        assert_eq!(phred(b'!'), 0);
        assert_eq!(phred(b'5'), 20);
        assert_eq!(phred(b'I'), 40);
    }

    #[test]
    fn masks_only_bases_below_the_threshold() {
        let mut seq = b"ACGTACGT".to_vec();
        //                 Q40 Q40 Q40 Q40 Q0  Q0  Q40 Q40
        let quality = b"IIII!!II";
        let masked = mask_low_quality(&mut seq, quality, 20);
        assert_eq!(masked, 2);
        assert_eq!(&seq, b"ACGTNNGT");
    }

    #[test]
    fn a_threshold_of_zero_masks_nothing() {
        let mut seq = b"ACGT".to_vec();
        assert_eq!(mask_low_quality(&mut seq, b"!!!!", 0), 0);
        assert_eq!(&seq, b"ACGT");
    }

    #[test]
    fn a_short_quality_string_leaves_the_rest_alone() {
        let mut seq = b"ACGTACGT".to_vec();
        let masked = mask_low_quality(&mut seq, b"!!", 20);
        assert_eq!(masked, 2);
        assert_eq!(&seq, b"NNGTACGT");
    }

    #[test]
    fn masking_removes_the_kmers_that_span_a_doubtful_base() {
        let seq = b"ACGTACGTACGTACGTACGTACGTACGTACGT"; // 32 bases, 12 windows at k=21
        let all_good = vec![b'I'; seq.len()];
        let mut one_bad = all_good.clone();
        one_bad[15] = b'!'; // a single Q0 base in the middle

        let mut clean = seq.to_vec();
        mask_low_quality(&mut clean, &all_good, 20);
        let mut doubtful = seq.to_vec();
        mask_low_quality(&mut doubtful, &one_bad, 20);

        let before = canonical_kmers(&clean, 21).count();
        let after = canonical_kmers(&doubtful, 21).count();
        assert_eq!(before, 12);
        // Every window covering position 15 is gone; none can span it.
        assert!(after < before, "masking must remove the spanning windows");
    }

    #[test]
    fn masking_shrinks_the_number_of_occupied_bins() {
        // A read whose second half is garbage quality should contribute far fewer bins.
        let seq: Vec<u8> = b"ACGTTGCAACGTTGCAACGTTGCAACGTTGCAACGTTGCAACGTTGCAAC".to_vec();
        let mut quality = vec![b'I'; seq.len()];
        for q in quality.iter_mut().skip(seq.len() / 2) {
            *q = b'#'; // Q2
        }

        let mut unmasked = Sketch::new(21, 12);
        unmasked.add_sequence(&seq);

        let mut masked_seq = seq.clone();
        mask_low_quality(&mut masked_seq, &quality, 20);
        let mut masked = Sketch::new(21, 12);
        masked.add_sequence(&masked_seq);

        assert!(
            masked.stats().total_kmers < unmasked.stats().total_kmers,
            "masked {} vs unmasked {}",
            masked.stats().total_kmers,
            unmasked.stats().total_kmers
        );
    }

    #[test]
    fn mean_quality_reports_the_average_phred() {
        assert_eq!(mean_quality(b"IIII"), 40.0);
        assert_eq!(mean_quality(b""), 0.0);
        assert!((mean_quality(b"I!") - 20.0).abs() < 1e-9);
    }
}
