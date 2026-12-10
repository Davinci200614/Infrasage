# Project review: generality and capabilities

Review date: 2026-12-10, on `feat/adaptive-hardening` (updated after the second application, console v2, watchdog follow-up and agent-check campaign; 988 tests).
It answers two questions: how much of InfraSage is tied to the Voting App, and how
capable each part is today.

## Summary

The diagnosis engine is general. The tools, agent and console now take every
application name from one adapter descriptor (`lab/voting_app_descriptor.py`), so the
Voting App knowledge sits in the descriptor, the probes, the catalogue and the twin.

Roughly half of the code would work for any application; the rest is the Voting App
adapter, probes, catalogue and twin. As a research prototype for this one application
the project rates about 8.5/10; as a general tool, about 4.5/10, until a second
application proves it.

## How the branch evolved (2026-12-09 to 2026-12-10)

`feat/adaptive-hardening` turned the read-only chatbot into the bounded adaptive loop
the specification asks for: investigate, critique, refine or broaden, re-investigate,
validate in the twin, with no remediation of the real lab.

| Step | What changed | Evidence |
| --- | --- | --- |
| Safety | Injector refuses every project but the twin lab and `infrasage-sbx-*`; one live action at a time | unit tests |
| Critique | `assess_investigation`: margin, contradictions, unused separating probes, rule-based action | unit tests; live rounds record it |
| Resume | `open_world_prior` makes resumed rounds equal to one run; chains carry consumed probes across every round | property and chain tests (the chain test fails without the fix) |
| Generality | One adapter descriptor for every application name in tools, agent and console | guard test, made-up second app |
| Twin in the loop | Opt-in `validate_in_twin`, sandbox-only, through a process boundary | live: `redis_process_stopped` confirmed in 55.6 s |
| HEALTHY check | HEALTHY is accepted only after every unused refuting probe ran (`run_all_included`) | live: frozen worker now ABSTAIN `other_unknown` 1.0 instead of HEALTHY |
| Agent wrap-up | The tool-less last call is told to answer; 14 tool steps | live: a frozen-worker reply went from one planning line to a full answer |
| Evaluation | `score_held_out.py`, two 6-run sandbox campaigns, replay fixtures from measured runs | 941 tests |
| Second application | docker/awesome-compose `nginx-flask-mysql`, vendored unmodified; 9 probes, 5 faults, own catalogue, unchanged Core | live: 4/5 faults diagnosed on the first round; the frozen db caught by the agent check (0.998) |
| Console v2 | Split into files; command palette, settings (answer length, accent, text size, steps, send key), chat search/pin/rename/export, Incidents tab | browser test in headless Firefox |
| Agent check in campaigns | `--agent-check` scores the engine verdict and the post-check verdict side by side | 6-run campaign |
| Transparency | Every step has a label, a summary from the tool's own data, its layer and duration; fixed reply format; console verdict card from `rounds`, live trace, toolkit panel, Markdown report | live: a healthy check in 38 s, reply in the format, trace streamed |

### Measured, live

| Run | Before this work | Now |
| --- | --- | --- |
| Redis stopped, agent + twin | not possible | DIAGNOSED 0.9623, accept, sandbox `confirmed` |
| Frozen worker, agent | HEALTHY 0.815 (wrong) | HEALTHY 0.815 → refine 12 probes → ABSTAIN `other_unknown` 1.0 → broaden |
| Wrong endpoint (latent), agent | HEALTHY 0.815 (wrong) | refine 12 probes, `worker_redis_endpoint` = incorrect, still HEALTHY 0.9891 (wrong) |
| Healthy lab, agent path | HEALTHY 0.815 after 7 probes | HEALTHY 0.995 after 19 probes (20.3 s more), accept |
| Sandbox campaign, engine only (seeds 301 and 303) | — | 4/5 and 3/5 faults correct; the frozen worker and wrong endpoint are HEALTHY in both, because the campaign runs the engine without the agent's check |

### Measured, 2026-12-10 (second round)

| Run | Engine | After the agent's HEALTHY check |
| --- | --- | --- |
| flask-mysql db stopped | db_service_stopped 0.911 | (not HEALTHY, no check) |
| flask-mysql backend stopped | backend_service_stopped 0.806 | (no check) |
| flask-mysql proxy stopped | proxy_service_stopped 0.822 | (no check) |
| flask-mysql backend detached from backnet | backend_db_network_failure 0.853 | (no check) |
| flask-mysql db frozen (SIGSTOP) | HEALTHY, no_fault 0.858 | db_process_frozen 0.998 (5 refuting probes) |
| flask-mysql healthy | HEALTHY 0.858 | HEALTHY 0.999 |
| Sandbox: latent wrong endpoint ×3 | no_fault | no_fault (probe runs and reads incorrect; the rows do not move) |
| Sandbox: redis stopped ×3 | 2 correct, 1 abstain | unchanged (no HEALTHY first round) |

Calibration-campaign runs for the latent endpoint: 6 calibration and 4 held-out sandbox
runs, all valid. Exporting and fitting them was not done in this session (the export writes
under `experiments/data/`, outside the agent's permitted scope); the commands are in
STATUS.

### What the runs exposed

1. **The latent wrong endpoint is a model gap, not an agent gap.** The probe sees it,
   but the catalogue row for `worker_redis_endpoint_wrong` expects connection errors,
   and the `no_fault` row allows a 6% false `incorrect`. The fix is calibration on
   the twin's `connectivity_or_endpoint` calibration-split runs, not a threshold.
2. **Timing makes single runs noisy.** Redis stopped reached 0.962 in one campaign
   and 0.445 (ABSTAIN, correct leader) in the next, because the worker had not crashed
   yet when probed. Six runs per campaign are too few to rate accuracy to one decimal.
3. **The agent explains beyond its evidence.** In the frozen-worker run it tied the
   freeze to a kill loop; those events came from the previous run's restore.
4. **Validation competes with the step budget.** In both silent-fault runs the agent
   spent its steps on evidence tools and never called `validate_in_twin`.
5. **The engine-only campaign does not measure the agent path.** The HEALTHY check
   lives in the tool layer; the twin runner calls `investigate()` directly.

## How hardcoded each layer is

The count is the number of references to the Voting App's service names (`vote`,
`result`, `worker`, `redis`, `db`, `postgres`, `voting`) in each layer's Python and
HTML files.

| Layer | Matches | Status |
|---|---|---|
| Core (`backend/core/`), `bayesian.py`, planner | 0 real (the hits are the word "result") | **General.** No knowledge of Docker or of any application. The Core purity check enforces this. |
| `probability_estimator.py`, `catalogue_loader.py` | 0 real | **General.** They work on any catalogue and any labelled traces. |
| Watchdog (`backend/daemon/`) | 2 | **Mostly general**, but it only watches the lab recorded in the manifest. |
| Catalogues (`knowledge.yaml`, `tests.yaml`, `probabilities.json`; 4,449 lines) | all of it | **Specific to this application, but stored as data.** 16 hypotheses and 23 tests that can be swapped for another set. |
| Collectors (`backend/collectors/`) | 75 | **Half general.** The Docker, TCP and Netdata mechanics can be reused; the Redis and Postgres details are built in. |
| Lab adapter and 19 probes (`lab/`) | 272 | **Hardcoded.** Every probe knows a specific service, port or log pattern. |
| LLM tools (`backend/tools/`) | 0 name literals | **Descriptor-driven.** Schemas, descriptions and defaults read `lab/voting_app_descriptor.py`; counts come from the catalogue. A guard test fails on new literals. |
| Agent prompt and router (`backend/agent/`) | 0 name literals | **Descriptor-driven.** The prompt's pipeline and counts and the offline router's names and defaults come from the descriptor; a made-up second application routes in the tests. |
| Web console (`backend/api/static/index.html`) | 0 name literals | **Descriptor-driven.** Services come from `/api/status`, the probe button from `/api/adapter`. |
| Adapter descriptor (`lab/voting_app_descriptor.py`) | by design | **The one place** for application names: services and UI services from `compose.yaml`, aliases, pipeline, probes and defaults. |
| Digital twin (`backend/twin/`) | 158 | **Hardcoded.** Its faults and Compose files are for the Voting App. |

## What it would take to diagnose another application

1. **Write a new catalogue** with hypotheses, tests and starting probabilities. The
   engine and `scripts/validate_catalogues.py` already accept an alternate model.
2. **Write a new adapter and probes** in the style of `lab/`. This is the largest
   piece of work.
3. **Calibrate the probabilities** with fault-injection runs on that application.
   Without this, the model only has engineering estimates.
4. **Generate names from the catalogue.** Take the service and probe names out of the
   tool schemas, the agent prompt and the console, and derive them from the catalogue
   and the adapter. This is a small refactor and the clearest next step towards
   general use.

## What is finished and what is not

### Finished, for this lab

- The Bayesian diagnosis engine, the planner, and abstention when evidence is weak.
- The 19 runtime-bound probes, with failed acquisitions kept out of the likelihood updates.
- The calibrated `HEALTHY` verdict.
- The calibrated model: 90/90 on held-out runs and 18/18 live.
- 15 read-only LLM tools, the opt-in sandbox tool, and the adaptive chat agent
  (assess, refine, broaden, validate), with an offline fallback.
- The web console: chat history, diagnosis panel, account area, light and dark theme.
- The read-only watchdog.

### Not finished

- **Support for other applications.** Service and probe lists are hardcoded, as above.
- **Calibration gaps.** The host-pressure, wrong-endpoint and Postgres-saturation rows
  are still engineering estimates.
- **Silent faults.** The agent path now catches a frozen worker. The latent wrong
  endpoint is still called `HEALTHY` (model gap above), and the engine-only path
  still stops at `HEALTHY` 0.815 before either probe.
- **Twin calibration runs and self-healing.** Planned in `docs/TWIN_ROADMAP.md`, not built.
- **Not started:** the topology graph, the React UI, and energy measurement (V3, left
  for later on purpose).

## Ratings

| Capability | Score | Why |
|---|---|---|
| Diagnosis engine (Core, planner) | 9/10 | Pure and tested. Open-world abstention, and resumed rounds give the same posterior as one run (tested, closed and open world). |
| Probes on this lab | 8.5/10 | 19 probes; frozen worker and wrong endpoint visible. No signal for a stalled (running, not consuming) worker. |
| Calibration | 6.5/10 | 90 demo-lab runs plus a 30-run sandbox fit (not promoted). A measured gap: the latent wrong endpoint stays HEALTHY even when its probe reads `incorrect`. Host-pressure and Postgres-saturation rows are estimates. |
| LLM toolkit and agent | 9/10 | Deterministic critique, HEALTHY check, twin validation in the loop, wrap-up on budget, every round traced. Live: frozen worker caught, Redis stopped confirmed in a sandbox. Weak spots: explanations beyond the evidence, validation skipped when steps run short. |
| Adaptive-loop specification | 8.5/10 | Investigate → critique → refine/broaden → re-investigate → validate → re-examine, all bounded (3 rounds, 24 probes, 1 validation, 14 steps, 900 s), LLM never computes a probability, no remediation, full trace. Missing: re-examination after a refuted validation has not been seen live. |
| Evaluation | 8/10 | 988 tests, an agent-check campaign mode, a second application measured live, replay fixtures from measured runs (a measured miss is marked, not hidden), held-out scorer. Live samples are small: one run per scenario, two 6-run campaigns. |
| Web console | 9/10 | Everything before, plus a command palette, a settings sheet (answer length reaches the agent), chat search/pin/rename/export, an Incidents tab that opens the watchdog's agent answer, skeleton loading; split into CSS and JS files with a headless browser test. Weak spots: no login, chats live in one browser, the browser test is opt-in. |
| Transparency of the agent | 8.5/10 | What it did, with which tool, how long, and what the engine concluded are all on screen, built from tool data rather than model text. The model's notes are shown as its own words and are not checked. |
| Safety guardrails | 8.5/10 | Injector limited to the twin lab and sandboxes; one live action at a time across all entry points. |
| Watchdog | 7/10 | Can now ask the agent about each incident and store its answer (mocked tests; not yet fired live with an LLM). Still demo-lab only. |
| Digital twin | 8/10 | T1 matched sandbox with 19/19 healthy parity, T2 confirmation, sandbox calibration. Twin model not promoted. |
| **Current stage, this application** | **8.5/10** | A working, bounded, traceable adaptive diagnosis loop with sandbox validation and a console that shows its work. Not production: no auth, one lab, small live samples, one known model gap. |
| **Demo and thesis readiness** | **9/10** | The loop, the critique, the sandbox check and the trace can be shown live and read by someone new. |
| **Production readiness** | **5.5/10** | Needs auth, persistence and larger live samples; the second application is engine-level only. |
| **Ready for other applications** | **6.5/10** | A second, unmodified third-party app runs on the unchanged Core with its own adapter, probes, catalogue and faults, and the agent's HEALTHY rule transfers to it. Not yet: the agent tools, chat and console serve only the Voting App, and the new catalogue is uncalibrated. |

## Recommended next steps

1. **Fit the latent wrong endpoint** from the 6 calibration runs collected today (commands
   in STATUS), score it on the held-out runs, then decide promotion.
2. **Wire the second application into the agent**: an app registry (`INFRASAGE_APP`) so the
   tools, chat and console serve either lab.
3. **Calibrate flask-mysql** with repeated fault runs (its rows are engineering estimates).
4. **Ground the explanation**: flag events older than the current fault window.
5. Fire one live watchdog incident with `--agent` and an LLM configured.
