#!/usr/bin/env python3
"""Resolve ownership-checked lab targets for the friendly shell launcher."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

import docker
from backend.collectors.tcp_probe import helper_source_sha as helper_source_sha  # used by launcher tests
from lab.investigation_service import (  # stable CLI-facing names
    HELPER_IMAGE_TAG as HELPER_IMAGE_TAG, POLICIES, attempts_value, confidence_value,
    resolve_investigation_args,
)
from lab.voting_app import IsolationError, VotingAppLab
from scripts.demo_live_investigation import main as investigate
from scripts.setup_voting_app_lab import compose_environment

# Stable CLI-facing names consumed by launcher tests.
__all__ = ['main', 'helper_source_sha', 'HELPER_IMAGE_TAG']


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog='Only stopping options are forwarded; targets always come from the owned manifest.')
    parser.add_argument('action', choices=('start', 'status', 'investigate', 'stop'))
    parser.add_argument('--max-attempts', '--max-tests', dest='max_attempts', type=attempts_value)
    parser.add_argument('--confidence-threshold', '--confidence', dest='confidence_threshold',
                        type=confidence_value)
    parser.add_argument('--policy', choices=POLICIES)
    args = parser.parse_args(argv)
    overrides = [item for flag, value in (('--max-attempts', args.max_attempts),
                                          ('--confidence-threshold', args.confidence_threshold),
                                          ('--policy', args.policy))
                 if value is not None for item in (flag, str(value))]
    if overrides and args.action in ('status', 'stop'):
        parser.error(f'{args.action} takes no investigation options')
    manifest_path = ROOT / 'lab/voting-app-manifest.json'
    if not manifest_path.exists():
        parser.exit(1, 'No Voting App manifest. Run ./infrasage.sh start first.\n')
    client = None
    try:
        client = docker.from_env(timeout=10)
        lab = VotingAppLab(client, json.loads(manifest_path.read_text()), '',
                           ROOT / 'experiments/data/phase2c')
        lab.validate_resources()
        if args.action == 'stop':
            manifest = json.loads(manifest_path.read_text())
            subprocess.run(
                ['docker', 'compose', '-p', manifest['project'],
                 '-f', str(ROOT / 'lab' / 'compose.yaml'), 'down', '-v', '--remove-orphans'],
                env=compose_environment(manifest), check=True, timeout=180)
            manifest_path.unlink()
            print('Voting App lab removed: containers, networks and volumes.')
            return 0
        if args.action == 'status':
            for service in sorted(lab.manifest['services']):
                container = lab.owned_container(service)
                print(f'{service}: {container.status}')
            for service in ('vote', 'result'):
                if lab.owned_container(service).status != 'running':
                    print(f'{service} URL: unavailable while stopped; run ./infrasage.sh start')
                    continue
                try:
                    print(f'{service} URL: {lab.service_url(service)}')
                except IsolationError as error:
                    print(f'{service} URL unavailable: {error}')
            return 0
        if args.action == 'start':
            print('Verifying a synthetic vote reaches PostgreSQL...', flush=True)
            lab.verify_baseline()
            print(f'Vote:   {lab.service_url("vote")}', flush=True)
            print(f'Result: {lab.service_url("result")}', flush=True)
        investigation_args, skip_reason = resolve_investigation_args(lab, client)
        if skip_reason:
            print(f'Skipping worker-to-Redis TCP check. {skip_reason}', flush=True)
        print('Starting one research investigation (HEALTHY, DIAGNOSED, or ABSTAIN = insufficient evidence).', flush=True)
        return investigate([*investigation_args, *overrides])
    except Exception as error:
        print(f'Launcher failed: {error}', file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()


if __name__ == '__main__':
    raise SystemExit(main())
