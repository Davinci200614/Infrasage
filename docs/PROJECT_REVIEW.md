# Project review: generality and capabilities

Review date: 2026-12-09, on `feat/clean-baseline` after the console redesign.
It answers two questions: how much of InfraSage is tied to the Voting App, and how
capable each part is today.

## Summary

The diagnosis engine is general. Everything around it is built for one application,
the Docker Voting App. The Voting App knowledge sits in a few clear places, but some
of them are hardcoded in Python and HTML instead of being generated from the
catalogue.

Roughly 30–40% of the code would work for any application; the rest is a Voting App
adapter. As a research prototype for this one application the project rates about
7/10; as a general tool, about 3/10.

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
| Lab adapter and 18 probes (`lab/`) | 272 | **Hardcoded.** Every probe knows a specific service, port or log pattern. |
| LLM tools (`backend/tools/`) | 41 | **Hardcoded.** `schemas.py` fixes the service names to `db, redis, result, vote, worker` and fixes the probe names. |
| Agent prompt (`backend/agent/`) | 36 | **Hardcoded.** The system prompt describes the Voting App. |
| Web console (`backend/api/static/index.html`) | fixed list | **Hardcoded.** The page has its own list of the five service names. |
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
- The 18 runtime-bound probes, with failed acquisitions kept out of the likelihood updates.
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
| Diagnosis engine (Core, planner) | 8.5/10 | Clean, pure and tested. It abstains instead of guessing when evidence is not enough. |
| Probes on this lab | 8/10 | Wide coverage, and failed checks never count as evidence. Missing frozen-process and round-trip checks. |
| Calibration | 6/10 | Real, with strong results, but small (90 runs), limited to this lab, and three rows are still estimates. |
| LLM toolkit and agent | 7.5/10 | Read-only, validated tools and a grounding check in the evaluation (9/9 passed). Hardcoded to this application, and the agent calls many tools. |
| Web console | 7.5/10 | Professional and safe rendering of model output. No login, and the service list is fixed. |
| Watchdog | 6.5/10 | Works, but has only been tested against the demo lab. |
| Digital twin | 5.5/10 | Sound design (ground truth kept separate, write-once records), but its runs exposed accuracy gaps and the calibration loop is not built. |
| **Ready for other applications** | **3/10** | The design separates the general engine correctly, but only the Core is actually independent of the application. |

## Recommended next steps

1. Generate the service and probe names from the catalogue instead of hardcoding
   them in the tools, the agent prompt and the console.
2. Add a vote round-trip probe so a frozen worker is detected.
3. Run the twin calibration campaign (needs an explicit request for fault injection)
   and evaluate the twin data separately before any merge into the bundled model.
