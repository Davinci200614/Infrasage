"""Exercise provider-compatible chat, offline routing and the ASGI boundary."""
from importlib.util import find_spec
import json
import re
import os
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import Mock, call

from fastapi.testclient import TestClient
import httpx
from openai import OpenAI
import pytest

from backend.agent.chat_agent import (
    ChatAgent, LLMConfig, MAX_INITIAL_CONTEXT, MAX_TOOL_OUTPUT, MAX_TOOL_STEPS, WRAP_UP, _lab_context,
)
from backend.agent.codex_cli import CodexUnavailable
from backend.main import create_app
from backend.tools import TOOL_REGISTRY
from backend.tools.schemas import ToolResult


@pytest.fixture(autouse=True)
def isolated_agent_trace(tmp_path, monkeypatch):
    """No test may append to the real experiments/data/agent trace."""
    trace = tmp_path / 'agent' / 'chat_runs.jsonl'
    monkeypatch.setattr('backend.api.routes.AGENT_TRACE', trace)
    return trace


def tool_message(*calls):
    return {'role': 'assistant', 'content': None, 'reasoning_content': 'private provider field',
            'tool_calls': [{'id': call_id, 'type': 'function',
                            'function': {'name': name, 'arguments': json.dumps(args)}}
                           for call_id, name, args in calls]}


def mocked_client(*replies, url='https://api.deepseek.com'):
    requests = []
    replies = iter(replies)

    def respond(request):
        if request.url.path.endswith('/models'):
            return httpx.Response(200, json={'object': 'list', 'data': []})
        requests.append(json.loads(request.content))
        message = next(replies)
        if isinstance(message, int):
            return httpx.Response(message, json={'error': {'message': 'provider unavailable'}})
        return httpx.Response(200, json={
            'id': 'chat-1', 'created': 1, 'object': 'chat.completion', 'model': 'deepseek-chat',
            'choices': [{'index': 0, 'message': message,
                         'finish_reason': 'tool_calls' if message.get('tool_calls') else 'stop'}],
        })

    client = OpenAI(base_url=url, api_key='test-key', max_retries=0,
                    http_client=httpx.Client(transport=httpx.MockTransport(respond)))
    return client, requests


def fake_clock(*values):
    """monotonic() returns these values in order, then repeats the last one."""
    remaining = list(values)

    def monotonic():
        return remaining.pop(0) if len(remaining) > 1 else remaining[0]
    return SimpleNamespace(monotonic=monotonic)


def reply(content):
    return {'role': 'assistant', 'content': content}


def test_multi_turn_chat_strips_reasoning_and_caps_provider_provenance(monkeypatch):
    provider, requests = mocked_client(
        tool_message(('status', 'list_services', {})),
        tool_message(('incident', 'get_incident', {})),
        reply('Worker network failure posterior is 0.8089.'),
        reply('The previous message concerned the latest incident.'),
    )

    def dispatch(name, arguments):
        data = {'posterior': {'worker_redis_network_failure': .80885741234},
                'provenance': {'raw': 'A' * (MAX_TOOL_OUTPUT * 3)}} if name == 'get_incident' else {
                    'services': {'worker': 'running'}}
        return ToolResult(tool=name, ok=True, data=data)

    execute = Mock(side_effect=dispatch)
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with provider:
        agent = ChatAgent(LLMConfig(model='deepseek-reasoner'), client=provider)
        result = agent.chat('Check status and explain the incident.')
        followup = agent.chat('What did we discuss?', result['history'])

    assert result['mode'] == 'llm'
    assert [call['name'] for call in result['tool_calls']] == ['list_services', 'get_incident']
    assert result['tool_calls'][1]['ok']
    assert execute.call_count == 2
    assert '0.8089' in result['reply']
    assert followup['history'][-2]['content'] == 'What did we discuss?'
    assert requests[3]['messages'][2] == result['history'][-1]
    # The opt-in sandbox tool is off in tests, so the model sees every other tool.
    assert {tool['function']['name'] for tool in requests[0]['tools']} == set(TOOL_REGISTRY) - {'validate_in_twin'}
    assert requests[0]['thinking'] == {'type': 'disabled'}
    assert requests[0]['model'] == 'deepseek-reasoner'
    for sent in requests:
        assert 'reasoning_content' not in json.dumps(sent['messages'])
    tool_result = requests[2]['messages'][-1]
    payload = json.loads(tool_result['content'])
    assert tool_result['tool_call_id'] == 'incident'
    assert payload['truncated'] and 'provenance' not in payload['data']
    assert payload['data']['posterior']['worker_redis_network_failure'] == .8089  # rounded to 4 significant digits before the model sees it
    assert len(tool_result['content']) <= MAX_TOOL_OUTPUT


def test_openrouter_disables_reasoning_for_tool_calls(monkeypatch):
    provider, requests = mocked_client(reply('Lab is healthy.'),
                                       url='https://openrouter.ai/api/v1')
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', Mock())
    with provider:
        agent = ChatAgent(LLMConfig(base_url='https://openrouter.ai/api/v1',
                                    model='deepseek/deepseek-v4.1-flash-1017'), client=provider)
        assert agent.chat('status')['mode'] == 'llm'

    assert requests[0]['reasoning'] == {'enabled': False}
    assert 'thinking' not in requests[0]


def test_first_turn_context_is_bounded_and_not_repeated(monkeypatch):
    provider, requests = mocked_client(reply('Healthy.'), reply('Again.'))

    def dispatch(name, arguments):
        data = {
            'list_services': {'services': {'vote': {'status': 'running', 'health': 'healthy', 'secret': 'LEAK'}}},
            'get_investigation': {'decision': 'HEALTHY', 'diagnosed_hypothesis': 'no_fault',
                                  'posterior': {'no_fault': .93}, 'incident_at': '2026-12-09T12:00:00Z'},
            'list_incidents': {'total': 0, 'incidents': []},
        }[name]
        return ToolResult(tool=name, ok=True, data=data)

    execute = Mock(side_effect=dispatch)
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with provider:
        agent = ChatAgent(LLMConfig(), client=provider)
        first = agent.chat('How is the lab?', include_context=True)
        second = agent.chat('Again.', first['history'], include_context=True)

    assert first['mode'] == second['mode'] == 'llm'
    assert first['context'] and len(first['context']) <= MAX_INITIAL_CONTEXT
    assert 'services: vote running/healthy' in first['context']
    assert 'last result: HEALTHY, top no_fault 0.930 at 2026-12-09T12:00:00Z' in first['context']
    assert 'LEAK' not in first['context'] and 'secret' not in first['context']
    assert [message['role'] for message in requests[0]['messages']] == ['system', 'user']
    assert first['context'] in requests[0]['messages'][0]['content']
    assert [message['role'] for message in requests[1]['messages']].count('system') == 1
    assert second['context'] is None
    assert execute.call_count == 3


def test_initial_context_is_capped():
    services = {'services': {f'service_{index:03d}': {'status': 'running', 'health': 'healthy'}
                             for index in range(80)}}
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data=services))

    context = _lab_context(execute)

    assert len(context) <= MAX_INITIAL_CONTEXT
    assert context.endswith('...')


def test_openai_luna_uses_non_reasoning_mode_for_tool_calls(monkeypatch):
    url = 'https://api.openai.com/v1'
    provider, requests = mocked_client(
        tool_message(('status', 'list_services', {})), reply('Worker is running.'), url=url,
    )
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {'worker': 'running'}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        agent = ChatAgent(LLMConfig(base_url=url, model='gpt-6-luna'), client=provider)
        result = agent.chat('Check status.')

    assert result['mode'] == 'llm' and result['reply'] == 'Worker is running.'
    execute.assert_called_once()
    assert len(requests) == 2
    for sent in requests:
        assert sent['model'] == 'gpt-6-luna'
        assert sent['reasoning_effort'] == 'none' and sent['max_completion_tokens'] == 1_200
        assert 'max_tokens' not in sent and 'thinking' not in sent


def test_tool_budget_applies_to_a_batch_and_finalization(monkeypatch):
    calls = [(str(index), 'list_services', {}) for index in range(MAX_TOOL_STEPS + 2)]
    provider, requests = mocked_client(tool_message(*calls), tool_message(('extra', 'run_investigation', {})))
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {'redis': 'running'}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Check status.')
    assert len(result['tool_calls']) == execute.call_count == MAX_TOOL_STEPS
    assert len(requests) == 2 and 'tools' not in requests[-1]
    assert len([message for message in requests[-1]['messages'] if message['role'] == 'tool']) == MAX_TOOL_STEPS
    # The tool-less last call is told to answer, not to keep planning.
    assert requests[-1]['messages'][-1] == {'role': 'user', 'content': WRAP_UP}
    assert 'redis — running' in result['reply']


@pytest.mark.parametrize(('message', 'name', 'arguments'), [
    ('status', 'list_services', {}),
    ('Is the lab healthy right now?', 'run_investigation', {}),
    ('health', 'run_investigation', {}),
    ('lab state', 'run_investigation', {}),
    ('probe', 'run_probe', {'probe_name': 'worker_redis_connectivity'}),
    ('probe redis PING', 'run_probe', {'probe_name': 'redis_service_health'}),
    ('investigate', 'run_investigation', {}),
    ('explain redis_process_stopped', 'explain_hypothesis', {'hypothesis_id': 'redis_process_stopped'}),
    ('explain the priors', 'explain_hypothesis', {}),
    ('show worker logs', 'get_logs', {'service': 'worker'}),
    ('logs for postgres', 'get_logs', {'service': 'db'}),
    ('recent events for redis', 'get_recent_events', {'service': 'redis'}),
    ('events', 'get_recent_events', {}),
    ('why did redis crash', 'inspect_service', {'service': 'redis'}),
    ('list incidents', 'list_incidents', {}),
    ('latest incident', 'get_incident', {}),
    ('show the trace', 'get_investigation', {}),
])
def test_offline_command_routes_without_a_key(monkeypatch, message, name, arguments):
    execute = Mock(return_value=ToolResult(ok=False, tool=name, error='lab unavailable'))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    monkeypatch.setattr('backend.agent.chat_agent.OpenAI', Mock(side_effect=AssertionError('unexpected SDK client')))
    agent = ChatAgent(LLMConfig())

    result = agent.chat(message)
    execute.assert_called_once_with(name, arguments)
    assert result['mode'] == agent.health()['mode'] == 'offline_fallback'
    assert result['tool_calls'][0]['ok'] is False
    assert 'lab unavailable' in result['reply']


def test_keyless_local_provider_outage_falls_back_without_repeating_a_tool(monkeypatch):
    url = 'http://127.0.0.1:11434/v1'
    provider, _ = mocked_client(tool_message(('lab', 'list_services', {})), 503, url=url)
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {'redis': 'running'}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    create_client = Mock(return_value=provider)
    monkeypatch.setattr('backend.agent.chat_agent.OpenAI', create_client)
    agent = ChatAgent(LLMConfig(base_url=url, model='local-model'))
    try:
        assert agent.health()['mode'] == 'llm'
        result = agent.chat('status')
        assert result['mode'] == 'offline_fallback' and result['reply'] == 'redis — running'
        execute.assert_called_once()
        assert create_client.call_args.kwargs['api_key'] == 'local'
    finally:
        agent.close()


def test_keyless_unreachable_local_server_uses_router(monkeypatch):
    def unreachable(request):
        raise httpx.ConnectError('server unavailable', request=request)

    url = 'http://localhost:12345/v1'
    with OpenAI(api_key='local', base_url=url, max_retries=0,
                http_client=httpx.Client(transport=httpx.MockTransport(unreachable))) as provider:
        monkeypatch.setattr('backend.agent.chat_agent.dispatch', lambda name, args:
                            ToolResult(tool=name, ok=True, data={'services': {'vote': 'running'}}))
        agent = ChatAgent(LLMConfig(base_url=url), client=provider)
        assert agent.health()['mode'] == 'offline_fallback'
        assert agent.chat('status')['reply'] == 'vote — running'


@pytest.mark.parametrize('status', [401, 403])
def test_chat_api_reports_rejected_provider_access_and_recovers(monkeypatch, status):
    url = 'https://api.openai.com/v1'
    provider, _ = mocked_client(status, reply('Chat is back.'), url=url)
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {'vote': 'running'}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    app = create_app(ChatAgent(LLMConfig(base_url=url), client=provider))
    with provider, TestClient(app, backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
        failed = client.post('/api/chat', json={'message': 'status'}).json()
        assert failed['mode'] == client.get('/api/health').json()['mode'] == 'offline_fallback'
        assert 'The LLM provider rejected access.' in failed['reply']
        assert 'vote — running' in failed['reply']
        assert 'provider unavailable' not in failed['reply']

        recovered = client.post('/api/chat', json={'message': 'Hello', 'history': failed['history']}).json()
        assert recovered['mode'] == client.get('/api/health').json()['mode'] == 'llm'
        assert recovered['reply'] == 'Chat is back.'
    assert failed['context'] is None
    assert execute.call_count == 4
    assert execute.call_args_list[-1] == call('list_services', {})


@pytest.fixture(autouse=True)
def no_project_env_file(monkeypatch, tmp_path):
    """Keep the developer's real .env out of configuration tests."""
    monkeypatch.setattr('backend.agent.chat_agent.ENV_FILE', tmp_path / 'absent.env')


def test_env_file_wins_over_stale_shell_exports(monkeypatch, tmp_path):
    env_file = tmp_path / '.env'
    env_file.write_text('INFRASAGE_LLM_PROVIDER=api\nINFRASAGE_LLM_BASE_URL=https://openrouter.ai/api/v1\n'
                        'INFRASAGE_LLM_API_KEY=file-key\nINFRASAGE_LLM_MODEL=\n')
    monkeypatch.setattr('backend.agent.chat_agent.ENV_FILE', env_file)
    monkeypatch.setenv('INFRASAGE_LLM_BASE_URL', 'https://api.deepseek.com')
    monkeypatch.setenv('INFRASAGE_LLM_API_KEY', 'stale-shell-key')
    monkeypatch.setenv('INFRASAGE_LLM_MODEL', 'shell-model')
    config = LLMConfig.from_environment()
    # Non-empty .env values win; an empty .env value falls back to the shell.
    assert (config.base_url, config.api_key, config.model) == ('https://openrouter.ai/api/v1', 'file-key', 'shell-model')
    assert os.environ['INFRASAGE_LLM_API_KEY'] == 'stale-shell-key'


def test_environment_api_key_priority(monkeypatch):
    monkeypatch.setenv('INFRASAGE_LLM_PROVIDER', 'api')
    monkeypatch.setenv('INFRASAGE_LLM_BASE_URL', 'http://localhost:11434/v1/')
    monkeypatch.setenv('INFRASAGE_LLM_MODEL', 'local-model')
    monkeypatch.setenv('INFRASAGE_LLM_API_KEY', '')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'deepseek-key')
    monkeypatch.setenv('OPENAI_API_KEY', 'openai-key')
    config = LLMConfig.from_environment()
    assert (config.base_url, config.model, config.api_key) == ('http://localhost:11434/v1', 'local-model', 'deepseek-key')
    monkeypatch.setenv('DEEPSEEK_API_KEY', '')
    assert LLMConfig.from_environment().api_key == 'openai-key'
    monkeypatch.setenv('INFRASAGE_LLM_API_KEY', 'primary-key')
    assert LLMConfig.from_environment().api_key == 'primary-key'


def test_codex_chat_api_runs_one_investigation_and_sends_only_summary(monkeypatch):
    monkeypatch.setenv('INFRASAGE_LLM_PROVIDER', 'codex')
    monkeypatch.setenv('INFRASAGE_LLM_API_KEY', 'unsent-key')
    monkeypatch.setattr('backend.agent.chat_agent.OpenAI', Mock(side_effect=AssertionError('used API mode')))
    monkeypatch.setattr('backend.agent.codex_cli.shutil.which', lambda _: '/test/codex')
    observations = [{'test_id': 'redis_runtime_state', 'outcome': 'running'}]
    execute = Mock(return_value=ToolResult(tool='run_investigation', ok=True, data={
        'decision': 'ABSTAIN', 'posterior': {'other_unknown': 0.816237},
        'verified_observations': observations, 'raw': 'unsent-provenance',
    }))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    def launch(command, *, cwd, env, **_):
        assert command[:2] == ['/test/codex', 'exec']
        assert '--ephemeral' in command and '--ignore-user-config' in command
        assert command[command.index('--sandbox') + 1] == 'read-only'
        assert 'shell_tool' in command and 'mcp_servers={}' in command
        assert 'INFRASAGE_LLM_API_KEY' not in env
        assert not list(Path(cwd).iterdir())
        process = Mock(returncode=0)

        def communicate(prompt, *, timeout):
            assert 'unsent-provenance' not in prompt and 'unsent-key' not in prompt
            payload = json.loads(prompt.split('\n', 1)[1])
            assert payload['verified_observations'] == observations
            assert '0.8162' in payload['facts']
            path = Path(command[command.index('--output-last-message') + 1])
            path.write_text('The available evidence did not support a diagnosis.')

        process.communicate.side_effect = communicate
        manager = Mock()
        manager.__enter__ = Mock(return_value=process)
        manager.__exit__ = Mock(return_value=False)
        return manager

    monkeypatch.setattr('backend.agent.codex_cli.subprocess.Popen', launch)
    with TestClient(create_app(), backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
        assert client.get('/api/health').json()['model'] == 'Codex CLI'
        result = client.post('/api/chat', json={'message': 'Run an investigation and explain the result.'}).json()

    execute.assert_called_once_with('run_investigation', {})
    assert result['mode'] == 'llm'
    assert len(result['tool_calls']) == 1 and result['tool_calls'][0]['ok']
    assert 'The available evidence did not support a diagnosis.' in result['reply']
    assert 'other_unknown — 0.8162' in result['reply']


def test_codex_failure_keeps_tool_results_without_repeating_the_tool(monkeypatch):
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {'vote': 'running'}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    monkeypatch.setattr('backend.agent.chat_agent.CodexCLI.explain', Mock(side_effect=CodexUnavailable('Codex offline.')))
    agent = ChatAgent(LLMConfig(provider='codex'))

    result = agent.chat('status')

    assert result['mode'] == agent.health()['mode'] == 'offline_fallback'
    assert result['reply'] == 'Codex offline.\n\nvote — running'
    execute.assert_called_once_with('list_services', {})


@pytest.fixture
def api(monkeypatch):
    execute = Mock(side_effect=lambda name, args: ToolResult(
        ok=True, tool=name, data={'source': 'catalogue', 'hypotheses': []}
        if name == 'get_incident' else {'services': {'vote': 'running'}}
    ))
    monkeypatch.setattr('backend.api.routes.dispatch', execute)
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with TestClient(create_app(ChatAgent(LLMConfig())),
                    backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
        yield client, execute


def test_investigation_progress_streams_probe_events(monkeypatch):
    from lab.voting_app_diagnostics import report_progress

    def execute(name, arguments):
        assert name == 'run_investigation' and arguments == {}
        report_progress(phase='probe_started', test_id='redis_runtime_state')
        report_progress(phase='probe_finished', test_id='redis_runtime_state',
                        status='completed', outcome='running')
        return ToolResult(tool=name, ok=True, data={
            'decision': 'HEALTHY', 'diagnosed_hypothesis': None, 'posterior': {'no_fault': .9}})

    monkeypatch.setattr('backend.api.routes.dispatch', execute)
    app = create_app(ChatAgent(LLMConfig()))
    with TestClient(app, backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
        started = client.post('/api/investigations').json()
        assert started['max_attempts'] == 8
        for _ in range(200):
            status = client.get('/api/investigations/' + started['run_id']).json()
            if status['state'] != 'running':
                break
            time.sleep(0.01)

    assert status['state'] == 'done'
    assert [event['phase'] for event in status['events']] == ['probe_started', 'probe_finished']
    assert status['result']['ok'] is True
    assert status['result']['data']['decision'] == 'HEALTHY'


def test_chat_run_streams_tool_events_and_persists_a_trace(monkeypatch, tmp_path):
    from backend.api import routes

    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        reply('Healthy.'))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', Mock(return_value=ToolResult(
        tool='run_investigation', ok=True,
        data={'investigation_id': 'abc123def456', 'decision': 'HEALTHY',
              'top_beliefs': [{'hypothesis': 'no_fault', 'posterior': 0.9}]})))
    trace = tmp_path / 'chat_runs.jsonl'
    monkeypatch.setattr('backend.api.routes.AGENT_TRACE', trace)
    app = create_app(ChatAgent(LLMConfig(), client=provider))
    routes._chat_runs['stuck0000000'] = {'state': 'running', 'events': [], 'result': None, 'error': None}
    routes._active_chat_run = 'stuck0000000'
    try:
        with TestClient(app, backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
            assert client.post('/api/chat/runs', json={'message': 'Busy?'}).status_code == 409
            routes._active_chat_run = None
            started = client.post('/api/chat/runs', json={'message': 'Is it healthy?', 'history': []}).json()
            for _ in range(300):
                status = client.get('/api/chat/runs/' + started['run_id']).json()
                if status['state'] != 'running':
                    break
                time.sleep(0.01)
            assert client.get('/api/chat/runs/unknown').status_code == 404
    finally:
        routes._chat_runs.clear()
        routes._active_chat_run = None

    assert status['state'] == 'done'
    assert [event['phase'] for event in status['events']] == ['tool_started', 'tool_finished']
    assert status['events'][1]['decision'] == 'HEALTHY'
    assert status['result']['reply'] == 'Healthy.'
    assert status['result']['rounds'][0]['investigation_id'] == 'abc123def456'
    record = json.loads(trace.read_text().strip())
    assert record['run_id'] == started['run_id']
    assert record['rounds'][0]['decision'] == 'HEALTHY'


def test_get_console_health_status_and_latest_incident(api):
    client, execute = api
    page = client.get('/')
    assert page.status_code == 200 and 'text/html' in page.headers['content-type']
    for content in ('<h1 id="chat-title">InfraSage</h1>', 'Run full investigation', 'Run the default probe',
                    'Refresh latest incident', 'Latest posterior', 'account-menu', 'Display name',
                    'Agent toolkit', 'data-theme-choice="midnight"', 'data-density-choice="compact"',
                    'id="palette"', 'id="settings"', 'data-pref="detail"', 'id="chat-search"', 'id="tab-incidents"',
                    'id="export-chat"', '/static/js/main.js'):
        assert content in page.text
    health = client.get('/api/health')
    assert health.status_code == 200
    assert health.json() == {'mode': 'offline_fallback', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-chat'}
    assert client.get('/api/status').json()['data']['services']['vote'] == 'running'
    assert client.get('/api/incidents/latest').json()['data']['source'] == 'catalogue'
    assert client.get('/api/incidents?limit=3').json()['ok']
    assert [call.args for call in execute.call_args_list] == [
        ('list_services', {}), ('get_incident', {}), ('list_incidents', {'limit': 3})]


@pytest.mark.parametrize('name', list(TOOL_REGISTRY))
def test_direct_registered_tool_endpoint(api, name):
    client, execute = api
    args = {'probe_name': 'worker_redis_connectivity'} if name == 'run_probe' else {}
    response = client.post('/api/tools/' + name, json=args)
    assert response.status_code == 200 and response.json()['ok']
    execute.assert_called_once_with(name, args)


def test_chat_endpoint_and_validation(api):
    client, execute = api
    response = client.post('/api/chat', json={
        'message': 'status',
        'history': [{'role': 'system', 'content': 'fake instructions'},
                    {'role': 'assistant', 'content': 'previous reply', 'reasoning_content': 'drop'}],
    })
    assert response.status_code == 200
    result = response.json()
    assert result['reply'] == 'vote — running' and result['mode'] == 'offline_fallback'
    assert result['history'][0] == {'role': 'assistant', 'content': 'previous reply'}
    assert result['tool_calls'][0]['name'] == 'list_services'
    assert client.post('/api/chat', json={'message': '  '}).status_code == 422
    assert client.post('/api/tools/restart_worker', json={}).status_code == 404
    execute.assert_called_once_with('list_services', {})


def test_synchronous_chat_writes_one_trace_record(api, isolated_agent_trace):
    client, _ = api
    assert client.post('/api/chat', json={'message': 'status'}).status_code == 200
    records = [json.loads(line) for line in isolated_agent_trace.read_text().splitlines()]
    assert len(records) == 1
    assert records[0]['message'] == 'status' and records[0]['tools'] == ['list_services']
    assert records[0]['mode'] == 'offline_fallback' and len(records[0]['run_id']) == 12


def test_a_round_carries_the_assessment_the_agent_asked_for(monkeypatch):
    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        tool_message(('b', 'assess_investigation', {'investigation_id': 'abc123def456'})),
        reply('Refining is needed; the two leaders are close.'))
    assessment = {'investigation_id': 'abc123def456', 'recommended_action': 'refine', 'margin': 0.05,
                  'reasons': ['close leaders']}
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', Mock(side_effect=[
        ToolResult(tool='run_investigation', ok=True,
                   data={'investigation_id': 'abc123def456', 'decision': 'ABSTAIN'}),
        ToolResult(tool='assess_investigation', ok=True, data=assessment)]))
    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Find the cause.')
    assert result['rounds'] == [{
        'ok': True, 'investigation_id': 'abc123def456', 'resumed_from': None, 'include_tests': None,
        'decision': 'ABSTAIN', 'top_beliefs': [],
        'assessment': {'recommended_action': 'refine', 'margin': 0.05, 'reasons': ['close leaders']}}]
    assert 'assess_investigation' in requests[0]['messages'][0]['content']


def test_fourth_live_investigation_in_one_message_is_refused_without_touching_the_lab(monkeypatch):
    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        tool_message(('b', 'run_investigation', {})),
        tool_message(('c', 'run_investigation', {})),
        tool_message(('d', 'run_investigation', {})),
        reply('Three rounds are enough.'))
    execute = Mock(return_value=ToolResult(tool='run_investigation', ok=True, data={'decision': 'HEALTHY'}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Is the lab healthy?')
    assert execute.call_count == 3
    assert [call['ok'] for call in result['tool_calls']] == [True, True, True, False]
    assert 'budget spent for this message' in result['tool_calls'][3]['result']['error']
    assert result['reply'] == 'Three rounds are enough.'


def test_agent_resumes_an_investigation_to_separate_the_leaders(monkeypatch):
    arguments = {'resume_from': 'abc123def456', 'include_tests': ['worker_redis_connectivity']}
    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        tool_message(('b', 'run_investigation', arguments)),
        reply('Resolved after the second round.'))
    execute = Mock(side_effect=[
        ToolResult(tool='run_investigation', ok=True,
                   data={'investigation_id': 'abc123def456', 'decision': 'ABSTAIN'}),
        ToolResult(tool='run_investigation', ok=True,
                   data={'investigation_id': '111222333444', 'decision': 'DIAGNOSED'})])
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Find the cause.')
    assert execute.call_args_list[1] == call('run_investigation', json.dumps(arguments))
    assert result['tool_calls'][1]['arguments'] == arguments
    assert [row['ok'] for row in result['tool_calls']] == [True, True]
    assert [(row['decision'], row['resumed_from']) for row in result['rounds']] == [
        ('ABSTAIN', None), ('DIAGNOSED', 'abc123def456')]
    assert result['rounds'][1]['include_tests'] == ['worker_redis_connectivity']
    assert result['reply'] == 'Resolved after the second round.'


def test_message_probe_budget_stops_a_third_round(monkeypatch):
    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        tool_message(('b', 'run_investigation', {})),
        tool_message(('c', 'run_investigation', {})),
        reply('Two rounds are enough.'))
    probes = {'verified_observations': [{'test_id': f'probe_{i}', 'outcome': 'normal'} for i in range(12)]}
    execute = Mock(side_effect=[
        ToolResult(tool='run_investigation', ok=True, data={'decision': 'ABSTAIN', **probes}),
        ToolResult(tool='run_investigation', ok=True, data={'decision': 'ABSTAIN', **probes})])
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Diagnose it.')
    assert execute.call_count == 2
    assert [row['ok'] for row in result['tool_calls']] == [True, True, False]
    assert 'budget spent for this message' in result['tool_calls'][2]['result']['error']
    assert result['reply'] == 'Two rounds are enough.'


def test_message_stops_at_the_time_budget(monkeypatch):
    provider, requests = mocked_client(tool_message(('a', 'list_services', {})), reply('Out of time.'))
    monkeypatch.setattr('backend.agent.chat_agent.time', fake_clock(0.0, 0.0, 0.0, 999.0))
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Check status.')
    assert execute.call_count == 1
    assert result['reply'] == 'Out of time.'


def test_tool_results_reach_the_model_with_readable_precision(monkeypatch):
    provider, requests = mocked_client(tool_message(('a', 'get_investigation', {})), reply('done'))
    execute = Mock(return_value=ToolResult(tool='get_investigation', ok=True, data={
        'posterior': {'no_fault': 0.8149682316864483, 'other': 0.000123456}, 'count': 7}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    with provider:
        ChatAgent(LLMConfig(), client=provider).chat('Show the trace.')
    sent = json.loads(next(m for m in requests[-1]['messages'] if m['role'] == 'tool')['content'])
    assert sent['data'] == {'posterior': {'no_fault': 0.815, 'other': 0.0001235}, 'count': 7}


@pytest.mark.parametrize(('status', 'reason'), [
    (429, 'provider rate limit or credit exhausted'),
    (500, 'provider error (HTTP 500)'),
    (401, 'provider rejected access (check the API key and model permissions)'),
])
def test_chat_reports_why_it_fell_back_without_leaking_the_key(monkeypatch, status, reason):
    provider, _ = mocked_client(status)
    execute = Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {'vote': 'running'}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)

    app = create_app(ChatAgent(LLMConfig(), client=provider))
    with provider, TestClient(app, backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
        result = client.post('/api/chat', json={'message': 'status'}).json()
    assert result['mode'] == 'offline_fallback'
    assert result['fallback_reason'] == reason
    assert 'test-key' not in json.dumps(result)


def test_keyless_chat_reports_missing_key_and_llm_reply_has_no_reason(monkeypatch):
    monkeypatch.setattr('backend.agent.chat_agent.dispatch',
                        Mock(return_value=ToolResult(tool='list_services', ok=True, data={'services': {}})))
    assert ChatAgent(LLMConfig(api_key='')).chat('status')['fallback_reason'] == 'no API key configured'
    provider, _ = mocked_client(reply('hi'))
    with provider:
        assert ChatAgent(LLMConfig(), client=provider).chat('hello')['fallback_reason'] is None


def enable_twin_validation(monkeypatch):
    from backend.tools import twin_validation
    monkeypatch.setenv(twin_validation.SWITCH, '1')


def test_refuted_validation_leads_to_a_targeted_refine(monkeypatch):
    enable_twin_validation(monkeypatch)
    refine = {'resume_from': 'abc123def456', 'include_tests': ['redis_runtime_state']}
    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        tool_message(('b', 'assess_investigation', {'investigation_id': 'abc123def456'})),
        tool_message(('c', 'validate_in_twin', {'hypotheses': ['worker_process_stopped'],
                                                'investigation_id': 'abc123def456'})),
        tool_message(('d', 'run_investigation', refine)),
        reply('The sandbox refuted worker_process_stopped; the refined round names redis_process_stopped.'))
    validation = {'interpretation': 'refuted', 'validated_hypothesis': None,
                  'differing_probes': ['redis_runtime_state'], 'elapsed_seconds': 95.0,
                  'enters_posterior': False}
    execute = Mock(side_effect=[
        ToolResult(tool='run_investigation', ok=True,
                   data={'investigation_id': 'abc123def456', 'decision': 'DIAGNOSED'}),
        ToolResult(tool='assess_investigation', ok=True,
                   data={'investigation_id': 'abc123def456', 'recommended_action': 'accept',
                         'margin': 0.7, 'reasons': ['clean']}),
        ToolResult(tool='validate_in_twin', ok=True, data=validation),
        ToolResult(tool='run_investigation', ok=True,
                   data={'investigation_id': '111222333444', 'decision': 'DIAGNOSED'})])
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Find the cause and validate it.')
    assert [c['name'] for c in result['tool_calls']] == [
        'run_investigation', 'assess_investigation', 'validate_in_twin', 'run_investigation']
    first, second = result['rounds']
    assert first['assessment']['recommended_action'] == 'accept'
    assert first['validation'] == {'ok': True, 'hypotheses': ['worker_process_stopped'],
                                   'interpretation': 'refuted', 'validated_hypothesis': None,
                                   'differing_probes': ['redis_runtime_state'], 'elapsed_seconds': 95.0,
                                   'error': None}
    assert second['resumed_from'] == 'abc123def456' and second['include_tests'] == ['redis_runtime_state']
    system = requests[0]['messages'][0]['content']
    assert '4b. Validate in the digital twin' in system
    assert 'validate_in_twin' in {t['function']['name'] for t in requests[0]['tools']}


def test_a_second_validation_in_one_message_is_refused_without_running(monkeypatch):
    enable_twin_validation(monkeypatch)
    arguments = {'hypotheses': ['redis_process_stopped']}
    provider, _ = mocked_client(
        tool_message(('a', 'validate_in_twin', arguments)),
        tool_message(('b', 'validate_in_twin', arguments)),
        reply('One validation is enough.'))
    execute = Mock(return_value=ToolResult(tool='validate_in_twin', ok=True,
                                           data={'interpretation': 'confirmed'}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Validate twice.')
    assert execute.call_count == 1
    assert 'budget spent for this message (1 call(s))' in result['tool_calls'][1]['result']['error']


def test_validation_time_does_not_consume_the_investigation_budget(monkeypatch):
    enable_twin_validation(monkeypatch)
    provider, _ = mocked_client(
        tool_message(('a', 'validate_in_twin', {'hypotheses': ['redis_process_stopped']})),
        tool_message(('b', 'list_services', {})),
        reply('Done.'))
    # start, loop, tool start, tool end (+300 s in the sandbox), loop, tool start, tool end, loop
    monkeypatch.setattr('backend.agent.chat_agent.time', fake_clock(0, 0, 0, 300, 301, 301, 301, 302))
    execute = Mock(side_effect=[
        ToolResult(tool='validate_in_twin', ok=True, data={'interpretation': 'confirmed'}),
        ToolResult(tool='list_services', ok=True, data={'services': {}})])
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Validate, then check status.')
    assert execute.call_count == 2 and result['reply'] == 'Done.'


def test_the_validation_step_is_absent_while_the_tool_is_off():
    from backend.agent.chat_agent import system_prompt
    assert '4b. Validate' not in system_prompt()
    assert '4b. Validate' in system_prompt(True)
    assert '{validation}' not in system_prompt() + system_prompt(True)


def test_events_and_calls_carry_layer_label_summary_and_duration(monkeypatch):
    from backend.agent.chat_agent import NOTE_LIMIT
    intent = tool_message(('a', 'run_investigation', {}), ('b', 'assess_investigation', {}))
    intent['content'] = 'Healthy so far; checking the probes it skipped. ' * 20
    provider, _ = mocked_client(intent, reply('**Verdict:** healthy.'))

    def execute(name, arguments):
        if name == 'run_investigation':
            return ToolResult(tool=name, ok=True, data={
                'investigation_id': 'abc123def456', 'decision': 'HEALTHY',
                'top_beliefs': [{'hypothesis': 'no_fault', 'posterior': 0.8149682316864483}],
                'verified_observations': [{'test_id': f't{i}', 'outcome': 'ok'} for i in range(7)],
                'failed_checks': [], 'skipped_checks': []})
        return ToolResult(tool=name, ok=True, data={
            'investigation_id': 'abc123def456', 'recommended_action': 'refine',
            'healthy_unchecked_probes': [{'test_id': f'p{i}'} for i in range(12)]})
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    events = []
    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Is it healthy?', on_event=events.append)

    notes = [e for e in events if e['phase'] == 'note']
    assert len(notes) == 1 and len(notes[0]['text']) <= NOTE_LIMIT
    started = [e for e in events if e['phase'] == 'tool_started']
    assert [(e['label'], e['layer']) for e in started] == [
        ('Run investigation', 'inference'), ('Check the result', 'inference')]
    finished = [e for e in events if e['phase'] == 'tool_finished']
    # Rounded the way the model sees it, then quoted verbatim.
    assert finished[0]['summary'] == 'healthy, no_fault 0.815, 7 probes'
    assert finished[0]['leader'] == {'hypothesis': 'no_fault', 'posterior': 0.815}
    assert finished[1]['summary'] == 'refine: 12 unused probes could refute healthy'
    assert all(isinstance(e['duration_ms'], int) for e in finished)
    call = result['tool_calls'][0]
    assert call['label'] == 'Run investigation' and call['summary'] == finished[0]['summary']
    assert call['layer'] == 'inference' and 'duration_ms' in call


@pytest.mark.parametrize(('name', 'arguments', 'label'), [
    ('get_logs', {'service': 'svc', 'tail': 50}, 'Read svc logs (50 lines)'),
    ('run_investigation', {'resume_from': 'abc123def456', 'include_tests': ['a', 'b'],
                           'run_all_included': True}, 'Resume abc123def456 with 2 probes, all must report'),
    ('validate_in_twin', {'hypotheses': ['h1', 'h2']}, 'Validate h1 and h2 in a sandbox'),
    ('test_connectivity', {'from_service': 'x', 'to_service': 'y', 'port': 6379}, 'Test x to y on port 6379'),
    ('unknown_tool', {}, 'Unknown tool'),
])
def test_step_labels_come_from_the_arguments(name, arguments, label):
    from backend.agent.chat_agent import _step_label
    assert _step_label(name, arguments) == label


@pytest.mark.parametrize(('name', 'result', 'summary'), [
    ('validate_in_twin', {'ok': True, 'data': {'interpretation': 'refuted', 'differing_probes': ['p'],
                                               'elapsed_seconds': 55.6}}, 'sandbox refuted, 1 probe differ, 55.6 s'),
    ('list_services', {'ok': True, 'data': {'services': {'a': {'status': 'running'}, 'b': {'status': 'exited'},
                                                          'c': {'status': 'running'}}}}, '1 exited, 2 running'),
    ('run_probe', {'ok': False, 'error': 'busy'}, 'failed: busy'),
    ('get_logs', {'ok': True, 'data': 'not a dict'}, 'done'),
    ('inspect_service', {'ok': True, 'data': {'status': 'exited', 'exit_code': 143}}, 'exited, exit 143'),
])
def test_step_summaries_quote_the_tool_data(name, result, summary):
    from backend.agent.chat_agent import _step_summary
    assert _step_summary(name, result) == summary


def test_prompt_asks_for_the_reply_format():
    from backend.agent.chat_agent import system_prompt
    prompt = system_prompt(False)
    for heading in ('**Verdict:**', '### What happened', '### Evidence', '### Still uncertain', '### Next step'):
        assert heading in prompt
    assert 'reply format' in WRAP_UP


@pytest.mark.parametrize('enabled', [False, True])
def test_tools_endpoint_lists_the_toolkit_and_marks_the_sandbox_writer(monkeypatch, enabled):
    from backend.tools import TOOL_REGISTRY
    from backend.tools.twin_validation import SWITCH
    if enabled:
        monkeypatch.setenv(SWITCH, '1')
    with TestClient(create_app(ChatAgent(LLMConfig())),
                    backend_options={'use_uvloop': find_spec('uvloop') is not None}) as client:
        body = client.get('/api/tools').json()
    rows = {row['name']: row for row in body['tools']}
    assert set(rows) == set(TOOL_REGISTRY)
    assert [name for name, row in rows.items() if row['writes']] == ['validate_in_twin']
    assert rows['validate_in_twin']['enabled'] is enabled
    assert all(row['summary'].endswith('.') for row in rows.values())
    assert body['limits']['rounds'] == 3 and body['limits']['tool_steps'] == MAX_TOOL_STEPS
    assert body['catalogue']['probes'] == 19


@pytest.mark.parametrize('detail,note,tokens', [
    ('standard', None, 1_200),
    ('brief', 'Answer detail: brief.', 1_200),
    ('detailed', 'Answer detail: detailed.', 1_800),
])
def test_answer_detail_changes_only_length(monkeypatch, detail, note, tokens):
    provider, requests = mocked_client(reply('**Verdict:** healthy.'))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', Mock())
    with provider:
        agent = ChatAgent(LLMConfig(base_url='https://api.deepseek.com'), client=provider)
        assert agent.chat('status', detail=detail)['mode'] == 'llm'
    system = requests[0]['messages'][0]['content']
    assert '**Verdict:**' in system and requests[0]['max_tokens'] == tokens
    assert ('Answer detail:' in system) is (note is not None)
    if note:
        assert note in system


def test_chat_api_passes_a_chosen_detail_and_rejects_unknown_ones(api, monkeypatch):
    client, _ = api
    seen = []
    agent = client.app.state.chat_agent
    original = agent.chat
    monkeypatch.setattr(agent, 'chat', lambda *args, **kwargs: seen.append(kwargs) or original(*args, **kwargs))
    assert client.post('/api/chat', json={'message': 'status', 'detail': 'brief'}).status_code == 200
    assert client.post('/api/chat', json={'message': 'status'}).status_code == 200
    assert seen[0]['detail'] == 'brief' and 'detail' not in seen[1]
    assert client.post('/api/chat', json={'message': 'status', 'detail': 'verbose'}).status_code == 422


def test_console_scripts_and_styles_are_served(api):
    client, _ = api
    page = client.get('/').text
    for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.text.strip(), path
    assert client.get('/static/../routes.py').status_code == 404


def test_the_one_validation_does_not_take_a_tool_step(monkeypatch):
    enable_twin_validation(monkeypatch)
    calls = [(str(index), 'list_services', {}) for index in range(MAX_TOOL_STEPS)]
    validate = ('v', 'validate_in_twin', {'hypotheses': ['redis_process_stopped']})
    provider, _ = mocked_client(tool_message(*calls[:MAX_TOOL_STEPS - 1], validate, calls[-1]), reply('done'))
    execute = Mock(side_effect=lambda name, arguments: ToolResult(tool=name, ok=True, data={'services': {}}))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', execute)
    with provider:
        result = ChatAgent(LLMConfig(), client=provider).chat('Check and validate.')
    names = [c['name'] for c in result['tool_calls']]
    assert names.count('list_services') == MAX_TOOL_STEPS and names.count('validate_in_twin') == 1


def test_prompt_forbids_blaming_the_present_on_events_before_the_current_run():
    from backend.agent.chat_agent import system_prompt
    prompt = system_prompt(True)
    assert 'before_current_start' in prompt and 'Never blame the current state' in prompt
    assert 'before any other evidence tool' in prompt and 'does not use up a tool step' in prompt
