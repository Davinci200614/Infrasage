#!/usr/bin/env python3
"""Diagnose any Docker Compose application with generated probes and catalogue (lab/apps/compose_app).

  start --file PATH [--file PATH ...] [--name NAME]   run it as project infrasage-c-NAME (loopback ports)
  adopt --project P --file PATH [--name NAME]         attach read-only to a running project
  status | stop | restore                             (stop removes only a project InfraSage started)
  investigate [--exhaustive] [--agent-check]          one read-only investigation, unchanged Core engine
  inject stop|freeze|detach SERVICE [--network N] --allow-fault-injection   started projects only
  catalogue                                           print where the generated catalogue lives
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

import docker  # noqa: E402

from lab.apps.base import run_table_investigation, table_agent_check  # noqa: E402
from lab.apps.compose_app.lab import FAULTS, ComposeLab, known_projects, state_dir  # noqa: E402
from lab.apps.compose_app.model import ident, probe_table  # noqa: E402


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['start', 'adopt', 'stop', 'status', 'investigate', 'inject', 'restore',
                                           'catalogue'])
    parser.add_argument('fault', nargs='?', choices=FAULTS)
    parser.add_argument('service', nargs='?')
    parser.add_argument('--file', action='append', default=[], help='compose file (repeat for overlays)')
    parser.add_argument('--name', help='InfraSage name for this project (default: the only one, or the file\'s folder)')
    parser.add_argument('--project', help='running Compose project to adopt')
    parser.add_argument('--network', help='for detach: the network to cut SERVICE off (default: its only one)')
    parser.add_argument('--max-attempts', type=int, default=8)
    parser.add_argument('--confidence-threshold', type=float, default=0.80)
    parser.add_argument('--deadline', type=float, default=45.0)
    parser.add_argument('--exhaustive', action='store_true', help='run every probe (calibration style)')
    parser.add_argument('--agent-check', action='store_true',
                        help="after a HEALTHY round, run the agent's check: every unused probe that could refute it")
    parser.add_argument('--full', action='store_true', help='print the whole engine trace')
    parser.add_argument('--allow-fault-injection', action='store_true')
    args = parser.parse_args(argv)
    if args.action in ('start', 'adopt') and not args.file:
        parser.error(f'{args.action} needs --file')
    if args.action == 'adopt' and not args.project:
        parser.error('adopt needs --project')
    if (args.action == 'inject') != (args.fault is not None and args.service is not None):
        parser.error('inject needs a fault and a service, and only inject takes them')
    return args


def _name(args) -> str:
    if args.name:
        return ident(args.name)
    if args.action in ('start', 'adopt'):
        return ident(args.project or Path(args.file[0]).resolve().parent.name)
    chosen = os.getenv('INFRASAGE_COMPOSE_PROJECT', '').strip()
    if chosen:
        return ident(chosen)
    projects = known_projects()
    if len(projects) != 1:
        raise ValueError(f'choose a project with --name: {projects or "none started"}')
    return projects[0]


def main(argv=None) -> int:
    args = parse_args(argv)
    client = docker.from_env(timeout=30)
    try:
        name = _name(args)
        lab = ComposeLab(client, name)
        if args.action == 'start':
            print(json.dumps(lab.start(args.file), indent=2))
        elif args.action == 'adopt':
            print(json.dumps(lab.adopt(args.project, args.file), indent=2))
        elif args.action == 'stop':
            lab.stop()
            print(f'compose project {name} released')
        elif args.action == 'status':
            print(json.dumps(lab.status(), indent=2))
        elif args.action == 'catalogue':
            print(state_dir(name) / 'catalogue')
        elif args.action == 'inject':
            print(json.dumps(lab.inject(args.fault, args.service, network=args.network,
                                        allow_fault_injection=args.allow_fault_injection)))
        elif args.action == 'restore':
            print(json.dumps(lab.restore(), indent=2))
        else:
            from backend.diagnosis.catalogue_loader import load_catalogues
            directory = state_dir(name) / 'catalogue'
            catalogues = load_catalogues(directory, research_mode=True)
            probes = probe_table(lab.topology())
            targets = lab.targets()
            payload = run_table_investigation(
                directory, targets, probes, application=lab.manifest()['project'],
                max_attempts=args.max_attempts, confidence_threshold=args.confidence_threshold,
                deadline_seconds=args.deadline, exhaustive=args.exhaustive, catalogues=catalogues)
            if args.agent_check and not args.exhaustive:
                payload['agent_check'] = table_agent_check(catalogues, targets, probes, payload,
                                                           args.confidence_threshold, args.deadline)
            if not args.full:
                payload.pop('investigation')
            print(json.dumps(payload, indent=2, default=str))
        return 0
    except subprocess.CalledProcessError as error:
        print(f'docker compose failed: {(error.stderr or "").strip()[-800:]}', file=sys.stderr)
        return 1
    except (FileNotFoundError, PermissionError, ValueError, RuntimeError) as error:
        print(f'{type(error).__name__}: {error}', file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
