# InfraSage engineering contract

## Project

InfraSage is a domain-agnostic Bayesian fault-diagnosis engine (Core V1)
with a Docker Voting App lab adapter. The supported launcher is
`./infrasage.sh`. It runs one investigation and prints the result as JSON.

## Architecture

### Core V1

- `backend/core/models.py` defines hypotheses, tests, observations, candidate
  bindings, evidence, and the investigation adapter protocol.
- `backend/core/orchestrator.py` owns the sequential loop, evidence admission,
  deduplication, budget accounting, and diagnosis or abstention.
- Keep `backend/core/` pure Python. Docker, Voting App, and `lab/` imports
  and domain-specific references are forbidden in this directory.
- Pass runtime behavior through typed candidate bindings and the adapter.
  Capability checks perform no provider I/O. A selected action executes once.
- `backend/optimization/planner.py` scores eligible tests using information gain
  and estimated costs. Keep planner inputs domain-agnostic.

### Providers and diagnosis

- `backend/collectors/` contains reusable provider code. The `docker*.py`
  modules handle Docker, `netdata.py` fetches Netdata snapshots, and
  `collection_orchestrator.py` coordinates snapshot collection.
- `tcp_probe.py` executes the bounded TCP helper defined in
  `tcp_probe_helper.py`. The helper reports `connected`, `refused`, `timeout`,
  `dns_error`, and `network_unreachable` as socket outcomes.
- `backend/diagnosis/bayesian.py` owns posterior updates and information gain.
- `backend/diagnosis/catalogue_loader.py` validates knowledge, tests, and
  probabilities. Use this loader for runtime and offline validation.
- `backend/diagnosis/catalogues/` contains the Voting App `knowledge.yaml`,
  `tests.yaml`, and `probabilities.json`. Keep app semantics in the data
  and the adapter.
- `backend/diagnosis/probability_estimator.py` fits likelihoods offline from
  labeled, admitted evidence. Preserve baseline priors and unmeasured rows.
  Keep held-out runs outside the training fold used to score them.

### Voting App lab

- `lab/compose.yaml` defines the lab topology. `lab/voting_app.py` handles
  ownership, lifecycle, fault scenarios, and restoration.
- `lab/voting_app_diagnostics.py` resolves Docker targets and normalizes
  probe evidence. It owns Redis and worker runtime checks, canonical Redis
  PING, and the worker TCP binding.
- `lab/voting-app-manifest.json` holds machine-local resource identities.
  Confirm manifest ownership before operations that change lab state.

### Tools and watchdog

- `backend/tools/` exposes Pydantic-validated LLM tools that wrap the lab
  and Core V1; `dispatch()` returns failures as data.
- `backend/agent/` uses those tools for bounded chat and offline commands.
  The local Codex CLI option explains tool results from the same command router.
- `backend/main.py` serves the FastAPI routes and zero-build browser console
  in `backend/api/`. The web interface exposes the read-only diagnostic tools.
- `backend/daemon/` is the read-only V2 watchdog. It verifies manifest
  ownership, watches owned containers and network detaches through filtered
  Docker events plus a fallback poll, and calls `run_investigation`. It never
  injects faults, restores, starts or restarts lab services. Incidents are
  appended to `experiments/data/daemon/incidents.jsonl`.

### CLI entry points

- `scripts/launch_voting_app.py` resolves the owned targets for the launcher.
- `scripts/demo_live_investigation.py` runs a bound live investigation.
- `scripts/demo_real_observation.py` demonstrates a Netdata observation.
- `scripts/run_voting_app_experiments.py` runs the experiment harness.
- `scripts/watch_voting_app.py` runs the watchdog (`./infrasage.sh watch`).
- `./infrasage.sh serve` starts the V2 web prototype on `127.0.0.1:8000`.
- `scripts/validate_catalogues.py` validates the bundled or alternate model.

## Version scope

| Version | Scope |
| --- | --- |
| V1 | Core V1, Voting App adapter, offline likelihood calibration |
| V2 | Continuous watchdog, FastAPI and chatbot prototype, future topology graph in `backend/twin/` and React UI in `frontend/` |
| V3 | Energy metering in `backend/energy/meter.py` and twin self-healing |

Keep V3 energy features out of current work. V1 uses estimated costs.
Treat V2 and V3 placeholders as reserved until that work is explicitly scoped.
The V2 continuous daemon is scoped as the read-only `backend/daemon/`
watchdog. FastAPI and the chatbot are available as a local prototype.
The topology graph and React UI remain reserved.

- Freeze the current 15-hypothesis catalogue and 4 probes during V1 prototype
  and chatbot development; do not add uncalibrated probes or hypotheses.
- Default live investigation parameters for `./infrasage.sh investigate` should
  use `max_attempts=5` and `confidence_threshold=0.80` (CLI-overridable via
  `--max-attempts` and `--confidence-threshold`; `max_attempts` maps to
  `StoppingConfig.max_tests`) so `worker_redis_connectivity` executes on
  network faults.

## Data and safety

- Never commit `lab/voting-app-manifest.json`, anything under
  `experiments/data/`, or the generated artifact
  `backend/diagnosis/generated/probabilities.calibrated.json`.
- Require an explicit request for `--allow-fault-injection` and a
  manifest-owned lab before injecting any fault.
- Keep execution failures and unavailable checks out of likelihood updates.
  Preserve provenance and evidence-group boundaries for completed observations.
- Keep the bundled research catalogue intact during offline fitting. Use a
  separate output path until promotion is explicitly requested.

## Mandatory verification

Activate the project virtual environment and run from the repository root.
`pytest.ini` selects `tests/` and adds the root to the Python import path.

```sh
pytest
python3 -m pytest
python3 scripts/validate_catalogues.py
rg -n "(docker|voting_app|lab\.)" backend/core/
git diff --check
```

Both pytest invocations must collect the same suite and pass. The prototype
suite includes 527 tests. The Core search must return zero matches
(`rg` exit status 1). Catalogue validation and the whitespace check must pass.
When generating a model, validate it with
`python3 scripts/validate_catalogues.py --probabilities PATH`.
