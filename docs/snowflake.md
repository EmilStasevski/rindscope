# Snowflake: cost footprint and how to apply it

**Nothing in this repository has been applied to a Snowflake account.** The DDL, views, data tests,
loader and Terraform are written and syntax-checked as far as they can be without credentials:

| Artefact | Verification done |
| --- | --- |
| `infra/terraform/main.tf` | `terraform validate` **passes**, `terraform fmt` clean, provider `snowflakedb/snowflake ~> 2.9` resolved |
| `py/scripts/snowflake_load.py` | all four subcommands run with `--dry-run`; `ruff` clean |
| `sql/001_schema.sql`, `002_views.sql` | parsed into 14 statements by the loader; **not executed** |
| `sql/003_tests.sql` | parsed into 10 tests; **not executed** |

SQL semantics are unverified. A statement can parse here and still be rejected by Snowflake.

## Cost footprint

One XS warehouse, `AUTO_SUSPEND = 60`, `AUTO_RESUME = TRUE`, `INITIALLY_SUSPENDED = TRUE`. An XS
warehouse bills 1 credit per running hour, per second after a 60-second minimum.

### Storage

| Table | Rows | Compressed |
| --- | ---: | ---: |
| `SAMPLES` | 98 | < 1 MB |
| `PROFILES` | 13 098 558 | ~60-90 MB |
| `MODEL_RUNS` | tens | < 1 MB |
| `PREDICTIONS` | hundreds | < 1 MB |

Under 1 GB total. At roughly $23 per TB-month on-demand, **under $0.03 per month**.

### Compute

| Operation | Warehouse time | Credits |
| --- | ---: | ---: |
| DDL, views, data tests | 2-3 min | ~0.04 |
| `PUT` + `COPY INTO` of the 55 MB Parquet | 2-4 min | ~0.06 |
| Batch scoring 98 samples | 2-3 min | ~0.04 |
| An interactive dashboard session | a few min | ~0.05 |
| **First full setup** | | **~0.15-0.30** |

A 30-day free trial includes $400 of credits and an XS credit is about $2-3 on Standard on-demand,
so the whole project is a rounding error against the trial.

### The one real risk

Query cost is not the risk. **A warehouse left running is.** Without auto-suspend, one idle XS
warehouse burns about 24 credits a day. `auto_suspend_seconds` is therefore a Terraform variable
with a validation rule that refuses any value above 300 seconds or below 1, so the configuration
cannot express "never suspend".

## Applying it

```bash
export SNOWFLAKE_ACCOUNT=... SNOWFLAKE_USER=... SNOWFLAKE_ROLE=SYSADMIN
export SNOWFLAKE_PASSWORD=...            # or SNOWFLAKE_PRIVATE_KEY_PATH
export SNOWFLAKE_DATABASE=RINDSCOPE SNOWFLAKE_WAREHOUSE=RINDSCOPE_WH

python py/scripts/snowflake_load.py cost          # read this first

cd infra/terraform && terraform init && terraform plan   # review before apply
terraform apply

cd ../.. && python py/scripts/snowflake_load.py schema --dry-run
python py/scripts/snowflake_load.py schema
python py/scripts/snowflake_load.py load
python py/scripts/snowflake_load.py register --git-commit "$(git rev-parse HEAD)"
python py/scripts/snowflake_load.py tests
```

Credentials are read from the environment only. There is no credentials file in this repository and
`.env` is gitignored.

## Design notes

**`PDO_ID` is a stored column, not a derived one.** Every leakage-safe evaluation in this project
groups on it; a view that recomputed it from a sample alias would eventually disagree with the
training code, and the disagreement would look like a modelling result.

**`RIPENING_DAYS` is a target, not a feature.** It lives on `SAMPLES`, and no view joins it into
anything a model reads.

**Profiles are stored sparse.** A dense 2^20-wide row per sample would be 103 million mostly-zero
numbers for 98 samples.

**`V_BIN_OVERLAP_DAILY` is the drift check.** The Go service reports what fraction of the model's
8 192 bins each request actually covered; a falling overlap means the client's sketching settings or
its data have moved away from what the model was trained on, which is the failure mode that does not
announce itself in accuracy because the truth is unknown at serving time.

**`V_ACCURACY_BY_FAMILY` always reports its denominator.** 100% accuracy over two samples is not a
result, and a view that hides `N_PREDICTIONS` invites reading it as one.
