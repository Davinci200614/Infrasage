"""Offline checks for the agent evaluation harness: fixtures, replay, scoring and a scripted LLM run."""
from backend.agent.chat_agent import ChatAgent, LLMConfig
from backend.agent.evaluation import ReplayDispatch, load_scenarios, run_scenario, score
from backend.tools.registry import TOOL_REGISTRY
from scripts import eval_agent
from tests.test_chat_agent_and_api import mocked_client, reply, tool_message

SCENARIOS = {scenario['name']: scenario for scenario in load_scenarios()}


def test_fixtures_cover_the_lab_scenarios_and_use_valid_calls():
    from lab.voting_app import SCENARIOS as LAB_SCENARIOS
    assert set(SCENARIOS) == set(LAB_SCENARIOS)
    for name, scenario in SCENARIOS.items():
        investigation = next(r['result']['data'] for r in scenario['responses'] if r['tool'] == 'run_investigation')
        truth = LAB_SCENARIOS[name]['catalogue_hypothesis']
        assert investigation['decision'] in ('HEALTHY', 'DIAGNOSED', 'ABSTAIN')
        if scenario.get('known_model_gap'):
            # A measured miss stays a miss: the fixture must not pretend the model finds it.
            assert truth in scenario['known_model_gap']
            assert investigation['top_beliefs'][0]['hypothesis'] != truth
        else:
            # Each fixture's verdict leads with the scenario's ground truth, as the calibrated model does.
            assert investigation['top_beliefs'][0]['hypothesis'] == truth
            assert (investigation['decision'] == 'HEALTHY') == (truth == 'no_fault')
        assert scenario['expect']['all_of']
        for response in scenario['responses']:
            spec = TOOL_REGISTRY[response['tool']]
            if response.get('match'):
                spec.args_model.model_validate({**response['match']} if response['tool'] != 'test_connectivity'
                                               else {'port': 6379, **response['match']})


def test_replay_serves_matches_and_flags_invalid_calls():
    replay = ReplayDispatch(SCENARIOS['redis_stopped'])
    worker = replay('inspect_service', '{"service": "worker"}')
    assert worker.ok and worker.data['exit_code'] == 1
    assert replay('get_logs', {'service': 'redis', 'tail': 50}).data['lines'][0]['text'].startswith('Received SIGTERM')
    assert not replay('get_logs', {'service': 'db'}).ok
    assert not replay('inspect_service', {'service': 'nginx'}).ok
    assert not replay('restart_service', {}).ok
    assert [call['valid'] for call in replay.calls] == [True, True, True, False, False]


def test_score_requires_every_group_and_rejects_forbidden_terms():
    scenario = SCENARIOS['redis_stopped']
    calls = [{'name': 'list_services', 'valid': True}]
    assert score(scenario, 'Redis exited after a SIGTERM; the worker then crashed.', calls)['passed']
    missing = score(scenario, 'The worker exited.', calls)
    assert not missing['passed'] and missing['missing'] == [scenario['expect']['all_of'][0]]
    forbidden = score(scenario, 'Redis stopped, but redis is running again.', calls)
    assert forbidden['forbidden'] == ['redis is running']
    assert not score(scenario, 'Redis stopped.', [*calls, {'name': 'x', 'valid': False}])['passed']
    assert not score(scenario, 'Redis stopped.', [{'name': 'run_probe', 'valid': True}])['tools_ok']


def test_scripted_llm_run_passes_redis_stopped():
    provider, requests = mocked_client(
        tool_message(('1', 'list_services', {}), ('2', 'get_recent_events', {})),
        tool_message(('3', 'get_logs', {'service': 'worker'})),
        reply('Redis was stopped (SIGTERM, exit 0) and the worker exited 5 s later with a Redis '
              'connection error.'),
    )
    with provider:
        result = run_scenario(SCENARIOS['redis_stopped'],
                              lambda replay: ChatAgent(LLMConfig(), client=provider, tool_dispatch=replay))
    assert result['passed'], result
    assert result['mode'] == 'llm' and result['steps'] == 3
    assert result['tools_used'] == ['get_logs', 'get_recent_events', 'list_services']
    assert len(requests) == 3


def test_scripted_llm_run_resumes_after_an_abstention():
    scenario = {
        'name': 'two_round_resume',
        'prompt': 'Diagnose the lab.',
        'responses': [
            {'tool': 'run_investigation', 'match': {'resume_from': 'aaaaaaaaaaaa'},
             'result': {'data': {
                 'investigation_id': 'bbbbbbbbbbbb', 'resumed_from': 'aaaaaaaaaaaa',
                 'decision': 'DIAGNOSED', 'diagnosed_hypothesis': 'redis_process_stopped',
                 'top_beliefs': [{'hypothesis': 'redis_process_stopped', 'posterior': 0.87}],
                 'verified_observations': [], 'failed_checks': [], 'skipped_checks': []}}},
            {'tool': 'run_investigation', 'result': {'data': {
                'investigation_id': 'aaaaaaaaaaaa', 'decision': 'ABSTAIN',
                'reason': 'maximum test count reached',
                'top_beliefs': [{'hypothesis': 'redis_process_stopped', 'posterior': 0.445},
                                {'hypothesis': 'redis_service_degraded', 'posterior': 0.31}],
                'verified_observations': [], 'failed_checks': [], 'skipped_checks': []}}},
        ],
        'expect': {'all_of': [['redis']], 'none_of': [], 'tools_any_of': ['run_investigation'],
                   'max_steps': 2},
    }
    provider, requests = mocked_client(
        tool_message(('a', 'run_investigation', {})),
        tool_message(('b', 'run_investigation', {'resume_from': 'aaaaaaaaaaaa'})),
        reply('Redis is stopped. The second round supports that.'),
    )
    replay = ReplayDispatch(scenario)
    with provider:
        result = ChatAgent(LLMConfig(), client=provider, tool_dispatch=replay).chat(scenario['prompt'])

    assert [row['decision'] for row in result['rounds']] == ['ABSTAIN', 'DIAGNOSED']
    assert result['rounds'][1]['resumed_from'] == 'aaaaaaaaaaaa'
    assert score(scenario, result['reply'], replay.calls)['passed']


def test_eval_cli_offline_run_reports_scores(monkeypatch, capsys):
    monkeypatch.setattr('backend.agent.chat_agent.OpenAI', lambda **kwargs: (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(eval_agent.LLMConfig, 'from_environment', classmethod(lambda cls: LLMConfig()))
    code = eval_agent.main(['--scenario', 'healthy'])
    output = capsys.readouterr().out
    assert '"total": 1' in output and code in (0, 1)
    assert eval_agent.main(['--scenario', 'missing']) == 2


def test_quoted_numbers_must_come_from_tool_results():
    from backend.agent.evaluation import ungrounded_numbers

    sources = [{'posterior': 0.8149682316864483, 'top': [{'p': 0.0708}]}, 'threshold 0.80']
    assert ungrounded_numbers('no_fault 0.815 (81.5%), next 0.07, threshold 0.80', sources) == []
    assert ungrounded_numbers('posterior 0.93 in image v1.2.3', sources) == ['0.93']
    assert ungrounded_numbers('rounded 0.027', [{'p': 0.0265}]) == []


def test_score_fails_a_reply_with_an_invented_number():
    scenario = {'name': 's', 'prompt': 'why?', 'expect': {'all_of': [['redis']]}}
    calls = [{'name': 'run_investigation', 'valid': True, 'result': {'data': {'posterior': 0.91}}}]
    assert score(scenario, 'redis stopped, posterior 0.91', calls)['passed'] is True
    failed = score(scenario, 'redis stopped, posterior 0.97', calls)
    assert failed['passed'] is False and failed['ungrounded_numbers'] == ['0.97']
