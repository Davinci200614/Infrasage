# InfraSage Plan — remaining work

Branch: `integration/consolidated`. Keep every commit on this branch.

## Done (2026-12-08)

- Merge with `main`: `efe1668`. Plan docs: `af78fa0`.
- `.venv` rebuilt on Python 3.15 with all dependencies.
- `3f12ea7`: one `MAX_EVIDENCE_AGE_SECONDS` constant replaces the hard-coded
  15 second limits; `valid_probe_config` rejects public and dotted probe hosts.
- `pytest -q` -> 449 passed. `pyflakes` clean. Catalogues PASS.
- Live lab run with `./test_twin.sh`: baseline vote landed, fault injected and
  reverted, teardown clean. Both live tests `completed`:
  `worker_runtime_state` -> `running`, `worker_redis_connectivity` ->
  `connected`. Evidence is in `backend/twin/STATUS.md`.
- Old `seed_determinism.json` moved to
  `experiments/archive/seed_determinism-2026-11-15.json`.

## Remaining

1. **Probe config for a stopped Redis.** `_probe_config` in
   `backend/api/investigate.py` returns `None` when the Redis container has no
   network IP. Under `redis_process_stopped` the investigation therefore skips
   `worker_redis_connectivity` and records only the two runtime tests. Decide
   whether the probe may use the service name without an IP, then record the
   result in `backend/diagnosis/catalogues/tests.yaml`.
2. **Calibration.** `experiments/aggregates/likelihoods.json` stays `{}` until
   valid calibration runs exist. Keep `usage_policy.live_diagnosis: false`.
3. **Twin self-validation.** The reset, symptom-coupling and log-isolation
   checks need a lab run. `experiments/validation/` is empty.
4. **Netdata live tests.** Keep all Netdata and precision tests `live: false`.
   The lab defines a Netdata container but no test has a live binding.

## Deferred

- **Frontend.** Out of scope.
