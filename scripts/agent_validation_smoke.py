#!/usr/bin/env python3
"""Live smoke test of the adaptive agent with twin validation on the demo lab.

1. Verify the manifest-owned demo lab is healthy, then inject one scenario into it.
2. Ask the chat agent to find and validate the cause. The agent may run
   validate_in_twin, which injects faults only into disposable sandboxes.
3. Always restore the demo lab, verify a baseline vote, and check that no sandbox
   is left behind.

The full agent result is saved under experiments/data/agent/smoke/ (not in git).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

import docker  # noqa: E402

from backend.agent.chat_agent import ChatAgent  # noqa: E402
from backend.tools import twin_validation  # noqa: E402
from backend.twin.sandbox import existing_projects  # noqa: E402
from lab.investigation_service import helper_image  # noqa: E402
from lab.voting_app import STOP_SCENARIOS, DETACH_SCENARIOS, VotingAppLab  # noqa: E402

MANIFEST = ROOT / 'lab/voting-app-manifest.json'
OUTPUT = ROOT / 'experiments/data/agent/smoke'
MESSAGE = ('Something is wrong with the voting app. Find the cause, check your result, '
           'and validate it in the digital twin before you conclude.')


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-fault-injection', action='store_true',
                        help='required: the demo lab is broken on purpose, sandboxes get faults')
    parser.add_argument('--scenario', default='redis_stopped',
                        choices=sorted({*STOP_SCENARIOS, *DETACH_SCENARIOS, 'redis_port_unavailable'}))
    parser.add_argument('--message', default=MESSAGE)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if not args.allow_fault_injection:
        print('the smoke test injects a fault into the demo lab; pass --allow-fault-injection', file=sys.stderr)
        return 2
    if existing_projects():
        print(f'refusing to start: sandboxes already exist {sorted(existing_projects())}', file=sys.stderr)
        return 2
    os.environ[twin_validation.SWITCH] = '1'  # this run is the operator's explicit request
    client = docker.from_env(timeout=10)
    agent = None
    record = {'scenario': args.scenario, 'message': args.message,
              'started_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    status = 1
    try:
        image, reason = helper_image(client)
        if image is None:
            raise RuntimeError(reason)
        lab = VotingAppLab(client, json.loads(MANIFEST.read_text()), image, OUTPUT)
        lab.verify_baseline()
        before = lab.snapshot()
        record['injection'] = lab.inject(args.scenario)
        print(f'injected {args.scenario}: {record["injection"].get("method")}', flush=True)
        try:
            agent = ChatAgent()
            print(f'agent provider mode: {agent.health()["mode"]}', flush=True)
            result = agent.chat(args.message, include_context=True,
                                on_event=lambda event: print('  event', json.dumps(event), flush=True))
            record['result'] = result
        finally:
            restoration = lab.restore(before, restart_worker=True)
            record['restoration'] = {'success': restoration['success'], 'started': restoration['started'],
                                     'healthy': bool(restoration['healthy'])}
            print(f'restored: success={restoration["success"]} started={restoration["started"]}', flush=True)
        left = sorted(existing_projects())
        record['sandbox_residue'] = left
        result = record['result']
        print('\ntools:', ' -> '.join(call['name'] for call in result['tool_calls']))
        print('rounds:', json.dumps(result['rounds'], indent=2, default=str))
        print('\nreply:\n' + result['reply'])
        validated = any(call['name'] == 'validate_in_twin' for call in result['tool_calls'])
        status = 0 if (result['mode'] == 'llm' and validated and not left
                       and record['restoration']['success']) else 1
        record['passed'] = status == 0
    except Exception as error:
        record['error'] = f'{type(error).__name__}: {error}'
        print(record['error'], file=sys.stderr)
    finally:
        if agent is not None:
            agent.close()
        client.close()
        OUTPUT.mkdir(parents=True, exist_ok=True)
        path = OUTPUT / f'{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{args.scenario}.json'
        path.write_text(json.dumps(record, indent=2, default=str))
        print(f'\nsaved {path.relative_to(ROOT)}')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
