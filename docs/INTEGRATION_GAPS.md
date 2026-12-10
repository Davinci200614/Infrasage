# Integration gaps — 2026-12-09

This file lists what still separates the twin, the model, the chatbot and the
watchdog from one integrated product. Nothing here blocks the current
prototype. The order is by value for the next step.

## 0. HEALTHY is declared before the silent-failure probes run (fixed 2026-12-09)

**Fix.** `assess_investigation` lists `healthy_unchecked_probes` and recommends a
refine with `run_all_included` until none remain. Live on the healthy demo lab: round
1 HEALTHY 0.815 after 7 probes (1.7 s); the refine ran the other 12, including
`worker_process_state` and `worker_redis_endpoint`, in 20.3 s with no failure, and
reached HEALTHY 0.995, then accept. On an injected frozen worker (2026-12-10) the
agent reached ABSTAIN `other_unknown` 1.0 instead of HEALTHY.

## 0b. The latent wrong endpoint stays HEALTHY (new, model gap)

`worker_redis_endpoint` reads `incorrect`, but `no_fault` stays at 0.9891: the
`worker_redis_endpoint_wrong` rows expect connection errors that a cached connection
does not produce yet. Fit from the twin's `connectivity_or_endpoint` calibration-split
runs to a separate model and validate before any promotion.

**What.** In launcher mode the planner reaches `no_fault` 0.815 after 7 probes and
stops, without selecting `worker_process_state` or `worker_redis_endpoint`. A frozen
worker and a wrong endpoint are then reported HEALTHY (evaluation runs, seed 301).

**Options.** Have `assess_investigation` recommend a refine before accepting HEALTHY
while an unused live probe could refute `no_fault`; or raise the HEALTHY threshold;
or give those probes a planner bonus. The first keeps the engine unchanged and fits
the agent loop.

**Blocks shipping.** No, but it is the largest remaining accuracy gap.

## 1. One campaign of 6 runs closes three gaps (done 2026-12-09, see STATUS.md)

**What.** Run 6 faults on the matched sandbox with odd seeds, one fresh sandbox
per run. The evaluation split stops like the launcher and stores a verdict.

**Why it matters.** Three gaps stay open until this campaign runs:

- no transfer number on runs the model has not seen,
- no decision on the twin-fitted model,
- no current test cases for the chatbot.

**Done when** 6 runs are valid, the traces are exported, the estimator prints a
holdout report, and the fixtures are regenerated.

**Cost.** About 15 minutes. Needs `--allow-fault-injection`.

**Blocks shipping.** No.

## 2. The twin-fitted model is not promoted

**What.** The model sits at
`experiments/data/twin_model/probabilities.twin.json`. It is fitted from 25
matched-sandbox traces with `alpha=0.1` and prior strength 5.

| Check | Provisional | Twin-calibrated |
| --- | ---: | ---: |
| Held-out top-1 | 0.80 | 0.80 |
| Correct on fault runs | 0.75 | 1.00 |
| False positive on `other_unknown` | 1.00 | 0.00 |
| Log-loss | 1.35 | 1.58 |

**Why it matters.** Calibration work improves nothing in the product until a
decision exists.

**Constraint.** The twin lab has one `back-tier` network. The demo lab has
`redis-tier`, `db-tier` and `ui-tier`. The twin model can transfer badly.

**Done when** the evaluation split confirms the result and the model is either
promoted to a separate path or retired with a note.

**Blocks shipping.** No.

## 3. The chatbot test cases are stale

**What.** The 15 fixtures in `experiments/data/agent/scenarios/` come from the
old lab copy and the old 18-probe set. The score is 11/15.

**Why it matters.** The score is a rough signal, not a measurement.

**Trap.** Calibration runs cannot supply fixtures. They never give a verdict,
so every expectation becomes "abstain". An export of the 25 new calibration
runs produced 47 fixtures that all expected "abstain", and all were discarded.

**Done when** fixtures come from the evaluation split.

**Blocks shipping.** No.

## 4. A stalled worker has no signal

**What.** A worker that runs but does not consume votes.

**Why it matters.** No read-only probe can see it. The queue only grows when
somebody sends votes, and the probe set never changes lab state.

**Decision needed.** Either a workload-driven check that changes lab state, or
no probe at all.

**Current behaviour.** The engine reports `other_unknown` and abstains. That is
safe and honest, but it names no cause.

**Blocks shipping.** No.

## 5. Calibration gaps

These rows are engineering estimates, not measurements:

| Row | Why it stays an estimate |
| --- | --- |
| `host_cpu_pressure`, `host_memory_pressure`, `host_disk_pressure` | No scenario. Load on the host affects the whole machine. |
| `postgres_connection_saturation` | No scenario. |
| `worker_redis_endpoint_wrong` | The fault is latent. See section 6. |
| `worker_postgres_endpoint_wrong` | No live probe and no scenario. |
| `worker_process_state` on `frozen` | Open-world controls are scored, never fitted. `frozen` stays at 0.8. |

**Why it matters.** These rows are the weakest claims in the model.

**Done when** each row has a scenario, or an explicit uncalibrated marking in
`probabilities.json`.

**Blocks shipping.** No. The assumptions table already states the coverage.

## 6. The DNS fault is latent

**What.** The `/etc/hosts` override points `redis` at `10.255.255.1`, but the
worker keeps the connection it opened at startup.

**Evidence.** The new `worker_redis_endpoint` probe reads `incorrect`. Every
runtime probe stays healthy. The verdict stays `no_fault` at 0.989.

**Why it matters.** The scenario name promises a symptom that does not occur.
Five runs sit in `experiments/runs/quarantine/` and stay out of the fit.

**Done when** either a scenario forces a reconnect, or the scenario is renamed
to say the fault is latent.

**Blocks shipping.** No.

## 7. The watchdog has no live incident

**What.** `backend/daemon/` runs against the demo lab in tests only.

**Why it matters.** An incident path that never fired is a claim, not a fact.

**Done when** one live incident lands in
`experiments/data/daemon/incidents.jsonl`.

**Cost.** Needs one short stop of a demo container.

**Blocks shipping.** No.

## 8. Generalization beyond the Voting App

**What.** `backend/core/` and the planner are domain-agnostic. The adapter,
the probes, the catalogue and the console are Voting App specific.

**Why it matters.** A second application is the only proof of the claim.

**Done when** a second adapter binds a different topology with no change in
`backend/core/`.

**Blocks shipping.** No. This is V2 scope.

## 9. The repair module is unused

**What.** `backend/twin/repair/` validates repair recipes. No flow calls it.

**Why it matters.** Unused code ages and misleads readers.

**Done when** V3 scopes it, or somebody removes it.

**Blocks shipping.** No.

## 10. Data and artifact hygiene

- Local artifacts stay out of git: run records, traces, the twin model, the
  chatbot fixtures and the lab manifest.
- A fresh clone cannot rebuild the twin model without the 30 sandbox runs.
- 84 run records and 26 engine payloads sit in `experiments/runs/`.
- 9 records sit in `experiments/runs/quarantine/`.
- Six run ids were renumbered to keep the four-digit contract.

**Done when** somebody decides whether the twin model and a trace manifest
belong in a release artifact.

**Blocks shipping.** No.

## Recommended order

1. Run the campaign in section 1. It closes sections 2 and 3 as well.
2. Decide the stalled worker in section 4. Keep it out of scope unless a
   workload exists.
3. Fire one watchdog incident.
4. Leave the calibration gaps for a later model release.

## Already done

| Item | State |
| --- | --- |
| Evaluation campaign (gap 1) | 6/6 valid; bundled model 4/5 faults correct; agent 5/6 on fresh scenarios |
| Twin validation in the agent loop | `validate_in_twin`, opt-in; live smoke confirmed `redis_process_stopped` in 55.6 s |
| Agent critique | `assess_investigation`: deterministic margin, contradictions, next probes and action |
| Resume equivalence | Same posterior in one run or across rounds, open world included |
| Injector scope | Only `infrasage-lab` and `infrasage-sbx-<id>` |
| Live-action lock | One investigation or probe at a time, every entry point |
| Application names | One adapter descriptor; guard test against literals |
| Bound probes | 19, `worker_redis_endpoint` added this session |
| Tests | 1,017 collected (1 browser test skipped without Selenium; CI runs it) |
| Catalogue validation | passes |
| Sandbox calibration | 30 valid runs, 25 traces |
| T1 healthy parity | 19/19 |
| T1 fault parity | 18/18, from before the endpoint probe |
| Run-record schema | accepts both environments and all 34 outcomes |
| Open-world rule | re-opens `other_unknown` below the 0.01 marginal |
| Endpoint probe | `correct` on the healthy demo lab, `incorrect` under the fault |
| Chatbot grounding | quotes tool digits, states uncertainty on abstain |
