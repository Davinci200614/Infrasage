# InfraSage Plan — remaining work

Branch: `integration/consolidated`. Keep every commit on this branch.

## Done (2026-12-08)

- Merge with `main`: `efe1668`. Plan docs: `af78fa0`.
- `.venv` rebuilt on Python 3.15 with all dependencies.
- One `MAX_EVIDENCE_AGE_SECONDS` constant replaces the hard-coded 15 second
  limits. `valid_probe_config` rejects public and dotted probe hosts.
- Live twin lab: both live tests `completed` (`worker_runtime_state` ->
  `running`, `worker_redis_connectivity` -> `connected`).
- Product path: `./infrasage.sh setup`, `start`, `investigate` and `stop` pass.
  `start` verified a vote and ran the three live checks. `investigate` recorded
  a stopped Redis and worker, then abstained without an error.
- Twin self-validation: 5 of 7 checks pass. Reproducibility and injection
  verification were broken and are fixed. Fault-symptom coupling and isolation
  stay "unverified" by design.
- Chaos injection now verifies `State: T (stopped)` from `/proc/1/status`.
- Validation run IDs are unique, so the write-once ground-truth store no longer
  blocks a second suite run.
- `pytest -q` -> 452 passed. `pyflakes` clean. Catalogues PASS.

## Open (needs new scope)

1. **Calibration.** `experiments/aggregates/likelihoods.json` stays `{}`. The
   local calibration records are pre-merge and use outcomes outside the current
   vocabulary. The prior has 15 hypotheses and the lab can inject 6, so
   injectable runs alone cannot fill the table. Keep
   `usage_policy.live_diagnosis: false`.
2. **Runtime checks for symptom coupling and isolation.** These two validation
   checks always fail as "unverified". They need real runtime tests before they
   can pass.
3. **Netdata live binding.** The twin override runs Netdata, but no test has a
   live binding. Keep Netdata and precision tests `live: false`.
4. **Connectivity probe during a Redis stop.** Decided: keep the skip. Docker
   DNS drops a stopped service, so the probe can only return an error. The limit
   is recorded in `tests.yaml`.

## Deferred

- **Frontend.** Out of scope.
