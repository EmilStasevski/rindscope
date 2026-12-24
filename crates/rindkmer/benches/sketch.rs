//! Throughput benchmarks for the sketching hot path.
//!
//! Inputs are synthetic reads of the length this project actually sees (2 x 251 bp amplicon), so
//! the numbers are comparable with the measured pipeline throughput in `docs/results.md`.

use criterion::{criterion_group, criterion_main, BenchmarkId, Criterion, Throughput};
use rindkmer::{canonical_kmers, Sketch};

/// Deterministic pseudo-random reads: a benchmark must not vary run to run.
fn synthetic_reads(count: usize, len: usize) -> Vec<Vec<u8>> {
    let bases = b"ACGT";
    let mut state = 0x2545_F491_4F6C_DD1Du64;
    (0..count)
        .map(|_| {
            (0..len)
                .map(|_| {
                    state ^= state << 13;
                    state ^= state >> 7;
                    state ^= state << 17;
                    bases[(state % 4) as usize]
                })
                .collect()
        })
        .collect()
}

fn bench_kmer_iteration(c: &mut Criterion) {
    let read = synthetic_reads(1, 251).pop().unwrap();
    let mut group = c.benchmark_group("canonical_kmers");
    group.throughput(Throughput::Bytes(read.len() as u64));
    for k in [15usize, 21, 31] {
        group.bench_with_input(BenchmarkId::from_parameter(k), &k, |b, &k| {
            b.iter(|| canonical_kmers(std::hint::black_box(&read), k).count());
        });
    }
    group.finish();
}

fn bench_sketch_reads(c: &mut Criterion) {
    let reads = synthetic_reads(2_000, 251);
    let bases: u64 = reads.iter().map(|r| r.len() as u64).sum();
    let mut group = c.benchmark_group("sketch_2000_reads");
    group.throughput(Throughput::Bytes(bases));
    for bits in [18u32, 20, 22] {
        group.bench_with_input(BenchmarkId::from_parameter(bits), &bits, |b, &bits| {
            b.iter(|| {
                let mut sketch = Sketch::new(21, bits);
                for read in &reads {
                    sketch.add_sequence(std::hint::black_box(read));
                }
                sketch.stats().total_kmers
            });
        });
    }
    group.finish();
}

fn bench_merge(c: &mut Criterion) {
    let reads = synthetic_reads(200, 251);
    let build = |bits| {
        let mut s = Sketch::new(21, bits);
        for r in &reads {
            s.add_sequence(r);
        }
        s
    };
    let mut group = c.benchmark_group("merge");
    for bits in [20u32, 22] {
        let a = build(bits);
        let b_sketch = build(bits);
        group.bench_with_input(BenchmarkId::from_parameter(bits), &bits, |b, _| {
            b.iter_batched(
                || a.clone(),
                |mut acc| {
                    acc.merge(&b_sketch);
                    acc
                },
                criterion::BatchSize::SmallInput,
            );
        });
    }
    group.finish();
}

criterion_group!(
    benches,
    bench_kmer_iteration,
    bench_sketch_reads,
    bench_merge
);
criterion_main!(benches);
