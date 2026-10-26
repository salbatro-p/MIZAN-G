"""Bound REAL inference by a parent-owned deadline and cancellation event.

Socket timeouts alone do not bound a slowly streamed response. Each call runs
in one disposable spawn worker; only bounded JSON returns through its pipe.
This isolates request lifetime, not untrusted Python execution or networking.
"""
from __future__ import annotations

import json
import math
import multiprocessing
from multiprocessing.connection import Connection
import threading
import time

from mizan.core.budget import BudgetExhausted, Cancelled
from mizan.core.models import RunConfig, TestContext, RepairContext, TestProposal, PatchProposal
from .providers import OpenAICompatibleProvider, ProviderUnavailable


_INPUT_LIMIT = 160_000
_ENVELOPE_ALLOWANCE = 4096
_POLL_SECONDS = 0.02
_METHODS = {"probe", "generate_test", "generate_patch"}


def _request_bytes(config: RunConfig, method: str, args: tuple, prompts: dict[str, str] | None) -> bytes:
    if config.provider != "real" or method not in _METHODS:
        raise ProviderUnavailable("The bounded REAL caller requires a REAL provider and an allowed method")
    if method == "probe" and not args:
        payload = []
    elif method == "generate_test" and len(args) == 1 and isinstance(args[0], TestContext):
        payload = [args[0].model_dump(mode="json")]
    elif (method == "generate_patch" and len(args) == 2 and isinstance(args[0], RepairContext)
          and type(args[1]) is int and 0 <= args[1] < config.max_candidates):
        payload = [args[0].model_dump(mode="json"), args[1]]
    else:
        raise ProviderUnavailable("Invalid arguments for the bounded REAL inference method")
    if prompts is not None and (set(prompts) != {"test", "patch"}
            or any(not isinstance(text, str) for text in prompts.values())
            or sum(len(text.encode("utf-8")) for text in prompts.values()) > 48_000):
        raise ProviderUnavailable("Invalid or oversized prompt snapshot")
    data = json.dumps({"config": config.model_dump(mode="json"), "method": method, "args": payload, "prompts": prompts},
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(data) > _INPUT_LIMIT:
        raise ProviderUnavailable("REAL inference request exceeds the bounded context envelope")
    return data


def _worker(request_bytes: bytes, timeout: float, output_limit: int, output: Connection) -> None:
    """Spawn target: do not send exception objects, server bodies, or secrets."""
    try:
        request = json.loads(request_bytes)
        config = RunConfig.model_validate(request["config"])
        method, args = request["method"], request["args"]
        provider = OpenAICompatibleProvider(config, prompts=request["prompts"])
        if method == "probe":
            result = provider.probe(timeout=timeout)
        elif method == "generate_test":
            result = provider.generate_test(TestContext.model_validate(args[0]), timeout=timeout).model_dump(mode="json")
        elif method == "generate_patch":
            result = provider.generate_patch(RepairContext.model_validate(args[0]), args[1], timeout=timeout).model_dump(mode="json")
        else:
            raise ProviderUnavailable("Unsupported REAL inference method")
        envelope = {"status": "ok", "result": result}
    except ProviderUnavailable as error:
        # ProviderUnavailable messages are local, fixed diagnostics; the provider
        # already excludes HTTP bodies and authentication headers from them.
        envelope = {"status": "error", "message": str(error)[:512]}
    except Exception as error:
        # ValidationError text can contain the endpoint's raw structured output.
        envelope = {"status": "error", "message": f"REAL inference returned an invalid result ({type(error).__name__})"}
    try:
        encoded = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(encoded) > output_limit:
            encoded = b'{"status":"error","message":"REAL inference result exceeds the bounded output envelope"}'
        output.send_bytes(encoded)
    except (BrokenPipeError, EOFError, OSError):
        # The parent may already have cancelled this call and closed the pipe.
        pass
    finally:
        output.close()


def _stop_worker(process: multiprocessing.Process) -> None:
    """Reap this call's worker even after success, error, deadline, or cancel."""
    if process.pid is not None:
        if process.is_alive():
            process.terminate()
        process.join(timeout=0.5)
        if process.is_alive():
            process.kill()
            process.join(timeout=0.5)
        if process.is_alive():
            raise ProviderUnavailable("The REAL inference worker could not be stopped")
    process.close()


def invoke_real(config: RunConfig, method: str, timeout: float, cancel: threading.Event, *args,
                prompts: dict[str, str] | None = None):
    """Invoke a REAL role with a total deadline including spawn and response IO.

The parent checks cancellation/deadline before accepting a result. Cleanup has
an additional bounded allowance (up to one second) to terminate and reap the
owned process. Callers must reserve finalization time in their overall budget.
"""
    started = time.monotonic()
    if cancel.is_set():
        raise Cancelled("Run cancellation requested")
    if not math.isfinite(timeout) or timeout <= 0:
        raise BudgetExhausted("REAL inference wall-clock allowance exhausted")
    deadline = started + timeout
    request = _request_bytes(config, method, args, prompts)
    limit = config.max_output_bytes + _ENVELOPE_ALLOWANCE
    context = multiprocessing.get_context("spawn")
    incoming, outgoing = context.Pipe(duplex=False)
    process = context.Process(target=_worker, args=(request, timeout, limit, outgoing),
                              name="mizan-real-inference", daemon=True)
    try:
        process.start()
        outgoing.close()
        while True:
            if cancel.is_set():
                raise Cancelled("Run cancellation requested during REAL inference")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BudgetExhausted("REAL inference wall-clock allowance exhausted")
            if incoming.poll(min(_POLL_SECONDS, remaining)):
                try:
                    encoded = incoming.recv_bytes(maxlength=limit)
                except (EOFError, OSError):
                    raise ProviderUnavailable("REAL inference worker exited without a valid bounded response") from None
                if cancel.is_set():
                    raise Cancelled("Run cancellation requested during REAL inference")
                if time.monotonic() >= deadline:
                    raise BudgetExhausted("REAL inference wall-clock allowance exhausted")
                try:
                    envelope = json.loads(encoded)
                    if envelope["status"] == "error":
                        raise ProviderUnavailable(envelope["message"])
                    if envelope["status"] != "ok":
                        raise ValueError("Unknown worker status")
                    result = envelope["result"]
                    if method == "generate_test":
                        return TestProposal.model_validate(result)
                    if method == "generate_patch":
                        return PatchProposal.model_validate(result)
                    if (not isinstance(result, dict) or result.get("mode") != "REAL"
                            or result.get("model") != config.model or result.get("tool_calling") is not True):
                        raise ValueError("Invalid probe envelope")
                    return result
                except (KeyError, TypeError, ValueError):
                    raise ProviderUnavailable("REAL inference worker returned an invalid structured response") from None
            if not process.is_alive():
                # A completed worker may have left a final message in the pipe.
                if not incoming.poll():
                    raise ProviderUnavailable("REAL inference worker exited without a response")
    except (OSError, RuntimeError) as error:
        if isinstance(error, (ProviderUnavailable, BudgetExhausted, Cancelled)):
            raise
        raise ProviderUnavailable(f"REAL inference worker could not run ({type(error).__name__})") from None
    finally:
        outgoing.close()
        incoming.close()
        _stop_worker(process)
