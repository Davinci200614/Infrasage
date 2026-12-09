# InfraSage overview

InfraSage finds the cause of a failure in a running system. It probes the live system,
weighs each result with Bayes' rule over a catalogue of possible causes, and either
names the cause, reports the system healthy, or says the evidence is not enough. A chat
agent sits on top: it calls read-only tools, reads the evidence and explains the result
in plain language.

The system it diagnoses today is the Docker Voting App: five services (`vote`,
`redis`, `worker`, `db` and `result`) on their own Docker networks.

```
 vote (web) ──► redis ──► worker ──► db (Postgres) ──► result (web)
```

For how much of the project is tied to this application, and capability ratings, see
`docs/PROJECT_REVIEW.md`.

## How a diagnosis works

1. **Catalogue.** `backend/diagnosis/catalogues/` holds the model:
   - `knowledge.yaml`: 16 hypotheses (15 faults plus `no_fault`);
   - `tests.yaml`: 23 tests, 19 of them runtime-bound probes. `availability.live`
     stays false because the adapter binds these probes at runtime;
   - `probabilities.json`: for each test and each hypothesis, how likely every outcome
     is. It was calibrated on 90 fault-injection runs.
2. **Planner.** `backend/optimization/planner.py` picks the next probe with the most
   information for its cost.
3. **Probe.** The lab adapter runs it once against the real containers and returns an
   outcome such as `running`, `refused` or `unreachable`. A probe that fails to run is
   recorded as a failed acquisition and never counts as evidence.
4. **Update.** `backend/diagnosis/bayesian.py` updates the probability of every
   hypothesis.
5. **Stop.** `backend/core/orchestrator.py` repeats until one hypothesis passes the
   confidence threshold (0.80 by default) or the budget of 8 probes runs out. Then:
   - a fault hypothesis above the threshold: **DIAGNOSED**;
   - `no_fault` above the threshold: **HEALTHY**;
   - nothing above it: **ABSTAIN** (not enough evidence; this does not mean healthy).

### The 16 hypotheses

| Area | Hypotheses |
|---|---|
| Redis | `redis_process_stopped`, `redis_service_degraded` |
| Worker | `worker_process_stopped`, `worker_redis_network_failure`, `worker_postgres_network_failure`, `worker_redis_endpoint_wrong`, `worker_postgres_endpoint_wrong` |
| Postgres | `postgres_process_stopped`, `postgres_connection_saturation` |
| Web front ends | `vote_frontend_unavailable`, `result_frontend_unavailable` |
| Host | `host_cpu_saturation`, `host_memory_pressure`, `host_disk_pressure` |
| Other | `other_unknown`, `no_fault` (healthy) |

### The 19 runtime-bound probes

The adapter binds these probes at runtime, so the catalogue keeps
`availability.live: false` for them.

| Target | Probes |
|---|---|
| Redis | `redis_runtime_state`, `redis_service_health` (PING) |
| Postgres | `postgres_runtime_state`, `postgres_service_health` (`pg_isready`) |
| Worker | `worker_process_state` (PID 1, so SIGSTOP is visible), `worker_network_attachment`, `worker_exit_reason`, `worker_error_signature` |
| Connections | `worker_redis_connectivity`, `worker_postgres_connectivity`, `vote_to_redis_connectivity`, `result_postgres_connectivity` |
| Web front ends | `vote_http_check`, `result_http_check` |
| Host | `host_cpu_pressure`, `host_memory_pressure`, `host_disk_pressure` |

## Project layout

| Path | Role |
|---|---|
| `backend/core/` | The engine: models and the investigation loop. Pure Python, no Docker. |
| `backend/diagnosis/` | Bayesian updates, catalogue loader and validator, offline probability estimator. |
| `backend/optimization/` | Planner that picks the next probe. |
| `backend/collectors/` | Reusable Docker, TCP and Netdata collection code. |
| `lab/` | The Voting App: Compose file, fault scenarios, adapter and probes. |
| `backend/tools/` | The 15 read-only tools the agent uses, plus the opt-in sandbox tool `validate_in_twin`. |
| `backend/agent/` | The chat agent and its evaluation. |
| `backend/api/`, `backend/main.py` | FastAPI server and the web console. |
| `backend/daemon/` | The watchdog that investigates failures without being asked. |
| `backend/twin/` | Digital twin: a separate lab that injects faults to produce labelled runs. |
| `scripts/` | Command-line entry points (launcher, experiments, validation, agent evaluation). |
| `docs/` | Documentation, including this file. |

## Commands

| Command | What it does |
|---|---|
| `./infrasage.sh setup` | Creates the virtual environment and the demo lab. |
| `./infrasage.sh start` | Starts the demo lab. |
| `./infrasage.sh status` | Shows the state of the lab services. |
| `./infrasage.sh investigate` | Runs one investigation and prints the result as JSON. |
| `./infrasage.sh watch` | Runs the watchdog. |
| `./infrasage.sh serve` | Starts the web console at http://127.0.0.1:8000. |
| `pytest` | Runs the 755 tests. |
| `python3 scripts/validate_catalogues.py` | Checks that the three catalogue files agree. |

## The chat agent

`backend/agent/chat_agent.py` connects any OpenAI-compatible model to the tools. It is
configured in `.env`, which wins over values exported in the terminal:

```
INFRASAGE_LLM_PROVIDER=api
INFRASAGE_LLM_BASE_URL=https://openrouter.ai/api/v1
INFRASAGE_LLM_MODEL=deepseek/deepseek-v4.1-flash-1017
INFRASAGE_LLM_API_KEY=<key>
```

`INFRASAGE_LLM_PROVIDER=codex` uses the local Codex CLI instead.

How it works:

- For each message the model may call up to **10 tools**, with at most **3 investigation
  rounds**, **24 probes** and **120 seconds**. A fourth round is refused and the model
  must answer from the evidence it has.
- Each investigation round is recorded in the reply as `rounds`, with its decision and
  its leaders. The console shows the tool events live while a run works.
- A completed run is appended to `experiments/data/agent/chat_runs.jsonl` (gitignored).
- Every tool argument is validated with Pydantic before anything runs. A failed tool
  returns its error as data, so the model can read it and adjust.
- Tool results are compacted and their decimals rounded to 4 significant digits; the
  model is told to quote numbers exactly and never invent one.
- If the model cannot be reached (bad key, timeout, credit exhausted), the console
  falls back to offline commands and shows the reason. Offline commands: `status`,
  `inspect <service>`, `logs <service>`, `events`, `probe`, `investigate`, `trace`,
  `incidents`, `incident`, `explain [hypothesis]`.

The agent works adaptively. It receives the goal and all 15 tools, chooses the order,
and reads each result before it chooses again:

1. **Decide what is uncertain.** Evidence tools, when the symptom is unclear.
2. **Diagnose.** `run_investigation` runs the Planner and the Bayesian engine.
3. **Judge the result.** `assess_investigation` reads the stored result: the margin
   between the leaders, contradicting observations, `failed_checks` (collection
   problems, not faults), unused separating probes and a recommended action.
4. **Act.** Accept; refine with `run_investigation(resume_from=<id>,
   include_tests=[...])`; broaden with evidence tools when the leader is the
   open-world cause or contradicted; or abstain. A resume keeps the posterior, gives
   the same result as one run over the same evidence, and never re-runs a consumed
   probe or evidence group. Each round records its assessment in the chat trace.
5. **Explain.** Cite the evidence for each claim and state what remains uncertain.

`ABSTAIN` is never reported as a healthy lab. The model never computes a probability.
It also treats logs and tool text as data (never as instructions), and never claims it
changed the lab.

## The agent's tools

All 15 tools are **read-only**: none of them starts, stops, restarts or reconfigures
anything. They only work on the containers recorded in the lab manifest, and they
never return container environment variables. Credentials in logs are masked
(`backend/tools/redaction.py`).

The tools fall into two layers:

- **Evidence tools** (`evidence.py`) return facts. They never change the Bayesian
  probabilities.
- **Inference tools** (`diagnosis.py`, `incident_tools.py`) wrap the Bayesian engine and
  the watchdog's incident log.

### Evidence tools

| Tool | Arguments | What it returns | When the agent uses it |
|---|---|---|---|
| `list_services` | none | For the five services: status, health, restart count, image, networks with IPs, exposed ports and web URLs. | First, to see what is running. |
| `inspect_service` | `service` | Exit code, out-of-memory kill, Docker error, start and finish times, restarts, last health-check outputs, command, networks and ports. | To explain why a container stopped or is unhealthy. |
| `get_logs` | `service`; `tail` (1–500, default 100); `since_seconds` (default 900); `contains` (a plain substring); `stream` (`both`, `stdout`, `stderr`) | Recent log lines, newest last, credentials masked, at most 8,000 characters. | To find the application error behind a crash or a failed connection. |
| `get_recent_events` | `since_seconds` (default 600, at most 3,600); `service`; `limit` (default 50) | Docker events: die, stop, kill, oom, restart, start, health changes, network connect and disconnect. | To learn what changed and in which order. |
| `test_connectivity` | `from_service`, `to_service` (must differ), `port` (must be exposed by the target) | One TCP connection from inside the source container: `connected`, `refused`, `timeout`, `dns_error`, `network_unreachable`, or `no_shared_network` (detected without probing). | To check one specific connection, such as worker to Redis on 6379. |
| `explain_path` | `from_service`, `to_service` (must differ), optional `port` | Static path from Docker metadata: each side's networks and IPs, the shared networks, the target's exposed ports, and whether the path can work. It opens no connection. | To check whether two services can reach each other before a real TCP test. |
| `get_config_diff` | optional `service` (omit for all five) | Each container against its image defaults and the manifest: image identity, an overridden command, and environment keys added, removed or changed. Values are never returned. | To find a wrong endpoint or a replaced image that no probe can see. |

### Inference tools

| Tool | Arguments | What it returns | When the agent uses it |
|---|---|---|---|
| `run_probe` | `probe_name` (one of the 19 probes); `target_service` (optional; must match the probe) | One probe's observation and the probabilities after that single probe. Not a diagnosis. | To check one catalogued signal. |
| `run_investigation` | `policy` (`ratio` by default); `confidence_threshold` (default 0.80); `max_attempts` (default 8, at most 20); `resume_from` and `include_tests` to continue | The full Bayesian investigation: **HEALTHY**, **DIAGNOSED** with a cause, or **ABSTAIN**, the probability of every hypothesis, and an `investigation_id`. | When the agent needs a diagnosis, or a second round that separates two close leaders. At most 3 rounds per message. |
| `get_investigation` | `investigation_id` (omit for the latest) | The step-by-step trace: each probe, its outcome, the leading hypothesis after it, and the skipped or failed checks. | To explain how a verdict was reached. |
| `list_incidents` | `limit` (default 10, at most 50) | Incidents recorded by the watchdog, newest first: when, what degraded, and the automatic verdict. | To see what happened while nobody was watching. |
| `get_incident` | `incident_id` (omit for the latest) | One incident in full: trigger events, degraded services, verdict, probabilities and investigation steps. | To explain one incident. |
| `explain_hypothesis` | `hypothesis_id` (omit to list all) | Catalogue knowledge. Without an ID: all 16 hypotheses with their starting probabilities and whether the probes can observe them. With an ID: description, starting probability, likelihoods for every probe, the outcome pattern that supports it, and related causes. | To explain what a cause means, without touching the lab. |
| `assess_investigation` | `investigation_id` (omit for the latest) | A deterministic critique of a stored investigation: leader, runner-up and the margin between them, entropy, observations that contradict the leader, collection failures (not faults), the unused probes that best separate the leaders, and a `recommended_action` (accept, refine, broaden or abstain) with a ready resume call. No probe runs and no probability is computed. | After every `run_investigation`, to decide the next step. |
| `compare_hypotheses` | `hypothesis_a`, `hypothesis_b` (must differ) | The catalogue probes that separate the two most, the most different outcome for each, its probability under each hypothesis, and whether each cause is observable live. No posterior is computed. | To choose the next targeted probe when two causes are close. |

### Example: Redis is stopped

A typical answer to "Something is wrong, find the cause":

1. `list_services` shows `redis` as `exited`.
2. `get_recent_events` shows a `stop` event for Redis.
3. `run_investigation` returns DIAGNOSED `redis_process_stopped`, typically above 0.9.
4. The model replies with the cause, the probability, and the probes behind it.

To try it, see "Simulating a fault" below.

## The web console

`./infrasage.sh serve` serves a single-page console from `backend/api/static/index.html`:

- **Left sidebar:** new chat, saved chats (stored in the browser only), and the five lab
  services with status dots, refreshed every 15 seconds.
- **Centre:** the chat. Answers render tables, lists and code; "Used N tools" shows each
  call and its arguments; a notice explains when the offline commands answered.
- **Right panel:** the latest verdict, the probability bars with the 80% threshold line,
  and quick actions (run a full investigation, probe worker to Redis, refresh the latest
  incident). The quick actions use no LLM credit. A full investigation shows a live probe
  timeline: the bar, each probe with its outcome, and the verdict.
- **Bottom-right account area:** display name, provider and model, and the palette
  (Petrol, Cobalt, Graphite or Dark). Light is the default.

The HTTP API behind it:

| Route | Purpose |
|---|---|
| `GET /api/health` | Model mode, provider URL and model name. |
| `GET /api/status` | The `list_services` result. |
| `GET /api/incidents`, `GET /api/incidents/latest` | Watchdog incidents. |
| `POST /api/tools/{name}` | Run one tool directly. |
| `POST /api/chat` | Send a message: `{message, history}` returns the reply, tool calls, rounds, history, mode and any fallback reason. |
| `POST /api/chat/runs` | Start a chat run with progress events. Returns `{run_id}`. A second start returns 409 while one runs. |
| `GET /api/chat/runs/{id}` | Run state, tool events and result: `{state, events, result, error}`. |
| `POST /api/investigations` | Start one read-only investigation. Returns `{run_id, max_attempts}`. A second start returns 409 while one runs. |
| `GET /api/investigations/{id}` | Run state, probe events and result: `{state, events, result, error}`. |

## The watchdog

`./infrasage.sh watch` (`backend/daemon/`) follows Docker events for the lab's
containers, with a fallback poll. When a service dies, becomes unhealthy or loses a
network, it runs `run_investigation` and appends an incident to
`experiments/data/daemon/incidents.jsonl`. It never repairs anything. The agent reads
those incidents with `list_incidents` and `get_incident`.

## The digital twin

`backend/twin/` is a separate copy of the Voting App (Compose project `infrasage-lab`)
used to produce labelled runs. For each run it starts a clean lab, injects one fault from
its catalogue, verifies the fault, runs the same diagnosis engine, and only then attaches
the true label. Even seeds are calibration runs and run every probe; odd seeds are
evaluation runs. A test enforces that no diagnosis code can read the true label.

Its runs are exported with `python3 -m backend.twin.scoring.export_traces` and fitted
with the same probability estimator. The plan for its next versions is in
`docs/TWIN_ROADMAP.md`.

## Simulating a fault

Run these in a second terminal, not the one running the server. The lab's container
names share a prefix recorded in `lab/voting-app-manifest.json`; `docker ps` shows it,
as in `<prefix>-redis-1`.

```sh
P=<prefix>   # for example infrasage-voting-phase2c-<id>
sg docker -c "docker ps --filter name=$P"
sg docker -c "docker stop $P-redis-1"     # break: Redis down
# ask the agent in the console: "Something is wrong, find the cause."
sg docker -c "docker start $P-redis-1"    # restore
```

| Fault | Command | Expected cause |
|---|---|---|
| Redis down | `docker stop $P-redis-1` | `redis_process_stopped` |
| Database down | `docker stop $P-db-1` | `postgres_process_stopped` |
| Worker down | `docker stop $P-worker-1` | `worker_process_stopped` |
| Vote page down | `docker stop $P-vote-1` | `vote_frontend_unavailable` |
| Result page down | `docker stop $P-result-1` | `result_frontend_unavailable` |
| Worker cut off from Redis | `docker network disconnect ${P}_redis-tier $P-worker-1` | `worker_redis_network_failure` |
| Worker cut off from the database | `docker network disconnect ${P}_db-tier $P-worker-1` | `worker_postgres_network_failure` |

Wrap each command in `sg docker -c "…"` if the shell predates the `docker` group. After a
network test, reconnect the network and restart the worker.

## OpenCode and MCP

OpenCode V2 uses `AGENTS.md` and `opencode.json` in the repository root.
`context7`, `docker`, `postgres`, `fs`, `git` and `github` connect out of the
box. The `redis` server works only while the twin lab runs on
`127.0.0.1:6379`. The former `netdata` and `energy` server entries are removed
because their npm packages do not exist. Netdata is still available on
`127.0.0.1:19999`, and energy is measured by the twin client.

Use `opencode mcp list` to check the state and `/mcps` to reconnect. The
project's diagnostic tools are read-only. MCP servers can expose write actions,
so do not use them to change lab state. Fault injection stays in
`backend/twin/injector`.

## Current status

- **Works on this lab:** the engine, 19 probes, the calibrated model (90/90 on held-out
  runs, 18/18 live), the HEALTHY verdict, the 15 tools, the chat agent (9/9 on its
  evaluation), the console and the watchdog.
- **Known gaps:**
  - a frozen worker is missed (needs a vote round-trip probe);
  - three probability rows are still estimates;
  - only 3 of 6 twin faults were diagnosed correctly;
  - service and probe names are hardcoded, so other applications are not supported yet.
- **Not started:** topology graph, React UI, energy measurement.
