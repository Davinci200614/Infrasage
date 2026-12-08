# InfraSage Merge Plan — remaining work

Branch: `integration/consolidated`. Keep the merge and the follow-up commits on
this branch. Do not create another branch.

The merge with `main` is already applied in the working tree. What was pulled,
what was kept and what was verified is recorded at the top of
`backend/twin/STATUS.md`. Do not re-run the old merge phases.

Already verified on 2026-12-08:
- `pytest -q` -> 441 passed (Docker stub, no daemon).
- `pytest backend/twin/tests -q` -> 34 passed.
- `pyflakes backend scripts tests lab` -> clean.
- `scripts/validate_catalogues.py` -> PASS.
- `bash -n infrasage.sh test_twin.sh` -> clean.

---

## 1. Rebuild the venv

The current `.venv` has no `pip`, `pytest`, `docker` or `yaml`. Remove it and
create it again.

```sh
rm -rf .venv
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

## 2. Fix the remaining code (small)

Do these after the venv works and before the lab run. They change how evidence
is admitted and how the probe resolves a host.

1. **Freshness comes from config**
   - Files: `backend/core/orchestrator.py:247`, `backend/core/collector_manager.py:343,499`.
   - Problem: the 15 second limit is hard-coded in three places.
   - Fix: add one constant or config field and use it in all three.
2. **Probe host allowlist**
   - File: `backend/collectors/tcp_probe.py:25-47`.
   - Problem: `valid_probe_config` checks the host format but accepts any
     resolvable name.
   - Fix: allow only loopback and private ranges. Reject public addresses.
3. **Redact the Docker endpoint (optional)**
   - File: `backend/collectors/tcp_probe.py`.
   - Problem: `docker_endpoint` is copied into probe results.
   - Fix: drop the field or replace it with `docker`.
4. **Skip the rest**
   - `DockerCollector.collect()` is not on the live path. Leave it.
   - CRLF and French comments are cosmetic. Leave them.

After the edits:

```sh
.venv/bin/pip install pyflakes
.venv/bin/python -m pyflakes backend/ tests/ scripts/
.venv/bin/python -m pytest -q
```

## 3. Commit the merge on this branch

```sh
git switch integration/consolidated   # already the current branch
git status --short
git diff --check
git add -A
git commit -m "merge: reconcile integration/consolidated with main"
```

Two commits are fine: one for the merge, one for the step 2 fixes. Do not push
until the lab check in step 4 passes.

## 4. Verify the 2 live tests in the real lab

The catalogue marks only two tests live:
- `worker_runtime_state`
- `worker_redis_connectivity`

Both still need a real lab record. Use the twin lab (`infrasage-lab`,
`compose.twin.yaml`), not `./infrasage.sh`. That script starts the phase2c demo
lab, which is a different project.

```sh
# Build the pinned app images and the TCP probe image once.
sg docker -c 'docker compose -p infrasage-lab -f lab/compose.twin.yaml -f lab/docker-compose.infrasage.yml build'
.venv/bin/python scripts/build_tcp_probe_image.py

# Full twin sequence: reset, baseline, inject, investigate, revert, teardown.
./test_twin.sh
```

The run record is written to `experiments/runs/<run_id>.json`. Read its
`diagnosis.tests` list.

Pass criteria:
- Five services running in project `infrasage-lab`.
- The synthetic vote reaches PostgreSQL.
- `worker_runtime_state` returns `completed`.
- `worker_redis_connectivity` returns `completed` with `connected`, `refused`
  or `timeout`.
- No test is reported as `completed` with a missing binding.

## 5. Record the result and close

1. Add the live run IDs and outcomes to `backend/twin/STATUS.md`.
2. Decide the old validation file:
   - Keep `experiments/validation/seed_determinism.json`, or
   - Move it to `experiments/archive/`.
3. If the live run fails, fix the probe or binding before you push. Do not mark
   a test live without a passing record.

---

## Deferred (do not implement now)

- **Netdata live tests.** The lab has no Netdata agent. Keep all Netdata and
  precision tests `live: false`. Netdata stays the primary observer by design,
  but it has no live binding yet.
- **Calibration tables.** `experiments/aggregates/likelihoods.json` stays `{}`
  until valid calibration runs exist. Do not load an empty table.
- **Twin self-validation.** The reset, symptom-coupling and log-isolation checks
  need a lab run. Leave them unverified until then.
- **Frontend.** Out of scope.

## Out of scope

- The old "20 verified tests" premise was false. Only 2 tests are live.
- `scripts/test_twin.sh` was deleted. `test_twin.sh` is the only lab script.
