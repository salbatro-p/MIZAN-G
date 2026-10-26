import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from mizan.core import RunConfig
from mizan.inference import build_provider, ProviderUnavailable


@pytest.fixture
def protocol_stub():
    """A protocol stub is not a real model and makes no inference claims."""
    state = {"model": "protocol-stub", "requests": [], "redirect": False}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            state["requests"].append(self.path)
            if state["redirect"]:
                self.send_response(302)
                self.send_header("Location", "/stolen")
                self.end_headers()
            else:
                self.send_json({"data": [{"id": "protocol-stub"}]})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append(body)
            self.send_json({"model": state["model"], "choices": [{"message": {"tool_calls": [
                {"function": {"name": "submit_probe", "arguments": '{"ok":true}'}}]}}]})
        def send_json(self, data):
            data = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_protocol_probe_lists_model_and_exercises_tools(protocol_stub):
    state, endpoint = protocol_stub
    provider = build_provider(RunConfig(provider="real", endpoint=endpoint, model="protocol-stub"))
    result = provider.probe()
    assert result["tool_calling"] and result["model"] == "protocol-stub"
    assert state["requests"][0] == "/v1/models"
    assert state["requests"][1]["model"] == "protocol-stub"


def test_provider_rejects_model_identity_mismatch(protocol_stub):
    state, endpoint = protocol_stub
    state["model"] = "different-model"
    with pytest.raises(ProviderUnavailable, match="does not match"):
        build_provider(RunConfig(provider="real", endpoint=endpoint, model="protocol-stub")).probe()


def test_provider_never_follows_authenticated_redirect(protocol_stub, monkeypatch):
    state, endpoint = protocol_stub
    state["redirect"] = True
    monkeypatch.setenv("MIZAN_API_KEY", "fixture-test-secret-not-real")
    with pytest.raises(ProviderUnavailable, match="redirect"):
        build_provider(RunConfig(provider="real", endpoint=endpoint, model="protocol-stub")).probe()
    assert state["requests"] == ["/v1/models"]
