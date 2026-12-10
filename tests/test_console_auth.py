"""Optional console sign-in and the server-side chat store."""
import pytest
from fastapi.testclient import TestClient

from backend.agent.chat_agent import ChatAgent, LLMConfig
from backend.api import auth
from backend.main import create_app


@pytest.fixture
def console(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, 'ENV_FILE', tmp_path / 'absent.env')
    monkeypatch.setattr(auth, 'CHATS_DIR', tmp_path / 'chats')
    monkeypatch.delenv(auth.SWITCH, raising=False)

    def make(token=None):
        if token:
            monkeypatch.setenv(auth.SWITCH, token)
        return TestClient(create_app(ChatAgent(LLMConfig())))
    return make


def test_without_a_token_the_local_console_stays_open(console):
    with console() as client:
        assert client.get('/api/session').json() == {'auth_required': False, 'signed_in': True}
        assert client.get('/api/adapter').status_code == 200


def test_with_a_token_every_api_route_needs_it(console):
    with console('s3cret-token') as client:
        assert client.get('/').status_code == 200  # the page itself loads, to show the sign-in form
        assert client.get('/api/adapter').status_code == 401
        assert client.get('/api/chats').status_code == 401
        assert client.get('/api/session').json() == {'auth_required': True, 'signed_in': False}
        assert client.post('/api/login', json={'token': 'wrong'}).status_code == 401
        assert client.get('/api/adapter', headers={'Authorization': 'Bearer s3cret-token'}).status_code == 200
        signed = client.post('/api/login', json={'token': 's3cret-token'})
        assert signed.status_code == 200
        cookie = signed.cookies.get(auth.COOKIE)
        assert cookie and 's3cret-token' not in cookie  # the cookie carries an HMAC, never the token
        assert 'httponly' in signed.headers['set-cookie'].lower()
        assert client.get('/api/adapter').status_code == 200
        client.post('/api/logout')
        client.cookies.clear()
        assert client.get('/api/adapter').status_code == 401


def test_chats_round_trip_per_app_and_drop_malformed_entries(console, tmp_path):
    with console() as client:
        assert client.get('/api/chats').json()['chats'] == []
        chats = [{'id': 'a1', 'title': 'Redis down', 'messages': [{'role': 'user', 'content': 'why'}]},
                 {'title': 'no id', 'messages': []}]
        saved = client.put('/api/chats', json={'chats': chats})
        assert saved.status_code == 200 and saved.json()['saved'] == 1
        stored = client.get('/api/chats').json()
        assert [c['id'] for c in stored['chats']] == ['a1'] and stored['saved_at']
    assert (tmp_path / 'chats' / 'voting-app.json').is_file()


def test_chat_store_refuses_an_oversized_upload(console, monkeypatch):
    monkeypatch.setattr(auth, 'MAX_CHAT_BYTES', 200)
    with console() as client:
        big = [{'id': 'x', 'messages': [{'role': 'user', 'content': 'a' * 500}]}]
        assert client.put('/api/chats', json={'chats': big}).status_code == 413
