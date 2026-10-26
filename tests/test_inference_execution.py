"""Real HTTP protocol execution tests; the server is not a real model."""
import json
import multiprocessing
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mizan.core.budget import BudgetExhausted, Cancelled
from mizan.core.models import (RunConfig, TestContext as InferenceTestContext,
                               RepairContext, TestProposal as InferenceTestProposal, PatchProposal)
from mizan.inference.execution import invoke_real
from mizan.inference.providers import ProviderUnavailable


@pytest.fixture
def execution_endpoint():
    state = {"model": "protocol-stub", "slow": False, "oversized": False, "system_prompts": [],
             "malformed": False, "started": threading.Event(), "stopped": threading.Event()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_json(self, value):
            data = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                if state["slow"]:
                    # Each byte arrives within the socket timeout; only a total
                    # parent deadline can stop response.read() promptly.
                    for byte in data:
                        if state["stopped"].wait(0.04):
                            break
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                else:
                    self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_GET(self):
            state["started"].set()
            self.send_json({"data": [{"id": "protocol-stub"}], "padding": "x" * (5000 if state["oversized"] else 200)})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["system_prompts"].append(body["messages"][0]["content"])
            name = body["tools"][0]["function"]["name"]
            if name == "submit_probe":
                result = {"ok": True}
            elif name == "submit_test":
                result = {"code": "assert True\n", "rationale": "Protocol test only", "source": "fixture_contract"}
            else:
                result = {"files": {"sample.py": "value = 1\n"}, "rationale": "Protocol test only"}
            if state["malformed"]:
                result = {"code": "secret-server-payload"}
            self.send_json({"model": state["model"], "choices": [{"message": {"tool_calls": [
                {"function": {"name": name, "arguments": json.dumps(result)}}]}}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, RunConfig(provider="real", model="protocol-stub", endpoint=f"http://127.0.0.1:{server.server_port}/v1")
    finally:
        state["stopped"].set()
        server.shutdown()
        server.server_close()
        thread.join(2)
        assert not [child for child in multiprocessing.active_children() if child.name == "mizan-real-inference"]


def test_bounded_execution_returns_probe_and_typed_roles(execution_endpoint):
    _, config = execution_endpoint
    cancel = threading.Event()
    probe = invoke_real(config, "probe", 5, cancel)
    assert probe["model"] == "protocol-stub" and probe["tool_calling"]
    test_context = InferenceTestContext(issue="Check the boundary", original_files={"sample.py": "value = 0\n"}, requirements=())
    proposal = invoke_real(config, "generate_test", 5, cancel, test_context)
    assert isinstance(proposal, InferenceTestProposal) and proposal.source == "user_issue"
    patch_context = RepairContext.model_validate(test_context.model_dump())
    patch = invoke_real(config, "generate_patch", 5, cancel, patch_context, 0)
    assert isinstance(patch, PatchProposal) and patch.files == {"sample.py": "value = 1\n"}


def test_slow_drip_has_total_deadline(execution_endpoint):
    state, config = execution_endpoint
    state["slow"] = True
    started = time.monotonic()
    with pytest.raises(BudgetExhausted, match="wall-clock"):
        invoke_real(config, "probe", 4, threading.Event())
    assert state["started"].is_set(), "The local response was actually exercised"
    assert time.monotonic() - started < 6


def test_cancel_stops_inflight_response(execution_endpoint):
    state, config = execution_endpoint
    state["slow"] = True
    cancel = threading.Event()

    def cancel_after_request():
        if state["started"].wait(3):
            cancel.set()

    canceller = threading.Thread(target=cancel_after_request)
    canceller.start()
    started = time.monotonic()
    try:
        with pytest.raises(Cancelled, match="cancellation"):
            invoke_real(config, "probe", 8, cancel)
        assert time.monotonic() - started < 4
    finally:
        canceller.join(4)


def test_bounded_execution_rejects_mismatched_model(execution_endpoint):
    state, config = execution_endpoint
    state["model"] = "unexpected-model"
    with pytest.raises(ProviderUnavailable, match="does not match"):
        invoke_real(config, "probe", 5, threading.Event())


def test_bounded_execution_limits_output(execution_endpoint):
    state, config = execution_endpoint
    state["oversized"] = True
    config = config.model_copy(update={"max_output_bytes": 1024})
    with pytest.raises(ProviderUnavailable, match="output limit"):
        invoke_real(config, "probe", 5, threading.Event())


def test_invalid_result_does_not_echo_server_data(execution_endpoint):
    state, config = execution_endpoint
    state["malformed"] = True
    context = InferenceTestContext(issue="Check", original_files={}, requirements=())
    with pytest.raises(ProviderUnavailable) as error:
        invoke_real(config, "generate_test", 5, threading.Event(), context)
    assert "ValidationError" in str(error.value)
    assert "secret-server-payload" not in str(error.value)


def test_pre_cancelled_and_expired_calls_do_not_start_workers():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        invoke_real(RunConfig(provider="real"), "probe", 5, cancel)
    with pytest.raises(BudgetExhausted):
        invoke_real(RunConfig(provider="real"), "probe", 0, threading.Event())
    with pytest.raises(ProviderUnavailable, match="allowed method"):
        invoke_real(RunConfig(provider="real"), "_request", 5, threading.Event())
    assert not [child for child in multiprocessing.active_children() if child.name == "mizan-real-inference"]


def test_role_uses_frozen_prompt_snapshot(execution_endpoint):
    state, config = execution_endpoint
    context = InferenceTestContext(issue="Check", original_files={}, requirements=())
    invoke_real(config, "generate_test", 5, threading.Event(), context,
                prompts={"test": "Frozen test instruction.", "patch": "Frozen patch instruction."})
    assert state["system_prompts"][0].startswith("Frozen test instruction.")
    with pytest.raises(ProviderUnavailable, match="prompt snapshot"):
        invoke_real(config, "generate_test", 5, threading.Event(), context, prompts={"test": "incomplete"})
