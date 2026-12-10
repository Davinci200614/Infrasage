"""The tools, agent prompt and console API serve whichever application the registry names.

Each app is checked in a fresh process, because the tool schemas are built from the active
app's descriptor at import time (INFRASAGE_APP is read once per process).
"""
import json
import os
import re
from pathlib import Path
import subprocess
import sys

import pytest

from lab.apps.registry import APPS, configured_name, get_app

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = {'services': {
    'web': {'depends_on': {'api': {}}, 'networks': {'front': None},
            'ports': [{'target': 80, 'published': '8080'}]},
    'api': {'depends_on': {'store': {}}, 'networks': {'front': None, 'back': None}},
    'store': {'networks': {'back': None}, 'healthcheck': {'test': ['CMD', 'true']}},
}}
PROBE = r'''
import json, sys
from pathlib import Path
state = sys.argv[1]
if state:
    from lab.apps.compose_app import lab as compose_lab
    compose_lab.STATE_ROOT = Path(state)
from backend.tools import registry
from backend.agent import chat_agent
from backend.api.routes import adapter, apps
tools = registry.openai_tools()
names = [t['function']['name'] for t in tools]
inspect = next(t for t in tools if t['function']['name'] == 'inspect_service')
probe = next(t for t in tools if t['function']['name'] == 'run_probe')
print(json.dumps({
    'app': registry.APP.name, 'tools': names,
    'services': inspect['function']['parameters']['properties']['service']['enum'],
    'probes': probe['function']['parameters']['properties']['probe_name']['enum'],
    'prompt': chat_agent.system_prompt(), 'adapter': adapter(), 'apps': apps(),
    'descriptions': ' '.join(t['function']['description'] for t in tools),
    'route': chat_agent._route('show logs'), 'log_service': chat_agent.DESCRIPTOR.default_log_service,
}))
'''


def _compose_state(tmp_path):
    from lab.apps.compose_app.model import topology_from_config, write_catalogue
    topology = topology_from_config(COMPOSE)
    topology.http_services, topology.service_ports = {'web': 80}, {'web': 80, 'api': 8000, 'store': 5432}
    directory = tmp_path / 'shop'
    write_catalogue(topology, 'shop', directory / 'catalogue')
    (directory / 'manifest.json').write_text(json.dumps({
        'project': 'infrasage-c-shop', 'files': [str(tmp_path / 'compose.yaml')], 'owned': True, 'token': 't',
        'containers': {}, 'networks': {}, 'ports': {}, 'port_keys': {}, 'topology': topology.to_json()}))
    return str(tmp_path)


def _served(app, state='', extra=None):
    env = {**os.environ, 'INFRASAGE_APP': app, 'INFRASAGE_AGENT_TWIN_VALIDATION': '1', **(extra or {})}
    out = subprocess.run([sys.executable, '-c', PROBE, state], cwd=ROOT, env=env, capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize('app, services', [
    ('voting-app', ['db', 'redis', 'result', 'vote', 'worker']),
    ('flask-mysql', ['backend', 'db', 'proxy']),
    ('compose', ['api', 'store', 'web']),
])
def test_tools_prompt_and_api_follow_the_active_app(app, services, tmp_path):
    served = _served(app, _compose_state(tmp_path) if app == 'compose' else '')
    assert served['app'] == app and sorted(served['services']) == services
    assert served['adapter']['app'] == app and sorted(served['adapter']['services']) == services
    assert served['apps']['active'] == app and {a['app'] for a in served['apps']['apps']} == set(APPS)
    assert all(probe in served['adapter']['live_probes'] for probe in served['probes'])
    assert served['adapter']['title'] in served['prompt']
    assert ' -> '.join(served['adapter']['pipeline']) in served['prompt']
    assert served['route'] == ['get_logs', {'service': served['log_service']}]
    # Only the Voting App has a digital twin; elsewhere the sandbox tool is not offered.
    assert ('validate_in_twin' in served['tools']) == (app == 'voting-app')
    assert ('digital twin' in served['prompt'].lower()) == (app == 'voting-app')
    # No other application's service names leak into the tool descriptions or the prompt.
    for foreign in {'redis', 'worker', 'vote', 'backend', 'proxy'} - set(services):
        assert not re.search(rf'\b{foreign}\b', served['descriptions'] + served['prompt']), foreign


def test_unknown_app_is_refused_and_the_default_is_the_demo_lab(monkeypatch):
    monkeypatch.delenv('INFRASAGE_APP', raising=False)
    monkeypatch.setattr('lab.apps.registry.ENV_FILE', Path('/nonexistent'))
    assert configured_name() == 'voting-app'
    with pytest.raises(ValueError, match='unknown application'):
        get_app('nope')


def test_compose_app_without_a_project_says_how_to_start_one(tmp_path, monkeypatch):
    from lab.apps.compose_app import app as compose_app, lab as compose_lab
    monkeypatch.setattr(compose_lab, 'STATE_ROOT', tmp_path)
    monkeypatch.setattr(compose_app, 'known_projects', compose_lab.known_projects)
    monkeypatch.delenv('INFRASAGE_COMPOSE_PROJECT', raising=False)
    with pytest.raises(RuntimeError, match='compose start'):
        compose_app.from_state()
