# Data sources

Candidates verified against the ENA portal API on 2026-12-24. **Nothing downloaded yet.**
Every row below was read from ENA itself (`filereport` / sample XML), not from memory. Run counts
and sizes are ENA's own `read_count` and `fastq_bytes`.

Reproduce any row with:

```bash
curl -sG 'https://www.ebi.ac.uk/ena/portal/api/filereport' \
  --data-urlencode 'accession=PRJEB64600' \
  --data-urlencode 'result=read_run' \
  --data-urlencode 'fields=run_accession,sample_title,library_strategy,read_count,fastq_bytes' \
  --data-urlencode 'format=tsv'
```

## Shortlist

| Accession | Project | Type | Runs | Reads | Size | Per-sample labels | Status |
| --- | --- | --- | ---: | ---: | ---: | --- | --- |
| [PRJEB64600](https://www.ebi.ac.uk/ena/browser/view/PRJEB64600) | MetaPDOcheese 1: 16S of French PDO cheeses and milks (Genoscope/INRAE) | 16S amplicon, Illumina | 2 682 | 1.19 G | 159 GB | cheese family code, PDO id, ripening time (days), pH, LAB/fungal counts, milk treatment, season, region | **recommended starter** |
| [PRJEB64628](https://www.ebi.ac.uk/ena/browser/view/PRJEB64628) | MetaPDOcheese 2: ITS of the same samples | ITS amplicon, Illumina | 2 678 | — | 67 GB | same sample metadata (fungal view) | optional second view |
| [PRJEB64629](https://www.ebi.ac.uk/ena/browser/view/PRJEB64629) | MetaPDOcheese 4: genomes of isolates from those cheeses | WGS isolates | 416 | — | 174 GB | species per isolate | reference genomes |
| [PRJEB73723](https://www.ebi.ac.uk/ena/browser/view/PRJEB73723) | Shotgun metagenomics of a raw-milk PDO cheese and its artisanal dairy environment (Univ. of the Basque Country) | shotgun | 46 | 876 M | 66 GB | sample origin (cheese / environment) | shotgun view, later |
| [PRJEB57452](https://www.ebi.ac.uk/ena/browser/view/PRJEB57452) + [PRJEB58160](https://www.ebi.ac.uk/ena/browser/view/PRJEB58160) | Distinct cheese rinds / washed-rind cheese communities (Arcadia Science) | shotgun, Illumina + Nanopore | 12 + 51 | 1.69 G | 207 GB | rind type | shotgun view, later |
| [PRJEB77845](https://www.ebi.ac.uk/ena/browser/view/PRJEB77845) | Long-read metagenomics of long-ripened Gouda (VUB) | shotgun, Illumina + Nanopore | 91 | 1.19 G | 172 GB | ripening age of a hard cheese | ripening-stage cross-check |
| [PRJEB47150](https://www.ebi.ac.uk/ena/browser/view/PRJEB47150) | Microbial transfers from grassland to milk in the **Comte** area (INRAE Dijon) | 16S amplicon | 352 | 28 M | 3.6 GB | farm compartment | Swiss-type-adjacent, small |
| [PRJEB8205](https://www.ebi.ac.uk/ena/browser/view/PRJEB8205) | 21 *Propionibacterium freudenreichii* strains, isolate origin in the sample title (Emmental, Gruyere, Swiss, Fribourg, Raclette) | WGS isolates | 21 | 581 M | 39 GB | isolate source cheese | reference genomes for the Swiss-type story |

Searched and found **nothing usable**: no public Emmental, Gruyere or Appenzeller *metagenome*
project (only isolate genomes), and no metagenome project labelled with late-blowing defect.
This is recorded as a finding, not worked around silently.

## Why PRJEB64600 first

Checked on sample `SAMEA114330635` (run `ERR12063610`), ENA checklist `ERC000025`:

```
sample_title                 PPC Cheese with Cow raw milk
sample_alias                 AOP34_AQ1_c_coeur
Ripening time                278            (days)
pH                           5.65
LAB count MRS                57000000
aerobic bacterial count BHI  242000
Fungal count YEGC            50
season                       Summer
milk Treatment               No
region                       Bourgogne-Franche-Comte
environmental medium         cheese_core [FOODON_00003841]
```

So each sample carries a **variety-family label, a numeric ripening time, and a PDO identity** --
the two targets in the one-liner, plus the grouping key needed to split without leakage.

Cheese-family codes and run counts (cheese samples only, 2 296 runs over 44 PDO ids):

| Code | Runs | Reading of the code |
| --- | ---: | --- |
| PLCF | 782 | pate lactique, croute fleurie (lactic-set, bloomy rind; goat cheeses) |
| PPNC | 543 | pate pressee non cuite (pressed, uncooked) |
| PMCL | 281 | pate molle, croute lavee (soft, washed rind) |
| PPS | 311 | blue-veined (persillee) -- see the evidence below |
| PPC | 163 | pate pressee cuite (pressed, cooked) -- the Swiss-type class: Comte, Beaufort |
| PMCF | 132 | pate molle, croute fleurie (soft, bloomy rind) |
| PLCL | 84 | pate lactique, croute lavee |

Plus 376 milk-only runs (raw, pasteurised, thermised, microfiltered), usable as a source class.
The code expansions are inferred from French cheese technology and from the metadata (PPC samples
sit in Bourgogne-Franche-Comte with ~278 d ripening, i.e. Comte).

`PPS` was read off its own metadata in the downloaded subset: every PPS sample sits in a French
blue-cheese region, one PDO is ewe milk from Occitanie ripened 150-156 d (Roquefort), another is
cow milk from Occitanie at 100 d (Bleu des Causses), the rest are Auvergne-Rhone-Alpes and
Bourgogne-Franche-Comte (Bleu d'Auvergne, Fourme d'Ambert, Bleu de Gex), and the family's median
pH is 7.14, which fits a blue. So the family is blue-veined; what the letters stand for is still
unconfirmed and the acronyms must be checked against the MetaPDOcheese publication before any of
them appears in a figure.

Swiss-type focus is therefore honest as: *cooked pressed (PPC) vs the other families*, with the
Swiss-type reading backed by region and ripening time, not by the project claiming "Emmental".

## Licensing

ENA/INSDC records are openly available for reuse; the obligation is citation, not a licence grant.
Before publishing results, each study's own publication and any data-use statement must be cited in
this file. That check is open for every row above.

## Starter subset (downloaded 2026-12-24)

**98 runs, 196 FASTQ files, 3.66 GB, 27 414 208 reads** (ENA counts both mates), 2 x 251 bp
paired-end 16S V3-V4 on Illumina. Every file's md5 matches ENA's published md5, every file passes
`gzip -t`, and every R1 holds exactly half of ENA's `read_count` for its run.

Reproduce it end to end:

```bash
cd py
python scripts/fetch_ena_subset.py plan --per-family 14   # -> data/raw/manifest.tsv
python scripts/fetch_ena_subset.py labels                 # -> data/raw/labels.tsv
python scripts/fetch_ena_subset.py download --pause 2 --base-wait 15
python scripts/fetch_ena_subset.py verify --read-counts
```

`data/raw/manifest.tsv` (run, sample, family, PDO id, site, read count, md5s) and
`data/raw/labels.tsv` (the targets and covariates) are committed. The reads are not.

| Family | Runs | PDO ids | Reads | Ripening days min/med/max | pH median |
| --- | ---: | ---: | ---: | --- | ---: |
| PPC (Swiss-type) | 14 | 3 | 3 528 580 | 90 / 210 / 300 | 5.66 |
| PPNC | 14 | 9 | 4 168 046 | 20 / 78 / 159 | 6.89 |
| PPS | 14 | 7 | 3 803 174 | 26 / 50 / 156 | 7.14 |
| PMCL | 14 | 5 | 4 177 126 | 19 / 32 / 53 | 6.45 |
| PMCF | 14 | 4 | 3 979 040 | 19 / 38 / 62 | 6.21 |
| PLCL | 14 | 2 | 4 511 492 | 16 / 26 / 49 | 5.67 |
| PLCF | 14 | 14 | 3 246 750 | 11 / 16 / 34 | 5.82 |

Also per sample: rind vs core (50 / 48), milk source (77 cow, 17 goat, 4 ewe), milk treatment
(83 raw, 15 treated), season (54 summer, 44 winter), 10 French regions, and the submitter's
bacterial and fungal plate counts. Two PPS runs have no ripening time; they stay `None`, not 0.

### Two constraints this subset imposes

1. **Ripening time is a target, never a feature.** PPC ripens 90-300 d while every soft family
   stays under 62 d, so any model given ripening time as an input would "predict" the family from
   it. The feature table must exclude it, and `docs/results.md` must say so next to the numbers.
2. **PLCL has 2 PDO ids and PPC has 3.** A split by PDO identity therefore leaves about one cheese
   per class in the test set for those families, which caps how much a per-class metric can mean.
   The full study has 44 PDO ids, so the fix is to widen those two families in a later pass rather
   than to split by sample and pretend the metric is sound.
