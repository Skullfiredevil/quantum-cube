#!/usr/bin/env bash
# A tiny query demo against the running Cube instance (dev mode, no token).
set -euo pipefail
BASE=http://localhost:4000/cubejs-api/v1/load

q() { curl -s -G --data-urlencode "query=$1" "$BASE"; }

show() { echo "== $2"; echo "$1" | python -c "import json,sys; r=json.load(sys.stdin); print(r.get('error') or json.dumps(r.get('data'), indent=1)[:1200])"; }

echo
show "$(q '{"measures":["runs.run_count","runs.total_shots","runs.avg_fidelity","runs.failure_rate"]}')" \
  "The lab, overall"

show "$(q '{"measures":["quantum_experiments.avg_chsh_s","quantum_experiments.bell_violation_rate"],"dimensions":["quantum_experiments.backend"],"filters":[{"member":"quantum_experiments.experiment","operator":"equals","values":["bell_state"]},{"member":"quantum_experiments.is_simulator","operator":"equals","values":["false"]}],"order":{"quantum_experiments.avg_chsh_s":"desc"}}')" \
  "Bell violations by QPU (local realism, losing on every backend)"

show "$(q '{"measures":["collapse_log.total_counts"],"dimensions":["collapse_log.bitstring"],"filters":[{"member":"collapse_log.experiment","operator":"equals","values":["bell_state"]},{"member":"collapse_log.is_simulator","operator":"equals","values":["false"]}],"order":{"collapse_log.total_counts":"desc"},"limit":4}')" \
  "Where Bell shots collapse on hardware"

show "$(q '{"measures":["quantum_experiments.avg_fidelity"],"dimensions":["quantum_experiments.experiment","quantum_experiments.is_simulator"],"order":{"quantum_experiments.avg_fidelity":"asc"}}')" \
  "Hardest experiments (fidelity: simulators vs QPUs)"

show "$(q '{"measures":["quantum_experiments.avg_fidelity"],"timeDimensions":[{"dimension":"quantum_experiments.ran_at","granularity":"month","dateRange":["2026-01-01","2026-12-31"]}],"dimensions":[],"order":{"quantum_experiments.ran_at":"asc"}}')" \
  "Does mitigation+calibration pay off? (fidelity by month, 2026)"

show "$(q '{"measures":["quantum_experiments.avg_fidelity","quantum_experiments.run_count"],"dimensions":["quantum_experiments.mitigation"],"filters":[{"member":"quantum_experiments.is_simulator","operator":"equals","values":["false"]}]}')" \
  "Error mitigation: worth the queue time?"
