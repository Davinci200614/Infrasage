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
./infrasage.sh serve        # Open the diagnostic console on port 8000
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
read-only diagnostics. Chat supports the offline commands `status`, `probe`,
`investigate`, and `explain`.

Set `INFRASAGE_LLM_API_KEY` to enable LLM chat. It falls back to
`DEEPSEEK_API_KEY` or `OPENAI_API_KEY` when unset. Configure
`INFRASAGE_LLM_BASE_URL` and `INFRASAGE_LLM_MODEL` together for the intended
provider. The defaults are DeepSeek and `deepseek-chat`. A loopback
OpenAI-compatible endpoint can run without a key. Settings can also be
loaded from a local `.env` when `python-dotenv` is installed.

For a local demo with an existing Codex CLI login, run
`INFRASAGE_LLM_PROVIDER=codex ./infrasage.sh serve` or set
`INFRASAGE_LLM_PROVIDER=codex` in `.env`. The console uses the CLI's saved
login and default model. Try **Run an investigation** in chat. InfraSage
selects and runs one read-only tool for a supported command, then sends its
diagnostic summary to Codex for a short explanation. Exact values come from
the tool. If Codex is unavailable, the console still shows the tool result.
Set `INFRASAGE_LLM_PROVIDER=api` to return to HTTP API tool calling.

## How it works

```text
Start the Voting App
    → Resolve and validate its Redis and worker targets
    → Choose a diagnostic using information gain and estimated energy cost
    → Collect evidence and update possible-cause probabilities
    → Repeat within the test/time/energy limits
    → Return a diagnosis or ABSTAIN with a detailed JSON trace
```

An investigation can select four live checks:

- Redis container runtime state.
- Worker container runtime state.
- Redis PING over the canonical TCP listener inside the Redis container.
- TCP reachability to the selected endpoint from the worker's network namespace.
  This check reports `connected`, `refused`, `timeout`, `dns_error`, or
  `network_unreachable` when the helper returns a verified sample.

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
and the final stopping reason. **ABSTAIN means there is insufficient evidence to
name a cause confidently.** A successful command exit means the investigation
finished; check the trace for failed or unavailable probes.

The live launcher uses the provisional research catalogue. In the December 8 lab
dataset, all 24 runs abstained at the 95% threshold. The offline likelihood fit
is a separate research artifact, and the planner's energy costs remain estimates.

## Offline likelihood calibration

With the virtual environment active and the local traces present, run:

```bash
python3 -m backend.diagnosis.probability_estimator --input experiments/data/p2-calibration-2026-12-08
python3 scripts/validate_catalogues.py --probabilities backend/diagnosis/generated/probabilities.calibrated.json
```

The command writes an ignored artifact under `backend/diagnosis/generated/`
and leaves the baseline catalogue intact. It prints results for a stratified
holdout and three-fold cross-validation. See the [evaluation method and options](docs/MATHEMATICAL_ENGINE.md#offline-likelihood-calibration)
and the [live trace findings](docs/PIPELINE_READINESS.md#december-8-calibration-dataset).

## Future layers

1. **Digital Twin.** `backend/twin/manager.py` is reserved for twin-based scenario execution.
2. **Energy Meter.** `backend/energy/meter.py` is reserved for measured energy costs.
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
committed. Preserve it while its lab exists. This launcher does not remove lab
containers, networks or database volumes.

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
- [Live investigation configuration and trace format](docs/PHASE2B2_AUTONOMOUS_INVESTIGATION.md)
- [Voting App validation, controlled faults and restoration](docs/PHASE2C_VOTING_APP_VALIDATION.md)
- [Worker-to-Redis diagnostic and helper details](docs/PHASE2B1_WORKER_REDIS_CONNECTIVITY.md)
- [Pipeline fault-test results and readiness improvements](docs/PIPELINE_READINESS.md)
