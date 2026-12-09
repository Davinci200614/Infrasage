# Digital twin roadmap

Status: plan only. Nothing below T0 is implemented. Dated 2026-12-08.

The current twin (`backend/twin/`) is already a sandbox, but a narrow one. It
is a fixed copy of the Voting App, run offline to produce labelled calibration
data. In a diagnosis tool, a twin's real value is to be a **safe place to try
what cannot be tried on the real system**: confirm a suspected cause, test a
repair, or rehearse a change before it reaches production. This document
plans how to grow the twin into that and what each step adds to InfraSage.

## What twins are for in a diagnosis tool

| Use | Question it answers | Why the real system cannot answer it |
|---|---|---|
| Calibration | How often does probe X show outcome Y under fault Z? | Production cannot be broken on purpose hundreds of times. |
| Hypothesis confirmation | If the cause really were Redis, would the symptoms look exactly like this? | Reproducing a suspected fault in production deepens the outage. |
| Repair validation | Will restarting the worker fix it, and how long will it take? | A wrong repair in production costs downtime. |
| Change rehearsal | Will this configuration or version change break the pipeline? | In production, a breaking change is found too late. |
| Agent training and evaluation | Does the LLM explain real incidents correctly? | Real incidents are rare and unlabelled. |

InfraSage uses only the first row today.

## Versions at a glance

| Version | Name | What it is | Status |
|---|---|---|---|
| **T0** | Offline fault lab | A fixed Voting App copy with scripted faults, write-once labels and calibration/evaluation splits | Done |
| **T1** | Matched sandbox | A disposable copy generated from the real target's topology, not hand-written | Done: 19/19 healthy and 18/18 fault parity |
| **T2** | Confirmation sandbox | When the engine is unsure, reproduce each suspect in the sandbox and compare symptoms | Done: code, tests and live smoke |
| **T3** | Repair sandbox | Test a proposed repair on the reproduced fault and prove recovery before a human applies it | V3 |
| **T4** | Drift-aware twin | Kept in step with the real system's configuration; differences become evidence | Later |
| **T5** | General twin | Generated from any Compose application, with an automatic fault catalogue | Research |

## T0: offline fault lab (current)

A run resets a clean `infrasage-lab` stack, checks a baseline vote, applies a
warm-up workload and injects one verified fault. It then writes the label to a
write-once store, diagnoses through `backend/api/investigate.py`, scores the
result, reverts the fault and tears the stack down. Diagnostic code cannot
import the twin (`backend/twin/tests/test_isolation.py`). Calibration runs
(even seeds) execute every probe; evaluation runs (odd seeds) stop like the
launcher. `backend.twin.scoring.export_traces` feeds verified runs to the
single estimator.

**What it adds:**
- labelled data;
- held-out evaluation;
- a transfer test of the calibrated model;
- a way to find weak probes. The HTTP reset fix (see `docs/STATUS.md`) came from it.

**Limits:**
- The hand-written topology differs from the demo lab: one `back-tier` network,
  and a self-restarting worker.
- One evaluation run per fault so far.

**Agent evaluation.** `scenario_from_run` and
`scripts/export_agent_scenarios.py` turn valid runs into replay scenarios
without the label. The stored evaluation runs are abstentions from the old
three-probe model; calibration-split runs will give richer patterns.

Transfer test after the HTTP fix: 3 correct, 1 abstention (`redis_process_stopped`),
and 2 HEALTHY verdicts on faulted labs. One of those is a frozen worker; the
other is a wrong endpoint with no runtime symptom. No wrong fault was named.

## T1: matched sandbox

**Idea.** Read the real target's structure from Docker metadata and the lab
manifest: services, image digests, networks, restart policies and health
checks. Start an isolated copy under a temporary project name, for example
`infrasage-sbx-<id>`.

**Isolation rules:**
- loopback-only ports, only where the real target publishes one, with a random
  host port;
- each network keeps the real `internal` flag;
- CPU and memory caps;
- synthetic data only, never production volumes or credentials;
- teardown on completion or timeout;
- one sandbox at a time.

**What it adds:**
- It removes the topology mismatch by construction, so twin results compare
  directly with the real system.
- Calibration reflects the actual deployment rather than a generic copy.

**Success measure.** A healthy sandbox gives the same probe outcomes as the
healthy real system, and a fault gives the same pattern in both.

**Prerequisites.** A topology reader (the reserved topology graph in
`backend/twin/`) and an injector that targets a generated project name.

**Built.** `backend/twin/topology.py` reads the real topology.
`backend/twin/sandbox.py` builds and runs `infrasage-sbx-<id>`.
`backend/twin/parity.py` compares probe outcomes. Healthy parity is 19/19.
Fault parity is 18/18 for `redis_process_stopped`, with a warm-up vote before
injection in both labs.

## T2: confirmation sandbox

**Idea.** When the engine abstains between suspects, for example
`redis_process_stopped` at 0.445 against `redis_service_degraded`:

1. Start a T1 sandbox.
2. Inject each candidate fault in turn.
3. Run the same probes against each one.
4. Compare each candidate's symptom pattern with what the real system showed.

The result is a statement such as "only `redis_process_stopped` reproduces the
observed pattern." That is new evidence, gathered without touching production.

**What it adds:**
- It turns abstentions into diagnoses.
- It directly addresses the stopped-Redis abstention from the transfer test.

**Constraints:**
- It takes minutes, not seconds, so trigger it only on abstention.
- Keep it a separate, clearly labelled evidence source. Do not fold it into the
  likelihood update as if it were an independent probe.
- The engine must still abstain when no candidate matches.

**On agent request (2026-12-09).** The agent's opt-in `validate_in_twin` tool runs
`backend.twin.agent_validation` in a separate process to validate one or two named
causes, including a confident diagnosis, not only an abstention. Live smoke:
`redis_process_stopped` diagnosed at 0.9623 on the demo lab was reproduced in a
sandbox in 55.6 s (`confirmed`, no differing probes).

**Built.** `backend/twin/confirmation.py` runs one fresh sandbox per suspect,
with a warm-up vote, and compares the probe pattern.
`scripts/confirm_sandbox.py` requires `--allow-fault-injection`.
Live smoke: a controlled abstention reproduced `redis_process_stopped` on 17 of
17 probes and reported `redis_service_degraded` as `no_fault`. A genuine
abstention from the demo lab is still rare.

## T3: repair sandbox (V3 self-healing)

**Idea.**
1. Take the diagnosis and look up the proposed repair in
   `backend/twin/catalogues/repairs.yaml`.
2. Reproduce the fault in a sandbox and apply the repair there.
3. Verify recovery end to end, with a vote reaching the result page.
4. Report the outcome, for example "Repair verified in sandbox: restarting
   the worker recovered the pipeline in 6 s."

The existing repair validator (`backend/twin/repair/validator.py`) is the
starting point.

**What it adds:**
- The chat can state that a fix works, with evidence, and a human approves
  before anything changes on the real system.
- Time and energy measured per repair feed the V3 energy-aware planner.

**Rule.** The sandbox never acts on the real system. Real repairs remain a
separate, explicitly approved action.

## T4: drift-aware twin

**Idea.** Keep the twin's declared configuration in step with the real
system: image digests, endpoints, environment *hashes* (never values) and
network membership. The watchdog compares them continuously.

**What it adds:**
- It catches faults that no runtime probe can see. The wrong-endpoint fault
  showed no symptom in the transfer test; a configuration difference would
  flag it directly.
- It detects unplanned changes, such as a replaced worker image.

**Constraint.** Read only hashes and metadata. The tools' credential rules stay
in force.

## T5: general twin

**Idea.**
1. Take any Compose file.
2. Classify each service: database, cache, queue, web or worker.
3. Generate standard faults per class: stop, partition, latency and resource
   pressure.
4. Calibrate automatically.

**What it adds.** It moves InfraSage from a Voting App prototype toward a
general Docker diagnosis tool.

**Constraint.** Large effort. Each new application still needs a reviewed
catalogue: hypotheses, likelihood rows and evidence groups.

## How each version addresses current weaknesses

| Weakness (from the transfer test and review) | Addressed by |
|---|---|
| Twin topology differs from the real lab | T1 |
| Stopped Redis ends in abstention | T2, with T1 for parity |
| Frozen worker reported HEALTHY | A vote round-trip probe; T2 can confirm it |
| Wrong endpoint shows no symptom | T4 |
| No measured data for `worker_redis_endpoint_wrong` and `other_unknown` | T0 calibration runs now; T1 makes them representative |
| Agent evaluation uses synthetic fixtures | T0/T1 runs recorded as replay scenarios |
| Self-healing exists only on paper | T3 |
| Voting App only | T5 |

## Suggested order

1. **Now (V2):**
   - run T0 calibration-split runs;
   - add the vote round-trip probe.
2. **Next:** T2. It is the clearest accuracy gain to demonstrate.
4. **V3:** T3, together with measured energy.
5. **Later:** T4, then T5.

## Rules for every version

- One fault at a time, and only inside a twin or sandbox.
- Labels are never visible to diagnosis until the result is frozen.
- No access to production data, volumes or secrets.
- Changes to the real system only with explicit human approval.
- Every energy value carries `energy_method`: `measured`, `estimated` or `not_measured`.
- Twin data is evaluated on its own before any decision to merge it into the
  bundled model.
