"""The console in a real browser: verdict card, trace, palette, settings and exports.

Runs only where Selenium and a headless Firefox are installed (they are not project
requirements); CI installs Selenium and fails if this test is skipped. The server runs in-process with the tool layer mocked.
"""
from importlib.util import find_spec
import json
import shutil
import socket
import threading
import time
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.skipif(find_spec('selenium') is None or shutil.which('firefox') is None,
                                reason='Selenium and Firefox are needed for the browser test')

ROUNDS = [
    {'ok': True, 'investigation_id': 'a1', 'resumed_from': None, 'include_tests': None, 'decision': 'HEALTHY',
     'top_beliefs': [{'hypothesis': 'no_fault', 'posterior': 0.815}, {'hypothesis': 'other_unknown', 'posterior': 0.05}],
     'assessment': {'recommended_action': 'refine'}},
    {'ok': True, 'investigation_id': 'b2', 'resumed_from': 'a1', 'include_tests': ['worker_process_state'],
     'decision': 'ABSTAIN', 'top_beliefs': [{'hypothesis': 'other_unknown', 'posterior': 1.0},
                                             {'hypothesis': 'no_fault', 'posterior': 0.0}],
     'assessment': {'recommended_action': 'broaden'}},
]
CALLS = [
    {'name': 'list_services', 'arguments': {}, 'ok': True, 'label': 'List services', 'summary': '5 running',
     'layer': 'evidence', 'duration_ms': 400},
    {'name': 'run_investigation', 'arguments': {}, 'ok': True, 'label': 'Run investigation',
     'summary': 'healthy, no_fault 0.815, 7 probes', 'layer': 'inference', 'duration_ms': 1700,
     'leader': {'hypothesis': 'no_fault', 'posterior': 0.815}},
    {'name': 'assess_investigation', 'arguments': {'investigation_id': 'a1'}, 'ok': True, 'label': 'Check the result',
     'summary': 'refine', 'layer': 'inference', 'duration_ms': 30},
]
CHAT = {'id': 'seed', 'title': 'Votes stopped', 'history': [], 'messages': [
    {'role': 'user', 'content': 'Votes stopped'},
    {'role': 'assistant', 'content': '**Verdict:** The worker is frozen.\n\n### Evidence\n- `worker_process_state`: frozen',
     'calls': CALLS, 'rounds': ROUNDS, 'question': 'Votes stopped', 'at': '2026-12-10T00:00:00Z'},
]}


def _free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.fixture
def console(monkeypatch):
    import uvicorn
    from backend.agent import ChatAgent
    from backend.agent.chat_agent import LLMConfig
    from backend.main import create_app
    from backend.tools.schemas import ToolResult

    def execute(name, args):
        data = {'list_incidents': {'total': 1, 'incidents': [{
                    'incident_id': 'f' * 32, 'timestamp': '2026-12-09T00:55:10+00:00', 'trigger_reason': 'docker_event',
                    'degraded': {'redis': ['status=exited']}, 'restarted': [], 'decision': 'DIAGNOSED',
                    'diagnosed_hypothesis': 'redis_process_stopped', 'investigation_ok': True}]},
                'get_incident': {'source': 'catalogue', 'hypotheses': []}}.get(name, {'services': {}})
        return ToolResult(ok=True, tool=name, data=data)

    monkeypatch.setattr('backend.api.routes.dispatch', Mock(side_effect=execute))
    monkeypatch.setattr('backend.agent.chat_agent.dispatch', Mock(side_effect=execute))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(ChatAgent(LLMConfig())), host='127.0.0.1', port=port,
                                           log_level='warning'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.05)
    yield f'http://127.0.0.1:{port}/'
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def browser():
    from selenium import webdriver
    from selenium.webdriver.firefox.options import Options
    options = Options()
    options.add_argument('-headless')
    driver = webdriver.Firefox(options=options)
    driver.set_window_size(1440, 900)
    yield driver
    driver.quit()


def _wait(driver, script, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = driver.execute_script(script)
        if value:
            return value
        time.sleep(.1)
    raise AssertionError(f'timed out waiting for: {script}')


def test_console_renders_the_case_file_and_its_controls(console, browser):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys

    browser.get(console)
    browser.execute_script("localStorage.clear(); localStorage.setItem('infrasage.chats.v1', arguments[0]);",
                           json.dumps([CHAT]))
    browser.get(console)
    _wait(browser, "return document.querySelector('.case')")

    case = browser.execute_script("const c = document.querySelector('.case'); return [c.dataset.tone, c.innerText];")
    assert case[0] == 'unknown' and '100.0%' in case[1] and 'Round 1: healthy' in case[1]
    assert browser.execute_script("return document.querySelectorAll('.worked .step').length") == 3
    report = browser.execute_script(
        "return reportMarkdown(JSON.parse(localStorage.getItem('infrasage.chats.v1'))[0].messages[1])")
    assert '## Engine verdict' in report and 'other_unknown 1' in report

    # Steps open by default once the setting says so.
    browser.execute_script("document.querySelector('[data-pref=\"trace\"][data-value=\"open\"]').click()")
    assert browser.execute_script("return document.querySelector('.worked').open")

    # Command palette: Ctrl+K, filter, run a theme command.
    ActionChains(browser).key_down(Keys.CONTROL).send_keys('k').key_up(Keys.CONTROL).perform()
    _wait(browser, "return document.getElementById('palette').open")
    browser.find_element('id', 'palette-input').send_keys('midnight', Keys.ENTER)
    assert browser.execute_script("return document.documentElement.dataset.theme") == 'midnight'
    assert not browser.execute_script("return document.getElementById('palette').open")

    # Incidents tab lists the watchdog record with its decision.
    browser.execute_script("document.getElementById('tab-incidents-button').click()")
    _wait(browser, "return document.querySelector('#incident-list .incident .badge')")
    assert 'Diagnosed' in browser.execute_script("return document.getElementById('incident-list').innerText")

    # Chat search filters the sidebar.
    search = browser.find_element('id', 'chat-search')
    search.send_keys('nothing-matches-this')
    assert 'No chat mentions' in browser.execute_script("return document.getElementById('history').innerText")

    assert browser.execute_script('return window.consoleErrors') == []
