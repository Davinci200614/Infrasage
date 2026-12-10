#!/usr/bin/env python3
"""Read-only watchdog: investigate when an owned container of the active app fails (INFRASAGE_APP)."""
import argparse
import json
import os
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from backend.daemon.incidents import INCIDENTS_PATH, LOCK_PATH
from backend.daemon.monitor import (
    AlreadyRunningError, Monitor, MonitorConfig, OwnershipError, single_instance, stop_on_signals,
)
from lab.apps.registry import active_app
from scripts.demo_live_investigation import (
    DEFAULT_CONFIDENCE, DEFAULT_MAX_ATTEMPTS, POLICIES, attempts_value, confidence_value,
)


def _bounded(low, high, label):
    def parse(value):
        number = float(value)
        if not math.isfinite(number) or not low <= number <= high:
            raise argparse.ArgumentTypeError(f'{label} must be between {low} and {high}')
        return number
    return parse


def _positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return number


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=_bounded(.5, 300, 'interval'), default=5.0,
                        help='Docker event window and fallback poll interval in seconds (default 5)')
    parser.add_argument('--cooldown', type=_bounded(0, 86400, 'cooldown'), default=30.0,
                        help='Seconds before an identical failure is investigated again (default 30)')
    cycles = parser.add_mutually_exclusive_group()
    cycles.add_argument('--once', action='store_true', help='Run one monitoring cycle and exit')
    cycles.add_argument('--max-cycles', type=_positive_int, help='Exit after N monitoring cycles')
    parser.add_argument('--max-attempts', type=attempts_value, default=DEFAULT_MAX_ATTEMPTS)
    parser.add_argument('--confidence-threshold', type=confidence_value, default=DEFAULT_CONFIDENCE)
    parser.add_argument('--policy', choices=POLICIES, default='ratio')
    parser.add_argument('--agent', action='store_true',
                        help='After each incident investigation, ask the chat agent about it and store its '
                             'answer on the incident (also INFRASAGE_WATCH_AGENT=1). Needs an LLM provider.')
    parser.add_argument('--incidents', type=Path, default=INCIDENTS_PATH, help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    app = active_app()
    config = MonitorConfig(interval=args.interval, cooldown=args.cooldown, once=args.once,
                           max_cycles=args.max_cycles, incidents_path=args.incidents,
                           confidence_threshold=args.confidence_threshold,
                           max_attempts=args.max_attempts, policy=args.policy, application=app.name)
    try:
        with single_instance(LOCK_PATH), app.owned() as (lab, client):
            follow_up = None
            if args.agent or os.environ.get('INFRASAGE_WATCH_AGENT') == '1':
                from backend.agent import ChatAgent
                from backend.daemon.agent_follow_up import make_follow_up
                follow_up = make_follow_up(ChatAgent())
            monitor = Monitor(client, lab, config=config, follow_up=follow_up,
                              log=lambda message: print(message, file=sys.stderr, flush=True))
            print(f'Watching owned {app.title} services every {config.interval:g}s '
                  f'(cooldown {config.cooldown:g}s); incidents -> {config.incidents_path}',
                  file=sys.stderr, flush=True)
            with stop_on_signals(monitor):
                summary = monitor.run()
            print(json.dumps({'watchdog': summary}), flush=True)
            return 0
    except FileNotFoundError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (AlreadyRunningError, OwnershipError) as error:
        print(f'Watchdog stopped: {error}', file=sys.stderr)
        return 1
    except Exception as error:
        print(f'Watchdog failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
