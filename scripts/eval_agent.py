#!/usr/bin/env python3
"""Score the chat agent on synthetic replay scenarios; never touches the lab.

Uses the LLM provider configured in .env (INFRASAGE_LLM_*). Without a working
provider the agent falls back to its offline router, which is reported as
mode=offline_fallback and is not a meaningful score.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from backend.agent.chat_agent import ChatAgent, LLMConfig
from backend.agent.evaluation import FIXTURES_DIR, load_scenarios, run_scenario


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures', type=Path, default=FIXTURES_DIR, help='Scenario directory.')
    parser.add_argument('--scenario', action='append', help='Only run this scenario (repeatable).')
    parser.add_argument('--show-replies', action='store_true', help='Include the agent replies.')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    scenarios = [s for s in load_scenarios(args.fixtures) if not args.scenario or s['name'] in args.scenario]
    if not scenarios:
        print('No matching scenarios.', file=sys.stderr)
        return 2
    config = LLMConfig.from_environment()
    results = [run_scenario(s, lambda replay: ChatAgent(config, tool_dispatch=replay)) for s in scenarios]
    if not args.show_replies:
        for result in results:
            result.pop('reply')
    summary = {'passed': sum(r['passed'] for r in results), 'total': len(results), 'model': config.model,
               'results': results}
    print(json.dumps(summary, indent=2))
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
