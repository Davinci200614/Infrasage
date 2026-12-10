"""The Docker Voting App demo lab as a ``LabApp``: the existing launcher path, unchanged.

``owned`` checks the manifest exactly as before; ``investigate`` and ``probe`` run the same
bound investigation as ``./infrasage.sh investigate`` (19 runtime-bound probes, the
calibrated model), so moving them here changes no verdict.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, replace
import json
from pathlib import Path

import docker

from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from lab.apps.base import LabApp
from lab.investigation_service import (
    parse_args, probe_context, resolve_investigation_args, run_live_investigation_payload,
)
from lab.voting_app import VotingAppLab
from lab.voting_app_descriptor import COMPOSE_PATH, VOTING_APP
from lab.voting_app_diagnostics import (
    CollectorManager, VOTING_APP_CATALOGUE_DIR, build_investigation_config, run_voting_app_investigation,
)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / 'lab/voting-app-manifest.json'


class VotingApp(LabApp):
    name = 'voting-app'
    title = 'Docker Voting App'
    descriptor = VOTING_APP
    catalogue_dir = VOTING_APP_CATALOGUE_DIR
    compose_path = COMPOSE_PATH
    supports_sandbox_validation = True

    @contextmanager
    def owned(self):
        """Yield an ownership-validated lab and its Docker client, always closing the client."""
        if not MANIFEST_PATH.exists():
            raise FileNotFoundError('No Voting App manifest. Run ./infrasage.sh start first.')
        client = docker.from_env(timeout=10)
        try:
            lab = VotingAppLab(client, json.loads(MANIFEST_PATH.read_text()), '',
                               ROOT / 'experiments/data/phase2c')
            lab.validate_resources()
            yield lab, client
        finally:
            client.close()

    def _cli_args(self):
        with self.owned() as (lab, client):
            return resolve_investigation_args(lab, client)

    def investigate(self, *, max_attempts, confidence_threshold, policy='ratio', resume=None,
                    include_tests=None, run_all_included=False):
        cli_args, skip_reason = self._cli_args()
        options = parse_args([*cli_args, '--max-attempts', str(max_attempts),
                              '--confidence-threshold', str(confidence_threshold), '--policy', policy])
        payload = run_live_investigation_payload(options, resume=resume, include_tests=include_tests,
                                                 run_all_included=run_all_included)
        if skip_reason:
            payload['warnings'] = [f'{self.descriptor.tcp_probe} skipped: {skip_reason}']
            payload['tcp_skip_reason'] = skip_reason
        return payload

    def probe(self, name):
        cli_args, skip_reason = self._cli_args()
        options = parse_args(cli_args)
        if name == self.descriptor.tcp_probe and options.runtime_only:
            raise RuntimeError(f'{name} unavailable: {skip_reason}')
        loaded = load_catalogues(self.catalogue_dir, research_mode=True)
        manager = CollectorManager(loaded)
        try:
            config = build_investigation_config(
                {'container_id': options.redis_id}, {'container_id': options.worker_id},
                redis_host=options.redis_host, redis_port=options.redis_port, helper_image=options.helper_image,
                runtime_only=options.runtime_only, probe_context=probe_context(options))
            if name not in config.test_ids:
                raise RuntimeError(f'{name} cannot be bound in the current lab state')
            config = replace(config, test_ids=(name,))
            result = run_voting_app_investigation(
                loaded, manager, config, DiagnosticPolicy('fixed', (name,)), StoppingConfig(max_tests=1))
        finally:
            manager.close()
        event = next((e for e in result.trace if e['event'] == 'observation'), {})
        return {'observation': asdict(result.result.observations[0]) if result.result.observations else None,
                'admitted': event.get('admitted', False), 'admission_reason': event.get('reason'),
                'final_beliefs': result.result.final_beliefs}


APP = VotingApp()
