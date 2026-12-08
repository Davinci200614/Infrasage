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
./infrasage.sh help         # Command reference
```

Use `investigate` to inspect an existing problem: it does not restart the application
or require a healthy voting workflow. Use `start` when bringing up the lab; its
baseline verification must succeed before the investigation starts.
The application stays running after an investigation finishes.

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
The launcher runs one investigation and then exits. **Continuous monitoring,
automatic incident detection and automatic repairs are not implemented.**
The web dashboard is not started by this launcher; the investigation output is
printed in the terminal.
The API and InfraSage dashboard are currently empty placeholders; you do not need
Node.js or a separate web server to run this pipeline. The Vote and Result pages
are provided by the Voting App containers.

## Reading the result

The JSON includes observations, updated beliefs, selected checks, estimated costs
and the final stopping reason. **ABSTAIN means there is insufficient evidence to
name a cause confidently.** A successful command exit means the investigation
finished; check the trace for failed or unavailable probes.

Priors, likelihoods and energy costs are provisional research values. They are not
calibrated confidence scores or measured energy consumption. All four recorded
real Voting App validation scenarios abstained, and some fault probes failed or
timed out. This is a working investigation pipeline, not validated production
root-cause diagnosis.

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

Run the automated tests:

```bash
.venv/bin/python -m pytest -q tests
```

- [Mathematical engine, assumptions and simulation commands](docs/MATHEMATICAL_ENGINE.md)
- [Live investigation configuration and trace format](docs/PHASE2B2_AUTONOMOUS_INVESTIGATION.md)
- [Voting App validation, controlled faults and restoration](docs/PHASE2C_VOTING_APP_VALIDATION.md)
- [Worker-to-Redis diagnostic and helper details](docs/PHASE2B1_WORKER_REDIS_CONNECTIVITY.md)
- [Pipeline fault-test results and readiness improvements](docs/PIPELINE_READINESS.md)
