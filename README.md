# InfraSage

InfraSage investigates infrastructure problems by choosing diagnostic checks,
collecting real evidence and updating the probabilities of possible causes.
The current version is a research prototype tested with Docker’s Example Voting App.

## Quick start

You need **Python 3.12 or newer**, Python venv/pip support, **Docker Engine** and
**Docker Compose v2**. Docker must be running and accessible to your user.
Run these commands in the repository directory:

```bash
# First time: install dependencies and build the diagnostic helper.
./infrasage.sh setup

# Start the Voting App, verify it works and run one investigation.
./infrasage.sh start
```

Setup needs internet access to install dependencies and download the helper base
image. The first start may also download the five pinned application images.
Download/build time depends on your connection; later starts reuse local images.
No virtual environment activation or manual container IDs are needed.

`start` creates an isolated lab on the first run and reuses its ownership-checked
project on later runs. It prints the Vote and Result URLs; open those addresses in
your browser. Ports are assigned dynamically. It also submits a synthetic vote and
checks that it reaches PostgreSQL before launching an investigation.

After startup:

1. Open the printed **Vote** URL and choose an option.
2. Open the printed **Result** URL to see the votes.
3. Read the investigation JSON in the terminal for the checks, evidence and result.
4. Run `./infrasage.sh investigate` whenever you want another diagnostic run.

Running `./infrasage.sh` with no arguments is the same as `./infrasage.sh start`.
You can also call the script by its full path from another directory.

## Everyday commands

```bash
./infrasage.sh status       # Container states and current application URLs
./infrasage.sh investigate  # Run another investigation against the current app
./infrasage.sh watch        # Read-only watchdog; records incidents
./infrasage.sh serve        # Open the diagnostic console on port 8000
./infrasage.sh stop         # Remove the app containers, networks and volumes
./infrasage.sh help         # Command reference
```

Use `investigate` to inspect an existing problem: it does not restart the application
or require a healthy voting workflow. Use `start` when bringing up the lab; its
baseline verification must succeed before the investigation starts.
The application stays running after an investigation finishes.

## Web console

Run `./infrasage.sh serve` and open the console at `127.0.0.1:8000`. Use
`--host` or `--port` to override the bind address. The console shows the
latest posterior or the catalogue priors, status, and quick actions for
read-only diagnostics. Chat supports the offline commands `status`,
`inspect <service>`, `logs <service>`, `events`, `probe`, `investigate`,
`trace`, `incidents`, `incident`, and `explain [hypothesis]`.

The chat agent uses 15 read-only tools. None of them changes lab state.
With `INFRASAGE_AGENT_TWIN_VALIDATION=1` in `.env`, it also gets `validate_in_twin`, which
reproduces a suspected cause in a disposable sandbox copy (never the real lab) and
reports whether the sandbox shows the same probe pattern.

| Layer | Tool | Returns |
| --- | --- | --- |
| Evidence | `list_services` | Status, health, restarts, networks, ports and UI URLs per service |
| Evidence | `inspect_service` | Exit code, OOM kill, health-check output and command (never env vars) |
| Evidence | `get_logs` | Bounded, redacted log lines with a substring filter |
| Evidence | `get_recent_events` | Owned container and network lifecycle events |
| Evidence | `test_connectivity` | One TCP connect between services on a shared network |
| Evidence | `explain_path` | Static network path between two services; opens no connection |
| Evidence | `get_config_diff` | Container versus image config: image identity, command and environment key names |
| Inference | `run_probe` | One catalogued Bayesian probe and its posterior |
| Inference | `run_investigation` | Bayesian verdict (HEALTHY, DIAGNOSED or ABSTAIN) and an `investigation_id`; `resume_from` continues a run from its stored posterior |
| Inference | `get_investigation` | Step-by-step trace of a stored investigation |
| Inference | `list_incidents`, `get_incident` | Watchdog incidents and their verdicts |
| Inference | `explain_hypothesis` | Catalogue priors, likelihoods and live observability |
| Inference | `compare_hypotheses` | The probes that separate two causes most, with each expected outcome |
| Inference | `assess_investigation` | A deterministic critique of a stored result: margin, contradictions, collection failures, unused separating probes and a recommended action |

Evidence results never update the Bayesian posterior. To score the configured
LLM on synthetic replay scenarios without touching the lab, run
`python3 scripts/eval_agent.py`.

Set `INFRASAGE_LLM_API_KEY` to enable LLM chat. It falls back to
`DEEPSEEK_API_KEY` or `OPENAI_API_KEY` when unset. Configure
`INFRASAGE_LLM_BASE_URL` and `INFRASAGE_LLM_MODEL` together for the intended
provider. The defaults are DeepSeek and `deepseek-chat`. A loopback
OpenAI-compatible endpoint can run without a key. Settings can also be
loaded from a local `.env` when `python-dotenv` is installed. A non-empty
value in `.env` wins over the same variable exported in the shell, so a stale
export cannot send an old key; an empty `.env` value falls back to the shell.

For a local demo with an existing Codex CLI login, run
`INFRASAGE_LLM_PROVIDER=codex ./infrasage.sh serve` or set
`INFRASAGE_LLM_PROVIDER=codex` in `.env`. The console uses the CLI's saved
login and default model. Try **Run an investigation** in chat. InfraSage
selects and runs one read-only tool for a supported command, then sends its
diagnostic summary to Codex for a short explanation. Exact values come from
the tool. If Codex is unavailable, the console still shows the tool result.
Set `INFRASAGE_LLM_PROVIDER=api` to return to HTTP API tool calling.

## Watchdog

Run `./infrasage.sh watch` to start the read-only monitor. It watches the owned
containers and networks, investigates a failure, and appends the verdict to
`experiments/data/daemon/incidents.jsonl`. It never starts, stops or injects a
fault. Use `--interval` and `--cooldown` to tune it, or `--once` for one cycle.

## OpenCode

This repository includes `opencode.json` and `AGENTS.md` for OpenCode V2. Check
the configured servers:

```bash
opencode mcp list
```

`context7`, `docker`, `postgres`, `fs`, `git` and `github` connect out of the
box. `redis` connects only while the twin lab runs on `127.0.0.1:6379`.
See [AGENTS.md](AGENTS.md) for the tool workflow and safety rules.

## How it works

```text
Start the Voting App
    → Resolve and validate its Redis and worker targets
    → Choose a diagnostic using information gain and estimated energy cost
    → Collect evidence and update possible-cause probabilities
    → Repeat within the test/time/energy limits
    → Return HEALTHY, a diagnosis, or ABSTAIN with a detailed JSON trace
```

An investigation can select 18 runtime-bound checks across all five services
and the host:

| Area | Checks |
| --- | --- |
| Runtime | Redis, worker and Postgres container state; worker PID 1 state (so a frozen worker is visible); worker exit reason (clean stop, crash, OOM kill) |
| Service health | Redis PING; `pg_isready` inside the db container |
| Connectivity | TCP from worker to Redis and to db, vote to Redis, and result to db, each from the source container's network namespace (`connected`, `refused`, `timeout`, `dns_error`, `network_unreachable`) |
| Topology | Worker attachment to the owned Redis and db networks (survives a worker exit) |
| Frontends | Vote and result HTTP on their loopback ports |
| Logs | Worker error signature over the last 120 s (Redis, Postgres or other error) |
| Host | CPU load, available memory and Docker-root disk usage |

The catalogue keeps `availability.live: false` and `live_binding: null` for
these 18 probes. The Voting App adapter binds them at runtime. In this
repository, `live: true` means a statically verified binding, not a probe that
can run.

The catalogue includes a `no_fault` hypothesis for the healthy baseline. When it
passes the confidence threshold, the launcher reports `HEALTHY` rather than
naming a fault.

If Redis has no current IP or the helper image is unavailable, the public
launcher falls back to Redis runtime inspection. The public launcher probes the
owned Redis endpoint. To investigate a suspected wrong endpoint, supply that
endpoint explicitly to `scripts/demo_live_investigation.py`.

The planner chooses the checks automatically once an investigation starts.
The [Core V1 loop](backend/core/orchestrator.py) accepts typed bindings and
observations. The [Voting App adapter](lab/voting_app_diagnostics.py) owns
Docker identities, probe execution and provenance. The launcher runs one
investigation and prints its JSON to the terminal. The Voting App containers
provide the Vote and Result pages.

## Reading the result

The JSON includes observations, updated beliefs, selected checks, estimated costs
and the final stopping reason. **HEALTHY** means the `no_fault` baseline passed
the threshold. **DIAGNOSED** names the leading fault. **ABSTAIN means there is
insufficient evidence to name a cause confidently.** A successful command exit
means the investigation finished; check the trace for failed or unavailable probes.

The live launcher uses a research model calibrated on this Voting App lab
(`0.3.0+offline`, 90 fault-injection runs over 9 scenarios). In 3-fold
cross-validation at the 0.80 threshold, each held-out run was scored by a model
fitted without it:

| Measure | Engineering-estimate model | Calibrated model |
| --- | ---: | ---: |
| Fault runs correctly diagnosed | 80.0% | 100% (80/80) |
| Wrong diagnoses | 0 | 0 |
| Healthy runs reported HEALTHY | 100% | 100% (10/10) |

Limits:

- These scores replay all 18 probes; a live investigation stops after at
  most 8.
- The smoothing settings were chosen on the same cross-validation.
- The calibration covers one host and the pinned images only.
- The host-pressure, wrong-endpoint and Postgres-saturation hypotheses have no
  scenario and keep engineering estimates.
- Generalising to other Docker or Linux applications is future work: it needs
  role-based hypothesis templates, topology discovery and calibration across
  several apps.

The planner's energy costs remain estimates.

## Offline likelihood calibration

Collect labelled runs on the manifest-owned lab. Every fault scenario injects
a real fault and restores the lab afterwards, so this step needs an explicit
`--allow-fault-injection`:

```bash
./infrasage.sh setup   # builds the TCP probe helper image if needed
python3 scripts/run_voting_app_experiments.py --helper-image infrasage-tcp-probe:phase2b1 \
    --scenario all --repeat 10 --allow-fault-injection   # writes experiments/data/phaseB/
python3 -m backend.diagnosis.probability_estimator --input experiments/data/phaseB \
    --alpha 0.1 --prior-strength 5 \
    --baseline-probabilities backend/diagnosis/catalogues/probabilities.prior.json
python3 scripts/validate_catalogues.py --probabilities backend/diagnosis/generated/probabilities.calibrated.json
```

The nine scenarios are:

- `healthy` (labelled `no_fault`);
- `redis_stopped`, `redis_port_unavailable` and `worker_network_interruption`;
- `db_stopped`, `worker_stopped`, `vote_stopped` and `result_stopped`;
- `worker_db_network_interruption`.

Experiment runs execute every bound probe, without stopping early, so each
likelihood row gets data.

The estimator fits each measured row with a Dirichlet prior. The prior is
`alpha` pseudo-counts per outcome plus `--prior-strength` pseudo-runs shaped
like the engineering estimate in `probabilities.prior.json`. Outcomes never
seen in training therefore keep a share of the estimate instead of dropping to
near zero. It writes an ignored artifact under `backend/diagnosis/generated/`
and leaves the bundled catalogue intact; promotion is a separate, explicit
step. It replays held-out runs at the 0.80
launcher threshold and prints:

- a stratified holdout and three-fold cross-validation;
- top-1 and selective accuracy;
- wrong-diagnosis and healthy false-alarm rates;
- a per-scenario correct/wrong/abstain table. See the [evaluation method and options](docs/MATHEMATICAL_ENGINE.md#offline-likelihood-calibration)
and the [calibration manifest](backend/diagnosis/catalogues/calibration_manifest.json).

## Digital twin

The digital twin (`backend/twin/`) is an offline fault-injection lab that
produces labelled runs for calibration and evaluation. It has its own Docker
Compose project, `infrasage-lab`, built from the Voting App source in `lab/`
with `lab/compose.twin.yaml` and `lab/docker-compose.infrasage.yml`. It is
separate from the launcher's demo lab. The twin publishes fixed loopback ports
(8080, 8081, 6379, 5432, 19999) and the demo lab random ones, so both can run.

Each run follows the same sequence:

1. Reset the lab and check that a vote reaches the result page.
2. Apply a warm-up workload.
3. Inject one fault from `backend/twin/catalogues/faults.yaml` and verify it.
4. Write the ground-truth label to a write-once store.
5. Diagnose through `backend/api/investigate.py`, which uses the same calibrated
   engine and 18 runtime-bound probes as `./infrasage.sh investigate`.
6. Score the run, revert the fault and tear the lab down.

Calibration-split runs execute every bound probe. Nothing in the diagnostic
code can import the twin, and `backend/twin/tests/test_isolation.py` enforces this.

Twin data feeds the same estimator as the demo-lab calibration:

```bash
python3 -m backend.twin.scoring.export_traces          # experiments/runs -> experiments/data/twin
python3 -m backend.diagnosis.probability_estimator --input experiments/data/twin \
  --baseline-probabilities backend/diagnosis/catalogues/probabilities.prior.json \
  --alpha 0.1 --prior-strength 5 --output /tmp/twin-model.json
```

The twin lab uses one `back-tier` network where the demo lab uses two, so its
results measure how well the calibrated model transfers. Merging twin data into
the bundled model is a separate decision.

`./test_twin.sh` runs the unit tests, starts the twin lab, checks a baseline
vote, and runs one full experiment. Because it **injects a fault**, run it only
on a disposable Docker host. Energy measurement through RAPL is optional and
twin-only. Without it, every value is recorded as `not_measured`. See the
[twin guide](docs/DIGITAL_TWIN_DEVELOPMENT_GUIDE.md), [lab host setup](docs/LAB.md)
and [status](docs/STATUS.md).

## Future layers

1. **Twin-driven validation and repair.** The twin records calibration runs.
   Selective live validation and repair verification remain future work.
2. **Energy-aware planning.** `backend/energy/meter.py` measures energy for twin
   runs only. The planner still uses estimated costs.
3. **Operational automation.** The read-only watchdog records incidents.
   Automatic repair remains future work.
4. **React dashboard.** The V2 console is served directly by FastAPI. The
   separate React entry point in `frontend/src/App.tsx` remains reserved.

## Troubleshooting

- **Docker unavailable:** start Docker and check your user’s Docker access.
- **Missing dependencies or outdated helper:** rerun `./infrasage.sh setup`.
- **Startup verification fails:** use `./infrasage.sh status` and inspect the lab
  containers’ logs. A healthy check allows about 75 seconds for the vote path.
- **Manifest/ownership error:** inspect `lab/voting-app-manifest.json` and the
  existing Docker resources. The launcher refuses to silently adopt unrelated
  containers. Do not delete the manifest to bypass a setup failure.
- **Existing application is broken:** use `investigate`; `start` requires a healthy
  baseline. Controlled fault testing and explicit restoration are documented below.

The generated manifest contains machine-specific resource identities and is not
committed. Preserve it while its lab exists. `./infrasage.sh stop` removes the
lab containers, networks and database volumes, then deletes the manifest.

## Development and detailed documentation

Run the mathematical example without Docker:

```bash
.venv/bin/python -m backend.diagnosis.example
```

Run either command from the repository root with the virtual environment active.
Both select the same suite through `pytest.ini`.

```bash
pytest
python3 -m pytest
```

- [Mathematical engine, assumptions and simulation commands](docs/MATHEMATICAL_ENGINE.md)
- [Project overview](docs/PROJECT_OVERVIEW.md) and [review](docs/PROJECT_REVIEW.md)
- [Implementation and catalogue strategy](docs/IMPLEMENTATION_NOTES.md)
- [Lab setup and constraints](docs/LAB.md)
- [Manual collector checks](docs/MANUAL_CHECKS.md)
- [Digital twin development guide](docs/DIGITAL_TWIN_DEVELOPMENT_GUIDE.md) and [phase status](docs/STATUS.md)
