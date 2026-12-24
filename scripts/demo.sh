#!/usr/bin/env bash
# The five-minute demo. Assumes `make up` has the stack running.
#
# Everything printed here is measured live against the running service; no number is quoted from
# a document.
set -euo pipefail

API="${RINDAPI:-http://localhost:8080}"
WEB="${RINDWEB:-http://localhost:8081}"
DATA="web/public/data/profiles"

bold() { printf '\n\033[1m%s\033[0m\n' "$1"; }
need() { command -v "$1" > /dev/null || { echo "need $1"; exit 1; }; }
need curl
need python3

# Scratch files for the two responses, cleaned up on exit.
PREDICTION="$(mktemp -t rindscope-prediction.XXXXXX.json)"
REJECTED="$(mktemp -t rindscope-rejected.XXXXXX.json)"
trap 'rm -f "$PREDICTION" "$REJECTED"' EXIT

bold "1. The service is up, and says what it is serving"
curl -fsS "$API/healthz" | python3 -m json.tool

bold "2. It publishes its own measured accuracy, not just a version"
curl -fsS "$API/model" | python3 -c '
import json, sys
model = json.load(sys.stdin)
metrics = model["leave_one_pdo_out"]
kmer = model["kmer"]
print("  model              " + model["model"])
print("  features served    {:,}".format(model["features"]))
print("  k-mer settings     k={}, 2^{} bins".format(kmer["k"], kmer["bits"]))
print("  balanced accuracy  {:.1%}  (chance is 14.3% over 7 families)".format(
    metrics["balanced_accuracy"]))
print("  macro F1           {:.1%}".format(metrics["macro_f1"]))
print()
print("  " + model["calibration_warning"])
'

bold "3. A real Swiss-type sample goes in"
SAMPLE="${SAMPLE:-ERR12063610}"
if [ ! -f "$DATA/$SAMPLE.json" ]; then
  echo "  no profile for $SAMPLE; run: make dashboard-data"
  exit 1
fi
python3 -c "
import json
profile = json.load(open('$DATA/$SAMPLE.json'))
print('  run          ' + profile['run_accession'])
print('  bins sent    {:,}'.format(len(profile['bins'])))
print('  total k-mers {:,}'.format(profile['total_kmers']))
"

bold "4. A prediction comes out"
START=$(date +%s%N)
curl -fsS -X POST "$API/predict" -H 'Content-Type: application/json' \
  --data-binary "@$DATA/$SAMPLE.json" > "$PREDICTION"
END=$(date +%s%N)
python3 -c "
import json
prediction = json.load(open('$PREDICTION'))
print('  predicted    ' + prediction['predicted_class'])
print('  confidence   {:.3f}'.format(prediction['confidence']))
print('  bins matched {:,} of {:,}'.format(prediction['matched_bins'], prediction['model_bins']))
print()
for family, probability in sorted(prediction['probabilities'].items(), key=lambda kv: -kv[1])[:4]:
    print('    {:6} {:7.3%}'.format(family, probability))
"
echo "  round trip   $(( (END - START) / 1000000 )) ms"

bold "5. It refuses a profile it cannot score"
# No -f here: the whole point is the error body, which -f throws away on a 4xx.
curl -sS -X POST "$API/predict" -H 'Content-Type: application/json' \
  -d '{"run_accession":"BAD","k":31,"bits":20,"bins":[1],"counts":[1],"total_kmers":100}' \
  -o "$REJECTED" -w '  HTTP %{http_code}\n'
python3 -c "
import json
print('  ' + json.load(open('$REJECTED'))['error'])
"

bold "6. Operational signal, including drift"
curl -fsS "${API%:*}:9090/metrics" 2>/dev/null \
  | grep -E '^rindapi_(matched_bin_fraction_count|requests_total)' | head -5 \
  || echo "  metrics on :9090 (not exposed in this run)"

bold "7. The dashboard"
echo "  $WEB  - cohort explorer, model comparison, sample map, attention diagnostics"
echo
echo "The honest summary: a linear model over k-mer counts beats a pretrained genomic"
echo "language model here, and the measurements that say so are in docs/results.md."
