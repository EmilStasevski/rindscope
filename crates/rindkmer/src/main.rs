//! `rindkmer`: sketch sequencing runs into hashed k-mer abundance profiles.
//!
//! Reads a manifest of runs (the one `fetch_ena_subset.py` writes), streams each run's FASTQ
//! files, and writes one sparse Parquet file of profiles plus a TSV of per-run statistics.

use std::collections::BTreeMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

use anyhow::{bail, Context, Result};
use clap::{Parser, Subcommand};
use rayon::prelude::*;
use rindkmer::{Parallelism, ProfileWriter, QualityFilter, Sketch};

#[derive(Parser, Debug)]
#[command(
    name = "rindkmer",
    version,
    about = "Canonical k-mer sketching for rindscope"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand, Debug)]
enum Command {
    /// Sketch every run listed in a manifest.
    Sketch(SketchArgs),
    /// Sketch FASTQ files given on the command line, as one profile.
    One(OneArgs),
}

#[derive(Parser, Debug)]
struct SketchArgs {
    /// Manifest TSV with at least `run_accession` and `fastq_ftp` columns.
    #[arg(long)]
    manifest: PathBuf,
    /// Directory holding the downloaded FASTQ files.
    #[arg(long)]
    fastq_dir: PathBuf,
    /// Parquet file to write.
    #[arg(long)]
    out: PathBuf,
    /// Per-run statistics, written as TSV next to the profiles.
    #[arg(long)]
    stats: Option<PathBuf>,
    #[arg(long, default_value_t = 21)]
    k: usize,
    /// Feature space is 2^bits bins.
    #[arg(long, default_value_t = 20)]
    bits: u32,
    /// Drop bins with fewer than this many k-mers. 1 keeps singletons, which are mostly errors.
    #[arg(long, default_value_t = 2)]
    min_count: u32,
    /// Mask bases below this Phred score to N, breaking the k-mer window there. 0 disables it.
    #[arg(long, default_value_t = rindkmer::DEFAULT_MIN_QUALITY)]
    min_quality: u8,
    /// Stop after this many runs. 0 means all of them.
    #[arg(long, default_value_t = 0)]
    limit: usize,
    /// How many runs to sketch at once. 0 picks the number of CPU cores.
    ///
    /// One run per thread beats splitting a single run across threads: a 2^bits sketch is a
    /// multi-megabyte array, so every cross-thread merge touches millions of elements, and
    /// sketching whole runs independently needs none of them.
    #[arg(long, default_value_t = 0)]
    jobs: usize,
}

#[derive(Parser, Debug)]
struct OneArgs {
    /// FASTQ files, plain or gzipped.
    files: Vec<PathBuf>,
    #[arg(long, default_value_t = 21)]
    k: usize,
    #[arg(long, default_value_t = 20)]
    bits: u32,
    #[arg(long, default_value_t = 2)]
    min_count: u32,
    /// Mask bases below this Phred score to N. 0 disables it.
    #[arg(long, default_value_t = rindkmer::DEFAULT_MIN_QUALITY)]
    min_quality: u8,
    /// Optional Parquet output; without it only the statistics are printed.
    #[arg(long)]
    out: Option<PathBuf>,
    /// Name for the profile's `run_accession` column.
    #[arg(long, default_value = "sample")]
    name: String,
}

fn main() -> Result<()> {
    let cli = Cli::parse();
    match cli.command {
        Command::Sketch(args) => sketch_manifest(args),
        Command::One(args) => sketch_one(args),
    }
}

/// One run: its accession and the files that belong to it.
#[derive(Debug)]
struct Run {
    accession: String,
    files: Vec<PathBuf>,
}

/// Read the manifest and resolve each run's FASTQ files on disk.
///
/// The manifest carries ENA's URLs; the file names are their last path segment. A run whose files
/// are not on disk is an error, not a silently empty profile.
fn read_manifest(manifest: &Path, fastq_dir: &Path) -> Result<Vec<Run>> {
    let text = std::fs::read_to_string(manifest)
        .with_context(|| format!("cannot read manifest {}", manifest.display()))?;
    let mut lines = text.lines();
    let header = lines.next().context("manifest is empty")?;
    let columns: BTreeMap<&str, usize> = header
        .split('\t')
        .enumerate()
        .map(|(i, name)| (name, i))
        .collect();
    let run_col = *columns
        .get("run_accession")
        .context("manifest has no run_accession column")?;
    let ftp_col = *columns
        .get("fastq_ftp")
        .context("manifest has no fastq_ftp column")?;

    let mut runs = Vec::new();
    for line in lines {
        if line.trim().is_empty() {
            continue;
        }
        let fields: Vec<&str> = line.split('\t').collect();
        let accession = fields
            .get(run_col)
            .context("short manifest row")?
            .to_string();
        let mut files = Vec::new();
        for url in fields.get(ftp_col).copied().unwrap_or("").split(';') {
            if url.is_empty() {
                continue;
            }
            let name = url.rsplit('/').next().unwrap_or(url);
            let path = fastq_dir.join(name);
            if !path.exists() {
                bail!(
                    "{}: {} is in the manifest but not on disk",
                    accession,
                    path.display()
                );
            }
            files.push(path);
        }
        if files.is_empty() {
            bail!("{accession}: manifest lists no files");
        }
        runs.push(Run { accession, files });
    }
    Ok(runs)
}

fn sketch_manifest(args: SketchArgs) -> Result<()> {
    let mut runs = read_manifest(&args.manifest, &args.fastq_dir)?;
    if args.limit > 0 {
        runs.truncate(args.limit);
    }
    println!(
        "sketching {} runs with k={}, {} bins, min_count={}, min_quality=Q{}",
        runs.len(),
        args.k,
        1u64 << args.bits,
        args.min_count,
        args.min_quality
    );

    let jobs = if args.jobs == 0 {
        std::thread::available_parallelism().map_or(1, std::num::NonZeroUsize::get)
    } else {
        args.jobs
    };
    println!("sketching {jobs} runs at a time, one thread each");

    let mut writer = ProfileWriter::create(&args.out, args.k, args.bits, args.min_count)?;
    let mut stats_rows = Vec::new();
    let started = Instant::now();
    let mut total_bases = 0u64;
    let mut total_records = 0u64;
    let done = AtomicUsize::new(0);
    let total_runs = runs.len();

    let pool = rayon::ThreadPoolBuilder::new().num_threads(jobs).build()?;
    // Sketch in parallel, then write sequentially: Parquet wants one writer, and the sketches
    // arrive one per finished run rather than all at once.
    let sketched: Vec<Result<(usize, Sketch, rindkmer::FileSummary, f64)>> = pool.install(|| {
        runs.par_iter()
            .enumerate()
            .map(|(i, run)| {
                let t0 = Instant::now();
                let mut sketch = Sketch::new(args.k, args.bits);
                let summary = rindkmer::sketch_files_with(
                    &run.files,
                    &mut sketch,
                    Parallelism::Serial,
                    QualityFilter {
                        min_quality: args.min_quality,
                    },
                )?;
                let n = done.fetch_add(1, Ordering::Relaxed) + 1;
                println!(
                    "[{}/{}] {} {} reads, {:.1} Mbase, {} kmers, {:.1}% load, {:.2}s",
                    n,
                    total_runs,
                    run.accession,
                    summary.records,
                    summary.bases as f64 / 1e6,
                    sketch.stats().total_kmers,
                    sketch.stats().load_factor() * 100.0,
                    t0.elapsed().as_secs_f64(),
                );
                Ok((i, sketch, summary, t0.elapsed().as_secs_f64()))
            })
            .collect()
    });

    let mut finished: Vec<(usize, Sketch, rindkmer::FileSummary, f64)> =
        sketched.into_iter().collect::<Result<Vec<_>>>()?;
    finished.sort_by_key(|(i, _, _, _)| *i);

    for (i, sketch, summary, seconds) in &finished {
        let run = &runs[*i];
        let stats = sketch.stats();
        let rows = writer.write_profile(&run.accession, sketch, args.min_count)?;
        total_bases += summary.bases;
        total_records += summary.records;
        stats_rows.push(format!(
            "{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{:.6}",
            run.accession,
            summary.records,
            summary.bases,
            summary.too_short,
            summary.masked_bases,
            stats.total_kmers,
            stats.skipped_windows,
            stats.occupied_bins,
            rows,
            seconds,
        ));
    }

    let rows = writer.finish()?;
    let elapsed = started.elapsed();
    println!("\n{} rows written to {}", rows, args.out.display());
    println!(
        "{:.1} Mbase from {} reads in {:.1}s = {:.2} Mbase/s",
        total_bases as f64 / 1e6,
        total_records,
        elapsed.as_secs_f64(),
        total_bases as f64 / 1e6 / elapsed.as_secs_f64(),
    );

    if let Some(path) = args.stats.as_ref() {
        let mut fh = std::fs::File::create(path)?;
        writeln!(
            fh,
            "run_accession\trecords\tbases\ttoo_short\tmasked_bases\ttotal_kmers\tskipped_windows\toccupied_bins\trows_kept\tseconds"
        )?;
        for row in &stats_rows {
            writeln!(fh, "{row}")?;
        }
        println!("per-run statistics written to {}", path.display());
    }
    Ok(())
}

fn sketch_one(args: OneArgs) -> Result<()> {
    if args.files.is_empty() {
        bail!("no FASTQ files given");
    }
    let mut sketch = Sketch::new(args.k, args.bits);
    let t0 = Instant::now();
    let summary = rindkmer::sketch_files_with(
        &args.files,
        &mut sketch,
        Parallelism::WithinFile,
        QualityFilter {
            min_quality: args.min_quality,
        },
    )?;
    let elapsed = t0.elapsed();
    let stats = sketch.stats();

    println!("reads            {}", summary.records);
    println!("bases            {}", summary.bases);
    println!("too short for k  {}", summary.too_short);
    println!(
        "bases masked     {} ({:.2}% below Q{})",
        summary.masked_bases,
        100.0 * summary.masked_bases as f64 / summary.bases.max(1) as f64,
        args.min_quality
    );
    println!("k-mers counted   {}", stats.total_kmers);
    println!("windows skipped  {}", stats.skipped_windows);
    println!("bins occupied    {} of {}", stats.occupied_bins, stats.bins);
    println!("load factor      {:.2}%", stats.load_factor() * 100.0);
    println!(
        "throughput       {:.2} Mbase/s in {:.2}s",
        summary.bases as f64 / 1e6 / elapsed.as_secs_f64(),
        elapsed.as_secs_f64()
    );

    if let Some(out) = args.out.as_ref() {
        let mut writer = ProfileWriter::create(out, args.k, args.bits, args.min_count)?;
        let rows = writer.write_profile(&args.name, &sketch, args.min_count)?;
        writer.finish()?;
        println!("rows written     {} to {}", rows, out.display());
    }
    Ok(())
}
