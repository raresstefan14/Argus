"""
test_app_api.py — Protecția API-ului local: token, Origin, Host. Ollama e înlocuit cu un generator fals.
"""

import json

import pytest

import app_api
import copilot_core

BASE = "http://127.0.0.1:5100"


@pytest.fixture
def client(monkeypatch):
    def fake_ollama(model, messages, *args, **kwargs):
        yield "text", "Hello from the fake model"
    monkeypatch.setattr(copilot_core, "chat_completion_stream", fake_ollama)
    monkeypatch.setattr(app_api, "conversation_history", [])
    return app_api.app.test_client()


@pytest.fixture
def token():
    return {"X-Argus-Token": app_api.API_TOKEN}


def post_chat(client, headers=None, base_url=BASE, path="/api/chat"):
    return client.post(path, base_url=base_url, headers=headers or {}, json={"message": "hi"})


def test_chat_without_token_is_403(client):
    assert post_chat(client).status_code == 403


def test_chat_with_wrong_token_is_403(client):
    assert post_chat(client, {"X-Argus-Token": "not-the-token"}).status_code == 403


def test_chat_with_foreign_origin_is_403_even_with_token(client, token):
    assert post_chat(client, {**token, "Origin": "http://evil.example"}).status_code == 403


def test_chat_with_foreign_host_is_403_even_with_token(client, token):
    # DNS rebinding: o pagină străină care pare să fie pe 127.0.0.1
    assert post_chat(client, token, base_url="http://evil.example:5100").status_code == 403


def test_page_with_foreign_host_is_403(client):
    assert client.get("/", base_url="http://evil.example:5100").status_code == 403


def test_chat_with_valid_token_is_200(client, token):
    response = post_chat(client, token)
    assert response.status_code == 200
    assert response.get_json()["reply"] == "Hello from the fake model"


@pytest.mark.parametrize("origin", ["http://127.0.0.1:5100", "http://localhost:5100"])
def test_chat_with_own_origin_and_token_is_200(client, token, origin):
    base = origin  # Host-ul trebuie să se potrivească originii
    assert post_chat(client, {**token, "Origin": origin}, base_url=base).status_code == 200


def test_stream_requires_token_and_streams_with_it(client, token):
    assert post_chat(client, path="/api/chat/stream").status_code == 403
    response = post_chat(client, token, path="/api/chat/stream")
    assert response.status_code == 200
    events = [json.loads(block[6:]) for block in response.get_data(as_text=True).split("\n\n") if block.startswith("data: ")]
    assert {"type": "text", "content": "Hello from the fake model"} in events
    assert events[-1]["type"] == "done"


def test_page_contains_the_token_for_the_frontend(client):
    html = client.get("/", base_url=BASE).get_data(as_text=True)
    assert f'content="{app_api.API_TOKEN}"' in html
