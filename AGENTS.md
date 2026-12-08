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
- `lab/voting_app_probes.py` holds the 13 extended probes across all five
  services and the host: Postgres runtime and `pg_isready`, TCP between
  services, vote and result HTTP, worker network attachment, exit reason and
  log signature, and host CPU, memory and disk pressure. A `ProbeContext`
  carries their manifest-owned identities. Each probe measures once and
  never changes lab state.
- `lab/investigation_service.py` resolves the probe context from the owned
  lab. It reports a confident `no_fault` leader as `HEALTHY`; Core's
  `Decision` values are unchanged.
- `lab/voting-app-manifest.json` holds machine-local resource identities.
  Confirm manifest ownership before operations that change lab state.

### Tools and watchdog

- `backend/tools/` exposes 11 read-only, Pydantic-validated LLM tools;
  `registry.dispatch()` returns failures as data with `warnings`.
  - The evidence layer (`evidence.py`: `list_services`, `inspect_service`,
    `get_logs`, `get_recent_events`, `test_connectivity`) returns bounded,
    redacted facts. It never feeds likelihood updates, so it is compatible
    with the catalogue. Never return container environment variables.
  - The inference layer (`diagnosis.py`, `incident_tools.py`: `run_probe`,
    `run_investigation`, `get_investigation`, `list_incidents`,
    `get_incident`, `explain_hypothesis`) wraps Core V1 and the daemon log.
  - `lab_access.py` owns manifest checks, `store.py` the thread-safe
    investigation store, and `redaction.py` credential masking.
  - `backend/` must not import from `scripts/`; shared launcher logic lives in
    `lab/investigation_service.py`.
- `backend/agent/` uses those tools for bounded chat and offline commands.
  The local Codex CLI option explains tool results from the same command router.
  `backend/agent/evaluation.py` and `scripts/eval_agent.py` score the agent on
  synthetic replay scenarios in `tests/agent_eval/fixtures/`.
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

- The catalogue has 16 hypotheses (15 faults plus the `no_fault` healthy
  baseline) and 22 tests, 17 of them live probes. Add a probe or hypothesis
  only with all of the following:
  - a catalogue entry;
  - a likelihood row in every test;
  - an evidence group;
  - an executor with a mocked unit test;
  - either a fault-injection scenario in `lab/voting_app.py` or an explicit
    "uncalibrated" marking in `probabilities.json` assumptions.
- `probabilities.json` is the promoted model calibrated on 90 Voting App
  fault-injection runs (Dirichlet fit, `alpha=0.1`, prior strength 5).
  `probabilities.prior.json` is the engineering-estimate model it was fitted
  from. Always refit from the prior file (`--baseline-probabilities`), never
  from an already-calibrated model. The calibration covers this Voting App lab
  only. The host-pressure, wrong-endpoint and Postgres-saturation rows remain
  engineering estimates.
- Default live investigation parameters for `./infrasage.sh investigate` should
  use `max_attempts=8` and `confidence_threshold=0.80` (CLI-overridable via
  `--max-attempts` and `--confidence-threshold`; `max_attempts` maps to
  `StoppingConfig.max_tests`) with a 45 s deadline, so the planner can reach
  the extended probes on multi-service faults.

## Data and safety

- Never commit `lab/voting-app-manifest.json`, anything under
  `experiments/data/`, or the generated artifact
  `backend/diagnosis/generated/probabilities.calibrated.json`.
- Require an explicit request for `--allow-fault-injection` and a
  manifest-owned lab before injecting any fault.
- Keep execution failures and unavailable checks out of likelihood updates.
  Preserve provenance and evidence-group boundaries for completed observations.
- Keep the bundled research catalogue intact during offline fitting. Use a
  separate output path until promotion is explicitly requested. Validate a
  candidate model before promotion, and keep held-out fault-pattern tests
  passing after it.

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
suite includes 653 tests. The Core search must return zero matches
(`rg` exit status 1). Catalogue validation and the whitespace check must pass.
When generating a model, validate it with
`python3 scripts/validate_catalogues.py --probabilities PATH`.
