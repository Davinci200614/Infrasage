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
- Twin self-validation: 6 of 7 checks pass. Reproducibility and injection
  verification were broken and are fixed. Isolation is now a runtime check.
  Fault-symptom coupling is now a runtime check and records one real miss:
  `connectivity_or_endpoint` cannot break the worker's already-open Redis
  connection.
- Chaos injection now verifies `State: T (stopped)` from `/proc/1/status`.
- The DNS revert and the repair `dns_correct` check now compare with Redis's real
  lab address instead of assuming the `172.18.` subnet.
- Validation run IDs are unique, so the write-once ground-truth store no longer
  blocks a second suite run.
- The demo launcher saves each investigation under `experiments/data/phase2c/`
  and prints its `artifact_path`.
- `pytest -q` -> 454 passed. `pyflakes` clean. Catalogues PASS.

## Open (needs new scope)

1. **Calibration.** `experiments/aggregates/likelihoods.json` stays `{}`. The
   local calibration records are pre-merge and use outcomes outside the current
   vocabulary. The prior has 15 hypotheses and the lab can inject 6, so
   injectable runs alone cannot fill the table. Keep
   `usage_policy.live_diagnosis: false`.
2. **`connectivity_or_endpoint` does not couple.** The worker re-resolves Redis
   only after its connection drops, so a `/etc/hosts` override has no effect on
   an open connection. Fixing it needs a worker restart in the fault or a
   different injection, which changes the fault catalogue.
3. **Netdata live binding.** The twin override runs Netdata, but no test has a
   live binding. Keep Netdata and precision tests `live: false`.
4. **Connectivity probe during a Redis stop.** Decided: keep the skip. Docker
   DNS drops a stopped service, so the probe can only return an error. The limit
   is recorded in `tests.yaml`.

## Deferred

- **Frontend.** Out of scope.
