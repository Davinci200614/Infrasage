"""The adapter descriptor is the only source of application names for tools, agent and console."""
from pathlib import Path
import re

import pytest
import yaml

from backend.agent import chat_agent
from lab.voting_app_descriptor import COMPOSE_PATH, VOTING_APP, AdapterDescriptor, load_descriptor

ROOT = Path(__file__).resolve().parents[1]
# Files that must take application names from the descriptor, never from literals.
GUARDED = [*sorted((ROOT / 'backend/tools').glob('*.py')), *sorted((ROOT / 'backend/agent').glob('*.py')),
           ROOT / 'backend/api/routes.py', ROOT / 'backend/api/static/index.html',
           *sorted((ROOT / 'backend/api/static/js').glob('*.js'))]


def test_voting_app_descriptor_matches_the_declared_compose():
    declared = yaml.safe_load(COMPOSE_PATH.read_text(encoding='utf-8'))['services']
    assert set(VOTING_APP.services) == set(declared)
    assert set(VOTING_APP.ui_services) == {name for name, spec in declared.items() if spec.get('ports')}
    assert VOTING_APP.pipeline_text == 'vote -> redis -> worker -> db -> result'
    assert VOTING_APP.resolve_service('Postgres') == 'db' and VOTING_APP.resolve_service('nope') is None


@pytest.fixture
def other_app(tmp_path):
    compose = tmp_path / 'compose.yaml'
    compose.write_text(yaml.safe_dump({'services': {
        'api': {'image': 'api', 'ports': ['127.0.0.1::8000']},
        'cache': {'image': 'cache'},
        'queue': {'image': 'queue'},
    }}))
    return load_descriptor(
        compose, application='shop', aliases={'memcached': 'cache'}, pipeline=('api', 'queue', 'cache'),
        live_probes={'cache_runtime_state': 'cache', 'api_service_health': 'api',
                     'api_cache_connectivity': 'api'},
        unknown_hypotheses=('other_unknown',), tcp_probe='api_cache_connectivity',
        default_log_service='queue', default_probe='api_cache_connectivity')


def test_a_second_application_routes_with_its_own_names(other_app):
    assert other_app.services == ('api', 'cache', 'queue') and other_app.ui_services == ('api',)
    route = chat_agent._route
    assert route('show memcached logs', other_app) == ('get_logs', {'service': 'cache'})
    assert route('show logs', other_app) == ('get_logs', {'service': 'queue'})
    assert route('probe api ping', other_app) == ('run_probe', {'probe_name': 'api_service_health'})
    assert route('probe cache runtime state', other_app) == ('run_probe', {'probe_name': 'cache_runtime_state'})
    assert route('probe', other_app) == ('run_probe', {'probe_name': 'api_cache_connectivity'})
    assert route('why did cache crash', other_app) == ('inspect_service', {'service': 'cache'})
    # The Voting App names mean nothing to the other application.
    assert route('show redis logs', other_app) == ('get_logs', {'service': 'queue'})


@pytest.mark.parametrize('field, value, message', [
    ('pipeline', ('api', 'redis'), 'pipeline names services'),
    ('default_log_service', 'redis', 'default_log_service names services'),
    ('default_probe', 'not_a_probe', 'default_probe'),
    ('aliases', {'pg': 'db'}, 'aliases names services'),
])
def test_descriptor_refuses_names_its_compose_does_not_declare(other_app, field, value, message):
    values = {name: getattr(other_app, name) for name in AdapterDescriptor.__dataclass_fields__}
    with pytest.raises(ValueError, match=message):
        AdapterDescriptor(**{**values, field: value})


def test_console_reads_the_descriptor():
    from fastapi.testclient import TestClient
    from backend.agent.chat_agent import ChatAgent, LLMConfig
    from backend.main import create_app
    with TestClient(create_app(ChatAgent(LLMConfig()))) as client:
        body = client.get('/api/adapter').json()
    assert {k: body[k] for k in VOTING_APP.public()} == VOTING_APP.public()
    assert body['app'] == 'voting-app' and body['title'] and body['sandbox_validation'] is True
    assert body['default_probe'] in body['live_probes']


def test_no_application_name_literals_outside_the_descriptor():
    # "result" is also an everyday key name, so only the other services are guarded.
    names = {*VOTING_APP.services, *VOTING_APP.aliases} - {'result'}
    probes = set(VOTING_APP.live_probes)
    literal = re.compile(r'''(['"])([a-z_]+)\1''')
    pipeline = re.compile(r'\b(?:' + '|'.join(VOTING_APP.pipeline) + r')\s*->')
    offenders = []
    for path in GUARDED:
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            hits = {m[2] for m in literal.finditer(line)} & (names | probes)
            if hits or pipeline.search(line):
                offenders.append(f'{path.relative_to(ROOT)}:{number}: {line.strip()}')
    assert offenders == []


def test_no_application_is_named_in_the_tools_agent_or_console():
    """Which app is served comes from the registry; no guarded file names one in prose."""
    named = re.compile(r'voting[ _-]?app|flask|mysql|mariadb', re.IGNORECASE)
    offenders = [f'{path.relative_to(ROOT)}:{number}: {line.strip()}'
                 for path in GUARDED
                 for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
                 if named.search(line)]
    assert offenders == []
