# rindscope. `make help` lists what each target does.
#
# Every target here is one that was actually run; nothing is aspirational.

SHELL := /bin/bash
PY := py/.venv/bin/python
COMPOSE := docker compose -f infra/docker-compose.yml

.DEFAULT_GOAL := help

.PHONY: help
help: ## List the targets
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[1m%-18s\033[0m %s\n", $$1, $$2}'

# --- checks -----------------------------------------------------------------

.PHONY: test
test: test-rust test-go test-py test-web ## Run every test suite

.PHONY: test-rust
test-rust: ## cargo fmt, clippy and test
	cargo fmt --all -- --check
	cargo clippy --all-targets -- -D warnings
	cargo test --all

.PHONY: test-go
test-go: ## go vet and test (needs the onnxruntime library)
	cd go/rindapi && gofmt -l . && go vet ./... && go test ./...

.PHONY: test-py
test-py: ## ruff and pytest, excluding GPU-marked tests
	cd py && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd py && .venv/bin/pytest -q -m "not gpu"

.PHONY: test-web
test-web: ## typecheck, lint, test and build the dashboard
	cd web && npx tsc --noEmit -p tsconfig.app.json && npm run lint && npm test && npm run build

.PHONY: test-sql
test-sql: ## Dry-run the Snowflake loader (connects to nothing)
	$(PY) py/scripts/snowflake_load.py schema --dry-run
	$(PY) py/scripts/snowflake_load.py tests --dry-run

.PHONY: test-tf
test-tf: ## terraform fmt and validate
	terraform -chdir=infra/terraform fmt -check -diff
	terraform -chdir=infra/terraform init -backend=false -input=false
	terraform -chdir=infra/terraform validate

# --- setup ------------------------------------------------------------------

.PHONY: onnxruntime
onnxruntime: ## Fetch the ONNX Runtime shared library (not vendored in git)
	./scripts/fetch_onnxruntime.sh

.PHONY: api-client
api-client: ## Regenerate the TypeScript client from api/openapi.yaml
	cd web && npm run generate:api

# --- pipeline ---------------------------------------------------------------

.PHONY: sketch
sketch: ## Sketch k-mer profiles from the downloaded FASTQ (about 7 s)
	cargo build --release -p rindkmer
	./target/release/rindkmer sketch \
	  --manifest data/raw/manifest.tsv \
	  --fastq-dir data/raw/fastq \
	  --out data/profiles/profiles_k21_b20.parquet

.PHONY: dashboard-data
dashboard-data: ## Rebuild the dashboard's JSON (reuses cached cross-validation)
	cd py && .venv/bin/python scripts/export_dashboard_data.py --profiles

.PHONY: export
export: ## Re-export the ONNX model (about 12 min: 44 folds of feature selection)
	cd py && .venv/bin/python scripts/export_onnx.py --top-k 8192

.PHONY: figures
figures: ## Regenerate the README figures (light and dark SVG, stdlib only)
	python3 py/scripts/make_figures.py

# --- running ----------------------------------------------------------------

.PHONY: up
up: ## Bring up the API and dashboard in containers
	$(COMPOSE) up --build -d rindapi web
	@echo "dashboard  http://localhost:8081"
	@echo "api        http://localhost:8080/healthz"
	@echo "metrics    http://localhost:9090/metrics"

.PHONY: up-gpu
up-gpu: ## Same, with the CUDA image (needs the NVIDIA container toolkit)
	$(COMPOSE) --profile gpu up --build -d

.PHONY: down
down: ## Stop the stack
	$(COMPOSE) down

.PHONY: logs
logs: ## Follow the service logs
	$(COMPOSE) logs -f rindapi

.PHONY: demo
demo: ## Run the five-minute demo script against a running stack
	./scripts/demo.sh
