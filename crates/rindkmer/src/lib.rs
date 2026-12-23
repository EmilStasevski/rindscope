//! Streaming canonical k-mer sketching.
//!
//! Milestone 3 fills this in: a canonical k-mer iterator over streamed FASTQ records,
//! hashed into a fixed feature space, with Parquet output. For now it carries only the
//! 2-bit encoding primitives the rest will build on, so the crate has something to test.

/// Complement of a single IUPAC base, uppercase. Non-ACGT returns `None`.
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

/// Reverse complement of a nucleotide sequence. `None` if any base is not ACGT.
#[must_use]
pub fn reverse_complement(seq: &[u8]) -> Option<Vec<u8>> {
    seq.iter().rev().map(|&b| complement(b)).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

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
}
