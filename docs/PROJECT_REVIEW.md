# Project review: generality and capabilities

Review date: 2026-12-09, on `feat/adaptive-hardening` (updated after the descriptor and assessment work).
It answers two questions: how much of InfraSage is tied to the Voting App, and how
capable each part is today.

## Summary

The diagnosis engine is general. The tools, agent and console now take every
application name from one adapter descriptor (`lab/voting_app_descriptor.py`), so the
Voting App knowledge sits in the descriptor, the probes, the catalogue and the twin.

Roughly half of the code would work for any application; the rest is the Voting App
adapter, probes, catalogue and twin. As a research prototype for this one application
the project rates about 8/10; as a general tool, about 4.5/10, until a second
application proves it.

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
- The 14 read-only LLM tools and the chat agent, with an offline fallback.
- The web console: chat history, diagnosis panel, account area, light and dark theme.
- The read-only watchdog.

### Not finished

- **Support for other applications.** Service and probe lists are hardcoded, as above.
- **Calibration gaps.** The host-pressure, wrong-endpoint and Postgres-saturation rows
  are still engineering estimates.
- **Transfer to a different setup.** On the twin lab, 3 of 6 faults were diagnosed
  correctly, 1 got an abstention, and 2 were wrongly called `HEALTHY`:
  - a frozen worker (SIGSTOP) is missed, which needs a vote round-trip probe;
  - a DNS override with no visible symptom is missed.
- **Twin calibration runs and self-healing.** Planned in `docs/TWIN_ROADMAP.md`, not built.
- **Not started:** the topology graph, the React UI, and energy measurement (V3, left
  for later on purpose).

## Ratings

| Capability | Score | Why |
|---|---|---|
| Diagnosis engine (Core, planner) | 9/10 | Pure and tested. Open-world abstention, and resumed rounds give the same posterior as one run (tested, closed and open world). |
| Probes on this lab | 8.5/10 | 19 probes; frozen worker and wrong endpoint visible. No signal for a stalled (running, not consuming) worker. |
| Calibration | 7/10 | 90 demo-lab runs plus a 30-run sandbox fit (not promoted). Host-pressure, Postgres-saturation, endpoint and `frozen` rows are estimates. |
| LLM toolkit and agent | 9/10 | 15 read-only tools plus the opt-in sandbox tool `validate_in_twin`. Deterministic critique, twin validation in the loop (live: confirmed in 55.6 s), every round and chat traced. 5/6 on fresh twin scenarios. |
| Web console | 8/10 | Live timelines, names from the API. No login. |
| Safety guardrails | 8.5/10 | Injector limited to the twin lab and sandboxes; one live action at a time across all entry points. |
| Watchdog | 6.5/10 | Works, but has only been tested against the demo lab. |
| Digital twin | 8/10 | T1 matched sandbox with 19/19 healthy parity, T2 confirmation, sandbox calibration. Twin model not promoted. |
| **Ready for other applications** | **4.5/10** | Core, estimator, tools, agent and console are application-independent behind one descriptor. Probes, catalogue and twin remain Voting App code, and no second application exists yet. |

## Recommended next steps

1. **HEALTHY before the silent-failure probes.** The evaluation campaign missed a
   frozen worker and a wrong endpoint because the planner stops at HEALTHY 0.815
   before selecting `worker_process_state` and `worker_redis_endpoint`.
2. **Decide the twin-fitted model** with the new evaluation runs.
3. **A second application** behind its own descriptor and adapter, to prove the
   generality claim.
4. Fire one live watchdog incident.

Done since the first review: names from one adapter descriptor, frozen-worker
detection, the sandbox calibration campaign, `assess_investigation`, resume
equivalence, the injector allowlist, the shared live-action lock, twin validation in
the agent loop (opt-in, sandbox-only) and the evaluation campaign.
