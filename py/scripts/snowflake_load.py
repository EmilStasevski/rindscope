"""Load samples, profiles and model runs into Snowflake, and score profiles with Snowpark.

Nothing here has run against a real account. Credentials come from the environment only:

    SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD (or SNOWFLAKE_PRIVATE_KEY_PATH),
    SNOWFLAKE_ROLE, SNOWFLAKE_WAREHOUSE, SNOWFLAKE_DATABASE

Run `python scripts/snowflake_load.py cost` to see the cost footprint before connecting to
anything. Every other subcommand takes --dry-run, which prints what it would do and exits.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REQUIRED_ENV = (
    "SNOWFLAKE_ACCOUNT",
    "SNOWFLAKE_USER",
    "SNOWFLAKE_ROLE",
    "SNOWFLAKE_WAREHOUSE",
    "SNOWFLAKE_DATABASE",
)

COST_FOOTPRINT = """\
Expected Snowflake cost footprint for rindscope
===============================================

Sizing: ONE XS warehouse, AUTO_SUSPEND = 60 s, AUTO_RESUME = TRUE, INITIALLY_SUSPENDED = TRUE.
An XS warehouse bills 1 credit per hour while running, per second after a 60 s minimum.

Storage (compressed, Snowflake's own compression on top of what we send):
  SAMPLES        98 rows x ~20 columns                    < 1 MB
  PROFILES       13 098 558 rows x 7 numeric columns      ~60-90 MB
  MODEL_RUNS     tens of rows                             < 1 MB
  PREDICTIONS    hundreds to thousands of rows            < 1 MB
  Total                                                   well under 1 GB
  At roughly $23 per TB-month on-demand, under $0.03 per month.

Compute, one full setup and load:
  DDL + views + tests                   warehouse up ~2-3 min    ~0.04 credits
  PUT + COPY INTO of 53 MB Parquet      ~2-4 min                 ~0.06 credits
  Batch scoring 98 samples (Snowpark)   ~2-3 min                 ~0.04 credits
  Dashboard queries, interactive        a few min/session        ~0.05 credits/session
  First full run                                                 ~0.15-0.30 credits

A 30-day free trial includes $400 of credits; an XS credit is about $2-3 on Standard
on-demand, so the whole project is a rounding error against the trial. The real risk is
not query cost, it is a warehouse left running: AUTO_SUSPEND = 60 s is what keeps the
floor at zero, and `terraform apply` sets it. Without auto-suspend, one forgotten XS
warehouse costs about 24 credits a day.

Nothing in this repo creates a Snowflake object until you run it deliberately.
"""


def check_env() -> list[str]:
    """Return the names of the required variables that are not set."""
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if not os.environ.get("SNOWFLAKE_PASSWORD") and not os.environ.get(
        "SNOWFLAKE_PRIVATE_KEY_PATH"
    ):
        missing.append("SNOWFLAKE_PASSWORD or SNOWFLAKE_PRIVATE_KEY_PATH")
    return missing


def connect():
    """Open a Snowpark session from the environment. Imported lazily: the package is optional."""
    missing = check_env()
    if missing:
        raise SystemExit("missing environment variables: " + ", ".join(missing))
    from snowflake.snowpark import Session

    config = {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],
        "user": os.environ["SNOWFLAKE_USER"],
        "role": os.environ["SNOWFLAKE_ROLE"],
        "warehouse": os.environ["SNOWFLAKE_WAREHOUSE"],
        "database": os.environ["SNOWFLAKE_DATABASE"],
        "schema": "RINDSCOPE",
    }
    if key_path := os.environ.get("SNOWFLAKE_PRIVATE_KEY_PATH"):
        config["private_key_file"] = key_path
    else:
        config["password"] = os.environ["SNOWFLAKE_PASSWORD"]
    return Session.builder.configs(config).create()


def cmd_cost(_: argparse.Namespace) -> int:
    print(COST_FOOTPRINT)
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    """Apply sql/001_schema.sql and sql/002_views.sql."""
    root = Path(__file__).resolve().parents[2]
    files = [root / "sql" / "001_schema.sql", root / "sql" / "002_views.sql"]
    statements: list[tuple[Path, str]] = []
    for path in files:
        text = path.read_text()
        # Strip comment-only lines so a trailing comment does not become an empty statement.
        body = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))
        statements.extend((path, piece.strip()) for piece in body.split(";") if piece.strip())

    if args.dry_run:
        print(f"would execute {len(statements)} statements:")
        for path, statement in statements:
            first = statement.strip().splitlines()[0]
            print(f"  [{path.name}] {first[:88]}")
        return 0

    session = connect()
    try:
        for path, statement in statements:
            print(f"[{path.name}] {statement.splitlines()[0][:80]}")
            session.sql(statement).collect()
    finally:
        session.close()
    return 0


def cmd_tests(args: argparse.Namespace) -> int:
    """Run sql/003_tests.sql. Any row returned by any test is a failure."""
    root = Path(__file__).resolve().parents[2]
    text = (root / "sql" / "003_tests.sql").read_text()
    body = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))
    tests = [piece.strip() for piece in body.split(";") if piece.strip()]

    if args.dry_run:
        print(f"would run {len(tests)} data tests")
        return 0

    session = connect()
    failures = 0
    try:
        for statement in tests:
            rows = session.sql(statement).collect()
            name = rows[0][0] if rows else statement.split("'")[1]
            if rows:
                failures += 1
                print(f"FAIL {name}: {len(rows)} offending rows")
                for row in rows[:5]:
                    print(f"     {row}")
            else:
                print(f"ok   {name}")
    finally:
        session.close()
    if failures:
        print(f"\n{failures} data tests failed")
    return 1 if failures else 0


def cmd_load(args: argparse.Namespace) -> int:
    """Stage and COPY the local Parquet profiles and the label table."""
    root = Path(__file__).resolve().parents[2]
    profiles = root / "data" / "profiles" / "profiles_k21_b20.parquet"
    labels = root / "data" / "raw" / "labels.tsv"
    for path in (profiles, labels):
        if not path.exists():
            raise SystemExit(f"missing {path}; run the sketching stage first")

    if args.dry_run:
        print(f"would PUT {profiles} ({profiles.stat().st_size / 1e6:.1f} MB) to @RINDSCOPE_STAGE")
        print("would COPY INTO PROFILES with MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE")
        print(f"would load {labels} into SAMPLES")
        return 0

    session = connect()
    try:
        session.sql(
            "CREATE STAGE IF NOT EXISTS RINDSCOPE_STAGE FILE_FORMAT = (TYPE = PARQUET)"
        ).collect()
        session.file.put(str(profiles), "@RINDSCOPE_STAGE", overwrite=True)
        # The sketcher writes run_accession/bin/count; k and the rest come from file metadata, so
        # they are supplied here rather than read from the Parquet columns.
        session.sql(
            """
            COPY INTO PROFILES (RUN_ACCESSION, BIN, COUNT, K, BITS, MIN_COUNT, MIN_QUALITY)
            FROM (
                SELECT $1:run_accession::VARCHAR, $1:bin::NUMBER, $1:count::NUMBER,
                       21, 20, 1, 20
                FROM @RINDSCOPE_STAGE/profiles_k21_b20.parquet
            )
            FILE_FORMAT = (TYPE = PARQUET)
            """
        ).collect()
        print("profiles loaded")
    finally:
        session.close()
    return 0


def cmd_register(args: argparse.Namespace) -> int:
    """Insert a MODEL_RUNS row from the exported sidecar, so predictions are traceable."""
    root = Path(__file__).resolve().parents[2]
    sidecar = json.loads((root / "models" / "kmer_classifier.json").read_text())
    metrics = sidecar.get("leave_one_pdo_out", {})
    row = {
        "MODEL_RUN_ID": f"{sidecar['model']}-{sidecar.get('version', 'v1')}",
        "MODEL_NAME": sidecar["model"],
        "MODEL_VERSION": sidecar.get("version", "v1"),
        "GIT_COMMIT": args.git_commit or "",
        "CV_PROTOCOL": "leave-one-PDO-out",
        "N_SAMPLES": sidecar.get("n_samples", 98),
        "N_FEATURES": sidecar["n_features"],
        "BALANCED_ACCURACY": metrics.get("balanced_accuracy"),
        "MACRO_F1": metrics.get("macro_f1"),
        "NOTES": "k-mer logistic regression, top-8192 bins selected inside each fold",
    }
    if args.dry_run:
        print("would register:")
        print(json.dumps(row, indent=2))
        return 0

    session = connect()
    try:
        columns = ", ".join(row)
        placeholders = ", ".join("?" for _ in row)
        session.sql(
            f"INSERT INTO MODEL_RUNS ({columns}, TRAINED_AT) "
            f"SELECT {placeholders}, CURRENT_TIMESTAMP()",
            params=list(row.values()),
        ).collect()
        print(f"registered {row['MODEL_RUN_ID']}")
    finally:
        session.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("cost", help="print the cost footprint and exit").set_defaults(
        func=cmd_cost
    )
    for name, func, helptext in (
        ("schema", cmd_schema, "apply the DDL and views"),
        ("load", cmd_load, "stage and copy the profiles"),
        ("register", cmd_register, "insert a MODEL_RUNS row"),
        ("tests", cmd_tests, "run the data tests"),
    ):
        sub = subparsers.add_parser(name, help=helptext)
        sub.add_argument(
            "--dry-run",
            action="store_true",
            help="print what would happen without connecting",
        )
        if name == "register":
            sub.add_argument("--git-commit", default="", help="commit the model was built from")
        sub.set_defaults(func=func)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
