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

Cheese-family codes and run counts (cheese samples only, 2 484 runs):

| Code | Runs | Reading of the code |
| --- | ---: | --- |
| PLCF | 764 | pate lactique, croute fleurie (lactic-set, bloomy rind; goat cheeses) |
| PPNC | 519 | pate pressee non cuite (pressed, uncooked) |
| PMCL | 281 | pate molle, croute lavee (soft, washed rind) |
| PPS | 311 | pressed/persillee variant -- **expansion not yet confirmed** |
| PPC | 163 | pate pressee cuite (pressed, cooked) -- the Swiss-type class: Comte, Beaufort |
| PMCF | 132 | pate molle, croute fleurie (soft, bloomy rind) |
| PLCL | 84 | pate lactique, croute lavee |

Plus 376 milk-only runs (raw, pasteurised, thermised, microfiltered), usable as a source class.
The code expansions are inferred from French cheese technology and from the metadata (PPC samples
sit in Bourgogne-Franche-Comte with ~278 d ripening, i.e. Comte). **`PPS` must be confirmed from
the MetaPDOcheese publication before any of these names is used in a figure.**

Swiss-type focus is therefore honest as: *cooked pressed (PPC) vs the other families*, with the
Swiss-type reading backed by region and ripening time, not by the project claiming "Emmental".

## Licensing

ENA/INSDC records are openly available for reuse; the obligation is citation, not a licence grant.
Before publishing results, each study's own publication and any data-use statement must be cited in
this file. That check is open for every row above.

## Proposed starter subset (not downloaded)

Stratified over the 7 cheese families, 14 runs each = **98 runs**. Choosing the smallest run per
family gives **2.8 GB**; a size-blind random draw of the same shape is about 5.8 GB. Stratification
must also spread over distinct `AOP*` ids so that the leakage-safe split by PDO identity has enough
groups per class.
