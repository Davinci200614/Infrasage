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
  An outcome below the open-world threshold re-opens
  `StoppingConfig.unknown_hypotheses` at their initial prior. Healthy outcomes
  reserve no mass for them.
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

- `backend/tools/` exposes 15 read-only, Pydantic-validated LLM tools plus one
  opt-in sandbox action tool, `validate_in_twin`. No tool changes the real lab.
  `registry.dispatch()` returns failures as data with `warnings`.
  The tools serve the active application (`lab/apps/registry.py`, see
  Applications below), and application names come only from its adapter
  descriptor (for the Voting App, `lab/voting_app_descriptor.py`: services and UI
  services from `lab/compose.yaml`, aliases, pipeline, live probes, open-world
  hypotheses and default probes). Tool schemas, tool descriptions, the agent
  prompt, the offline router and the console (`GET /api/adapter`) read it. Do not
  add a second list; `tests/test_adapter_descriptor.py` fails on new name
  literals and on any application named in tools, agent, routes or console.
  `run_investigation`, `run_probe` and `validate_in_twin` share one
  process-wide lock, so only one live action runs at a time; a busy call
  returns failure data.
  - The sandbox action layer (`twin_validation.py`: `validate_in_twin`) exists
    only when the operator sets `INFRASAGE_AGENT_TWIN_VALIDATION=1` (process
    environment or `.env`) and the active app has a digital twin (only the
    Voting App); otherwise the model never sees it and dispatch
    refuses it. That setting is the standing explicit request for sandbox fault
    injection. It injects catalogued faults only into disposable `infrasage-sbx-*`
    copies, through `python -m backend.twin.agent_validation` in a separate
    process, so no diagnostic module imports `backend.twin`. The report carries
    only the hypotheses the agent named and probe outcomes, is labelled
    `sandbox_validation`, and never enters the likelihood update. It returns
    `confirmed`, `refuted` (with `differing_probes`), `not_testable` or
    `inconclusive`.
  - The evidence layer (`evidence.py`: `list_services`, `inspect_service`,
    `get_logs`, `get_recent_events`, `test_connectivity`, `explain_path`,
    `get_config_diff`) returns bounded, redacted facts. It never feeds likelihood
    updates, so it is compatible with the catalogue. Never return container
    environment variables; `get_config_diff` reports environment key names only.
  - The inference layer (`diagnosis.py`, `incident_tools.py`: `run_probe`,
    `run_investigation`, `get_investigation`, `list_incidents`,
    `get_incident`, `explain_hypothesis`, `compare_hypotheses`,
    `assess_investigation`) wraps Core V1 and the daemon log.
    `assess_investigation` reads a stored result and the catalogue only: leader,
    runner-up and margin, entropy, contradicting observations, collection
    failures, unused separating probes and a rule-based `recommended_action`
    (accept, refine, broaden or abstain). It runs no probe and computes no new
    probability. A HEALTHY result is not accepted while `healthy_unchecked_probes`
    lists an unused probe that could refute `no_fault`; the suggested refine sets
    `run_all_included`, so the threshold cannot stop that round before each listed
    probe reports (`StoppingConfig.minimum_successful_observations`).
  - `lab_access.py` opens the active app's ownership-checked lab, `store.py` the thread-safe
    investigation store, and `redaction.py` credential masking.
  - `backend/` must not import from `scripts/`; shared launcher logic lives in
    `lab/investigation_service.py`.
- `backend/agent/` uses those tools in a model-driven adaptive loop. The model
  gets the goal and every tool, chooses the order, and after each
  `run_investigation` reads the decision, the leaders, `failed_checks` and
  `skipped_checks`, calls `assess_investigation`, then accepts, refines,
  broadens (evidence tools) or abstains. A refine calls
  `run_investigation(resume_from=<id>, include_tests=[...])`. When the sandbox
  tool is enabled, the agent validates an accepted fault diagnosis, or an
  abstention narrowed to one or two suspects, with `validate_in_twin`; a refuted
  validation leads to a refine on `differing_probes`. One message allows at
  most 3 rounds, 24 probes, 1 validation, 14 tool calls and 120 seconds of
  investigation time; the validation takes no tool step and its sandbox time is
  not counted, and no message exceeds 900 seconds. `get_recent_events` marks
  events older than a container's current run (`before_current_start`), and the
  prompt forbids blaming the present on them. When the budget is spent, the last call asks the model for its answer.
  - `InvestigationRequest.excluded_tests` and `excluded_groups` keep a resumed
    round on the stored posterior, and `open_world_prior` (the catalogue prior)
    keeps the open-world re-open identical across rounds: resuming gives the
    same posterior as one run over the same evidence. Each resumed payload records
    the chain's consumed tests and groups, so a consumed probe or evidence group
    never reports twice, whatever round is resumed. The planner and the Bayesian engine stay the only decision
    makers, and the model never computes a probability.
  - The offline keyword router is the no-provider fallback only. The local Codex
    CLI option explains tool results from that router.
  - The chat reply carries `rounds`, each with the assessment the model asked
    for, and every tool call carries a plain-language `label`, a `summary` built
    from the tool's own data, its `layer` and `duration_ms`; live events carry the
    same, plus the model's own `note`. Replies follow one format (Verdict, What
    happened, Evidence, Still uncertain, Next step). The console renders a verdict
    card from `rounds` (never from the model's text), the step trace and a
    Markdown report; `GET /api/tools` lists the toolkit. It posts to `POST /api/chat/runs` and polls
    `GET /api/chat/runs/{id}`. Every finished chat, including synchronous
    `POST /api/chat`, appends one line to `experiments/data/agent/chat_runs.jsonl`.
    `ChatRequest.detail` (`brief`, `standard`, `detailed`) changes only the reply
    length; the headings and the numbers rule stay.
  - `backend/agent/evaluation.py` and `scripts/eval_agent.py` score the agent on
    synthetic replay scenarios in `tests/agent_eval/fixtures/`.
    `scenario_from_run` and `scripts/export_agent_scenarios.py` turn a frozen
    twin run into the same shape without using its label.
- `backend/main.py` serves the FastAPI routes and zero-build browser console
  in `backend/api/`. The web interface exposes the read-only diagnostic tools,
  the investigation timeline and the live chat run timeline. `static/index.html`
  holds the markup; `static/css/` and `static/js/` (classic scripts loaded in
  order, no build step) are served under `/static`. The console adds a command
  palette (Ctrl+K), a settings sheet, chat search, pin and rename, chat export and
  an Incidents tab. `backend/api/auth.py` adds an optional sign-in: with
  `INFRASAGE_CONSOLE_TOKEN` set, every `/api/` route except the session routes
  needs a bearer token or the HttpOnly cookie `POST /api/login` sets (an HMAC of
  the token). `GET/PUT /api/chats` keeps chats per application in
  `experiments/data/agent/chats/`; the browser copy is the offline cache.
  `tests/test_console_browser.py` drives the console in headless Firefox when
  Selenium is installed; CI installs it and fails if the test is skipped.
- `backend/daemon/` is the read-only V2 watchdog. It verifies manifest
  ownership of the active app, watches owned containers and network detaches through filtered
  Docker events plus a fallback poll, and calls `run_investigation`. It never
  injects faults, restores, starts or restarts lab services. Incidents are
  appended to `experiments/data/daemon/incidents.jsonl`. With `--agent` (or
  `INFRASAGE_WATCH_AGENT=1`), `backend/daemon/agent_follow_up.py` also asks the
  chat agent about each incident and stores its bounded answer as `agent_run`;
  the watchdog's own verdict is unchanged and no LLM means a recorded skip.

### Applications

- `lab/apps/registry.py` names the applications (`voting-app`, the default,
  `flask-mysql` and `compose`) and the active one, from `INFRASAGE_APP` (process
  environment, else `.env`). `./infrasage.sh --app NAME serve|watch` runs the
  console or watchdog on that app; other actions go to the app's own script.
  The choice is read once per process, because tool schemas are built from the
  active app's descriptor at import. Every app is a `LabApp`
  (`lab/apps/base.py`): name, title, descriptor, catalogue, `owned()` (an
  ownership-checked lab view), `investigate(...)` with the agent's round
  controls, and `probe(name)`. `GET /api/apps` lists them; `/api/adapter` adds
  the active app's title and start and watch commands.
- `lab/apps/voting_app.py` wraps the demo lab path unchanged. Apps whose probes
  are functions of resolved `Targets` share `ProbeTableAdapter`,
  `run_table_investigation` (the launcher's payload shape, resume and
  `run_all_included`) and `table_agent_check` (the agent's HEALTHY check) in
  `base.py`, and the read-only probe kit `lab/apps/probekit.py` (runtime, PID 1
  state, health, loopback HTTP, network attachment, and TCP through the pinned
  helper in the source container's namespace). A `run_all_included` round that
  attempted every probe judges the final posterior, so one probe that failed to
  collect cannot force ABSTAIN. Probe events reach the console through
  `lab/progress.py`.
- `lab/apps/flask_mysql/` runs the docker/awesome-compose `nginx-flask-mysql`
  sample, vendored unmodified in `upstream/` (see its `SOURCE.md`; the fixed
  sample password is replaced by a per-machine one in the ignored `state/`).
  `compose.infrasage.yml` only publishes random loopback ports and adds labels.
  The lab (`lab.py`, project `infrasage-app2`, ignored `manifest.json`) checks
  ownership before every change and offers five faults with verify and restore.
  `probes.py` holds nine read-only probes from the kit. Its catalogue is
  `backend/diagnosis/catalogues/flask_mysql/` (7 hypotheses, 9 tests,
  engineering estimates marked uncalibrated).
  `./infrasage.sh --app flask-mysql start|stop|status|investigate|inject|restore`
  runs it; `inject` and `calibrate --runs N` need `--allow-fault-injection`.
  `calibrate` writes estimator-format traces (label added after the diagnosis is
  frozen; even runs calibration, odd held out) to
  `experiments/data/apps/flask_mysql/`.
- `lab/apps/compose_app/` diagnoses any Docker Compose project with nothing
  hand-written. `start --file PATH [--file ...] [--name N]` runs it as
  `infrasage-c-N` with loopback-only random ports and a per-project token label;
  `adopt --project P --file PATH` attaches read-only. The ignored
  `state/<name>/` holds the manifest, the normalized config and the generated
  catalogue. `model.py` reads services, `depends_on`, networks and health checks,
  measures which published port speaks HTTP and the port each service listens
  on, and generates the descriptor, the probes and an uncalibrated catalogue
  (per service stopped, frozen and, with a health check, unhealthy; per service
  and network on a dependency path, detached) from written propagation rules.
  Faults (`stop`, `freeze`, `detach`) run only on projects InfraSage started.
  `INFRASAGE_COMPOSE_PROJECT` picks the project when several exist.

### CLI entry points

- `scripts/launch_voting_app.py` resolves the owned targets for the launcher.
- `scripts/demo_live_investigation.py` runs a bound live investigation.
- `scripts/demo_real_observation.py` demonstrates a Netdata observation.
- `scripts/run_voting_app_experiments.py` runs the experiment harness.
- `scripts/watch_voting_app.py` runs the watchdog on the active app (`./infrasage.sh [--app NAME] watch`).
- `scripts/compose_app_lab.py` and `scripts/flask_mysql_lab.py` run the other applications.
- `./infrasage.sh serve` starts the V2 web prototype on `127.0.0.1:8000`.
- `scripts/validate_catalogues.py` validates the bundled or alternate model.

### Digital twin

- `backend/twin/` is the offline fault-injection lab that produces labelled
  calibration and evaluation runs. `docs/DIGITAL_TWIN_DEVELOPMENT_GUIDE.md` is
  normative for it, and `docs/STATUS.md` tracks its phases. Where the guide
  conflicts with this file, stop and ask instead of choosing silently.
- The twin lab is its own Compose project, `infrasage-lab`, built from the
  Voting App source in `lab/{vote,result,worker,seed-data}/` with
  `lab/compose.twin.yaml` and `lab/docker-compose.infrasage.yml`. It is separate
  from the manifest-owned demo lab in `lab/compose.yaml`. The twin publishes
  fixed loopback ports (8080, 8081, 6379, 5432, 19999) and the demo lab random
  ones, so both can run; host-pressure probes then see their combined load.
- T1 matched sandbox: `backend/twin/topology.py` reads the manifest-owned lab,
  `backend/twin/sandbox.py` builds and runs one `infrasage-sbx-<id>` copy, and
  `backend/twin/parity.py` compares probe outcomes. The copy keeps the real
  image IDs, commands, health checks, network roles and network `internal`
  flags. It publishes only the loopback ports the real lab publishes, with a
  random host port. Environment values come only from the declared
  `lab/compose.yaml`. A running key that is neither declared nor an image
  default fails closed.
- T2 confirmation sandbox: `backend/twin/confirmation.py` takes an abstained
  result, reproduces each top suspect in its own fresh T1 sandbox, and compares
  the probe pattern with the real one. The evidence is labelled and never
  enters the likelihood update. A suspect with no catalogued fault is reported,
  not guessed. `scripts/confirm_sandbox.py` runs it and requires
  `--allow-fault-injection`. `confirm(hypotheses=[...])` validates named causes,
  including a diagnosed leader; `backend/twin/agent_validation.py` is the
  JSON-over-stdout entry point the agent tool uses.
  `scripts/agent_validation_smoke.py --allow-fault-injection` breaks the demo
  lab once, lets the agent investigate and validate, then restores it. The demo
  lab also offers `worker_frozen` and `worker_redis_endpoint_wrong`; a replay
  fixture whose measured verdict misses its label is marked `known_model_gap`.
  `scripts/score_held_out.py` scores fixed models on held-out traces.
  `run_sandbox_calibration.py --agent-check` runs the agent's HEALTHY check
  (`healthy_refuters`, no model) after a HEALTHY evaluation verdict and scores
  both verdicts (`diagnosis.agent_check`, `scored.agent_check`).
- The twin reaches diagnosis only through `backend/api/investigate.py`
  (`investigate(LabTarget, energy_client=None, *, exhaustive=False,
  agent_check=False)`). That
  bridge resolves the five services by Compose labels and runs the same
  calibrated engine, adapter and 19 runtime-bound probes as the launcher. The twin lab
  has a single `back-tier` network, so both probe network roles map to it; twin
  results test how the model transfers rather than re-measure it.
- Calibration-split runs use `exhaustive=True` (every bound probe, guide §14).
  The split comes from the seed, never from the fault.
- Ground-truth isolation: no diagnostic code (`backend/api`, `collectors`,
  `core`, `diagnosis`, `optimization`, `energy`, `tools`, `agent`, `daemon`, and
  the `lab/` adapter, probes and investigation service) may import
  `backend.twin`. `backend/twin/tests/test_isolation.py` enforces this. The
  fault label is written only after injection is verified and reaches the run
  record only after the diagnosis is frozen.
- One estimator: export verified runs with
  `python3 -m backend.twin.scoring.export_traces` (to `experiments/data/twin/`)
  and fit them with `backend.diagnosis.probability_estimator`, from the prior
  file and to a separate output path. Evaluate twin data on its own before any
  decision to merge it into the bundled model.
- Energy measurement (`backend/energy/meter.py`, `backend/twin/energy_client.py`)
  is optional and twin-only. Every energy value carries `energy_method`
  (`measured`, `estimated` or `not_measured`); never present an estimate as a
  measurement. The planner keeps estimated costs.
- `backend/twin/runner/sandbox.py` runs the experiment lifecycle on a matched
  T1 sandbox. `scripts/run_sandbox_calibration.py` requires
  `--allow-fault-injection`.
- The injector resolves each container by Compose project label and requires
  exactly one match. It refuses, before any Docker call, every project except
  `infrasage-lab` (the default) and `infrasage-sbx-<id>` (a sandbox). One fault per run, one run at a time, full teardown
  between runs. Live twin or sandbox runs inject faults and need an explicit
  request. Docker commands may need
  `sg docker -c '<command>'` if the shell predates the `docker` group.

## Version scope

| Version | Scope |
| --- | --- |
| V1 | Core V1, Voting App adapter, offline likelihood calibration |
| V2 | Continuous watchdog, FastAPI and chatbot prototype, digital twin calibration lab in `backend/twin/`; future topology graph and React UI in `frontend/` |
| V3 | Energy metering in `backend/energy/meter.py` and twin self-healing |

Keep V3 energy features out of current work. V1 uses estimated costs.
Treat V2 and V3 placeholders as reserved until that work is explicitly scoped.
The V2 continuous daemon is scoped as the read-only `backend/daemon/`
watchdog. FastAPI and the chatbot are available as a local prototype.
The topology graph and React UI remain reserved.

- The catalogue has 16 hypotheses (15 faults plus the `no_fault` healthy
  baseline) and 23 tests, 19 of them runtime-bound probes. `availability.live`
  means a statically verified binding. The Voting App adapter binds these 19 at
  runtime, so the catalogue keeps `live: false` and `live_binding: null`.
  Add a probe or hypothesis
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

## OpenCode and MCP

OpenCode V2 reads `AGENTS.md`, `opencode.json` and `CLAUDE.md`. Check the live
server state with `opencode mcp list`. Use `/mcps` to inspect or reconnect a
server. A project server overrides a global server with the same name.

Connected servers:

- `context7` (global) — library and framework documentation. Use it before
  writing code that calls a library API.
- `docker` — lab container state, logs and inspect output.
- `postgres` — SQL reads against the demo lab database. The server does not
  enforce read-only, so do not write.
- `fs` — workspace files.
- `git` and `github` — repository history and pull requests.

Conditional server:

- `redis` — connects to `127.0.0.1:6379`. It works only while the twin lab
  runs. The demo lab publishes a random host port, so the Redis MCP cannot see
  it.

The `netdata` and `energy` MCP entries are removed because their npm packages
do not exist. Read Netdata through its HTTP API at `127.0.0.1:19999` and the
twin collectors. Read energy through `backend/twin/energy_client.py` and
`backend/energy/meter.py`.

MCP tools use Code Mode. Find them with `search()` and call them through
`tools.<server>.<tool>`. The project's `backend/tools/` layer is read-only.
MCP servers can expose write actions, so follow the safety rules: do not use
them to start, stop or inject faults. Faults go through `backend/twin/injector`.

## Data and safety

- Never commit `lab/voting-app-manifest.json`, anything under
  `experiments/data/`, `experiments/runs/`, `experiments/ground_truth/` or
  `experiments/aggregates/`, or the generated artifact
  `backend/diagnosis/generated/probabilities.calibrated.json`. Ground truth
  stays out of git; only `.env.example` is committed.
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
`pytest.ini` selects `tests/` and `backend/twin/tests/` and adds the root to
the Python import path. `requirements.txt` includes the twin's `jsonschema`,
`psutil` and `pyJoules`; CI (`.github/workflows/twin-tests.yml`) runs the same
checks.

```sh
pytest
python3 -m pytest
python3 scripts/validate_catalogues.py
rg -n "(docker|voting_app|lab\.)" backend/core/
git diff --check
```

Both pytest invocations must collect the same suite and pass. The prototype
suite includes 1,017 tests (including the twin). The Core search must return zero matches
(`rg` exit status 1). Catalogue validation and the whitespace check must pass.
When generating a model, validate it with
`python3 scripts/validate_catalogues.py --probabilities PATH`.
