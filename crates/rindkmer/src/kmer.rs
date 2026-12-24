//! Canonical k-mer encoding and a rolling iterator over a nucleotide sequence.
//!
//! A k-mer and its reverse complement are the same molecule read from the other strand, so a
//! sketch must count them as one feature. The canonical form is the smaller of the two 2-bit
//! encodings, which makes the choice deterministic and strand-independent.

/// The largest k that fits in a `u64` at two bits per base.
pub const MAX_K: usize = 32;

/// 2-bit code for a base, or `None` for anything ambiguous (N and friends).
///
/// Ambiguous bases are not guessed: a window containing one is skipped entirely, which is why
/// [`CanonicalKmers`] restarts its window instead of substituting a base.
#[inline]
#[must_use]
pub fn encode_base(base: u8) -> Option<u64> {
    match base {
        b'A' | b'a' => Some(0),
        b'C' | b'c' => Some(1),
        b'G' | b'g' => Some(2),
        b'T' | b't' => Some(3),
        _ => None,
    }
}

/// The base a 2-bit code stands for, uppercase.
#[inline]
#[must_use]
pub fn decode_base(code: u64) -> u8 {
    match code & 0b11 {
        0 => b'A',
        1 => b'C',
        2 => b'G',
        _ => b'T',
    }
}

/// Spell out a 2-bit encoded k-mer. Useful in tests and when explaining a prediction.
#[must_use]
pub fn decode_kmer(mut code: u64, k: usize) -> Vec<u8> {
    let mut out = vec![0u8; k];
    for i in (0..k).rev() {
        out[i] = decode_base(code);
        code >>= 2;
    }
    out
}

/// Complement of a single base, uppercase. `None` for anything that is not ACGT.
#[must_use]
pub fn complement(base: u8) -> Option<u8> {
    match base.to_ascii_uppercase() {
        b'A' => Some(b'T'),
        b'C' => Some(b'G'),
        b'G' => Some(b'C'),
        b'T' => Some(b'A'),
        _ => None,
    }
}

/// Reverse complement of a sequence. `None` if any base is not ACGT.
#[must_use]
pub fn reverse_complement(seq: &[u8]) -> Option<Vec<u8>> {
    seq.iter().rev().map(|&b| complement(b)).collect()
}

/// A canonical k-mer: the smaller of the forward and reverse-complement encodings.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Canonical(pub u64);

/// Rolling canonical k-mers over a sequence, skipping any window with an ambiguous base.
///
/// Both strands are rolled at once: the forward code shifts left, the reverse-complement code
/// shifts right, so each step is a few integer operations rather than a re-encode.
pub struct CanonicalKmers<'a> {
    seq: &'a [u8],
    k: usize,
    mask: u64,
    pos: usize,
    /// Bases of valid sequence seen since the last ambiguous base.
    filled: usize,
    fwd: u64,
    rev: u64,
}

impl<'a> CanonicalKmers<'a> {
    /// # Panics
    /// If `k` is zero or larger than [`MAX_K`]: a k-mer must fit in a `u64`.
    #[must_use]
    pub fn new(seq: &'a [u8], k: usize) -> Self {
        assert!(k > 0 && k <= MAX_K, "k must be in 1..={MAX_K}, got {k}");
        Self {
            seq,
            k,
            // For k == 32 the shift would overflow, so build the mask from a checked shift.
            mask: if k == MAX_K {
                u64::MAX
            } else {
                (1u64 << (2 * k)) - 1
            },
            pos: 0,
            filled: 0,
            fwd: 0,
            rev: 0,
        }
    }
}

impl Iterator for CanonicalKmers<'_> {
    type Item = Canonical;

    fn next(&mut self) -> Option<Self::Item> {
        while self.pos < self.seq.len() {
            let base = self.seq[self.pos];
            self.pos += 1;
            match encode_base(base) {
                Some(code) => {
                    self.fwd = ((self.fwd << 2) | code) & self.mask;
                    self.rev = (self.rev >> 2) | ((3 - code) << (2 * (self.k - 1)));
                    self.filled += 1;
                    if self.filled >= self.k {
                        return Some(Canonical(self.fwd.min(self.rev)));
                    }
                }
                None => {
                    // Ambiguous base: drop the window and start again after it.
                    self.filled = 0;
                    self.fwd = 0;
                    self.rev = 0;
                }
            }
        }
        None
    }
}

/// Canonical k-mers of `seq`, skipping windows that contain an ambiguous base.
#[must_use]
pub fn canonical_kmers(seq: &[u8], k: usize) -> CanonicalKmers<'_> {
    CanonicalKmers::new(seq, k)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn canon_vec(seq: &[u8], k: usize) -> Vec<u64> {
        canonical_kmers(seq, k).map(|c| c.0).collect()
    }

    #[test]
    fn complement_handles_case_and_rejects_ambiguity() {
        assert_eq!(complement(b'a'), Some(b'T'));
        assert_eq!(complement(b'N'), None);
    }

    #[test]
    fn reverse_complement_is_an_involution() {
        let seq = b"ACGTTGCA";
        let rc = reverse_complement(seq).unwrap();
        assert_eq!(rc, b"TGCAACGT");
        assert_eq!(reverse_complement(&rc).unwrap(), seq);
    }

    #[test]
    fn counts_the_expected_number_of_windows() {
        // A sequence of length n has n - k + 1 windows.
        assert_eq!(canon_vec(b"ACGTACGTAC", 4).len(), 7);
        assert_eq!(canon_vec(b"ACGT", 4).len(), 1);
        assert_eq!(canon_vec(b"ACG", 4).len(), 0);
    }

    #[test]
    fn a_sequence_and_its_reverse_complement_give_the_same_multiset() {
        let seq = b"ACGGTTACGATCGATTACAGGTCA";
        let rc = reverse_complement(seq).unwrap();
        let mut a = canon_vec(seq, 7);
        let mut b = canon_vec(&rc, 7);
        a.sort_unstable();
        b.sort_unstable();
        assert_eq!(a, b, "canonical k-mers must not depend on the strand");
    }

    #[test]
    fn ambiguous_bases_break_the_window_rather_than_being_guessed() {
        // 4 windows before the N, 4 after; none spanning it.
        let seq = b"ACGTACGNACGTACG";
        assert_eq!(canon_vec(seq, 4).len(), 8);
        // The N must not become an A: the spanning windows are simply absent.
        let without_gap: Vec<u64> = canon_vec(b"ACGTACGAACGTACG", 4);
        assert_ne!(canon_vec(seq, 4).len(), without_gap.len());
    }

    #[test]
    fn canonical_picks_the_smaller_strand() {
        // TTTT (0b11111111) vs its complement AAAA (0) -> canonical is AAAA.
        let k = 4;
        let c = canon_vec(b"TTTT", k);
        assert_eq!(c, vec![0]);
        assert_eq!(decode_kmer(c[0], k), b"AAAA");
    }

    #[test]
    fn decode_round_trips_an_encoded_kmer() {
        let seq = b"ACGTACGTACGTACGTACGTA";
        let k = seq.len();
        let code = canon_vec(seq, k)[0];
        let decoded = decode_kmer(code, k);
        let rc = reverse_complement(seq).unwrap();
        assert!(
            decoded == seq || decoded == rc.as_slice(),
            "decoded {:?} is neither the sequence nor its reverse complement",
            String::from_utf8_lossy(&decoded)
        );
    }

    #[test]
    fn handles_the_largest_k_that_fits_in_a_u64() {
        let seq = b"ACGTACGTACGTACGTACGTACGTACGTACGT"; // exactly 32
        assert_eq!(seq.len(), MAX_K);
        assert_eq!(canon_vec(seq, MAX_K).len(), 1);
    }

    #[test]
    #[should_panic(expected = "k must be in 1..=32")]
    fn rejects_a_k_that_cannot_fit() {
        let _ = canonical_kmers(b"ACGT", 33).count();
    }
}
