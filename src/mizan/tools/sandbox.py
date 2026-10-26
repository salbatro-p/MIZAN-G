"""Explicit, digest-pinned local Docker execution; no image download or host fallback."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import threading
import time


_IMAGE = re.compile(r"(?:[a-z0-9][a-z0-9._-]*(?::[0-9]+)?/)*[a-z0-9][a-z0-9._-]*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?@sha256:[0-9a-f]{64}\Z")
_NAME = re.compile(r"mizan-[0-9a-f]{32}\Z")


def validate_docker_image(image: str) -> str:
    if not _IMAGE.fullmatch(image):
        raise ValueError("docker_image must be a repository reference pinned as repository@sha256:<64 lowercase hex characters>")
    return image


def docker_prefix() -> list[str]:
    # Never inherit a custom remote context, DOCKER_HOST, or daemon socket mount.
    return [shutil.which("docker") or "docker", "--context", "default"]


def docker_command(workspace: Path, image: str, name: str, python_args: list[str], *, use_test_harness: bool = False) -> list[str]:
    """Internal only: the API cannot choose commands or additional Docker flags."""
    validate_docker_image(image)
    if not _NAME.fullmatch(name):
        raise ValueError("Invalid owned container name")
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir() or any(c in str(workspace) for c in (",", "\n", "\r", "\x00")):
        raise ValueError("Workspace cannot be represented by a safe Docker bind mount")
    harness_mount = []
    if use_test_harness:
        harness = Path(__file__).with_name("unittest_harness.py").resolve(strict=True)
        if any(c in str(harness) for c in (",", "\n", "\r", "\x00")):
            raise ValueError("Harness cannot be represented by a safe Docker bind mount")
        harness_mount = ["--mount", f"type=bind,source={harness},target=/mizan-harness.py,readonly"]
    return docker_prefix() + [
        "run", "--pull=never", "--rm", "--name", name,
        "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--pids-limit=64", "--memory=512m", "--memory-swap=512m", "--cpus=1", "--user=65534:65534",
        "--ipc=none", "--log-driver=none", "--ulimit=nofile=128:128",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777",
        "--mount", f"type=bind,source={workspace},target=/workspace,readonly",
        *harness_mount,
        "--workdir=/workspace", "--env=PYTHONDONTWRITEBYTECODE=1", "--env=HOME=/tmp",
        "--entrypoint=python", image, "-I", "-B", *python_args,
    ]


def docker_preflight(image: str = "", *, timeout: float = 5.0,
                     cancel: threading.Event | None = None) -> dict:
    """Bounded local image/daemon check, not proof that isolation works on this host."""
    result = {"available": False, "runtime_available": bool(shutil.which("docker")), "status": "unavailable", "image": image,
              "image_id": None, "message": "", "runtime_validated": False}
    if not 0 < timeout <= 30:
        raise ValueError("Preflight timeout must be between 0 and 30 seconds")
    if not result["runtime_available"]:
        return {**result, "status": "docker_unavailable", "message": "Docker CLI is unavailable; no host fallback is permitted."}
    if not image:
        return {**result, "status": "image_not_configured", "message": "Choose a reviewed local Linux image pinned by sha256 digest."}
    try:
        validate_docker_image(image)
    except ValueError as error:
        return {**result, "status": "invalid_image", "message": str(error)}
    from .runner import run_process
    command = docker_prefix() + ["image", "inspect", "--format",
        '{"id":{{json .Id}},"os":{{json .Os}},"repo_digests":{{json .RepoDigests}}}', image]
    try:
        check = run_process(command, Path.cwd(), timeout, 16384, cancel or threading.Event())
    except OSError as error:
        return {**result, "status": "daemon_or_image_unavailable", "message": f"Cannot inspect local Docker image: {error}"}
    if check["status"] != "finished" or check["returncode"] != 0:
        return {**result, "status": "daemon_or_image_unavailable", "process_status": check["status"],
                "message": "Local Docker daemon or pinned image is unavailable. Nothing was pulled."}
    try:
        info = json.loads(check["output"])
        digest = image.rsplit("@", 1)[1]
        if (info.get("os") != "linux" or not re.fullmatch(r"sha256:[0-9a-f]{64}", info.get("id", ""))
                or not any(isinstance(item, str) and item.endswith("@" + digest) for item in (info.get("repo_digests") or []))):
            raise ValueError("Image must be Linux and have the requested repository digest")
    except (ValueError, TypeError, AttributeError) as error:
        return {**result, "status": "image_unverified", "message": f"Pinned image metadata was not verified: {error}"}
    return {**result, "available": True, "status": "ready_for_acceptance", "image_id": info["id"],
            "message": "Pinned local Linux image found. Run sandbox acceptance on this host before trusting isolation."}


def cleanup_container(name: str, workspace: Path) -> dict:
    """Removal is attempted even after cancellation; cleanup has its own five-second bound."""
    if not _NAME.fullmatch(name):
        raise ValueError("Invalid owned container name")
    from .runner import run_process
    try:
        started = time.monotonic()
        result = run_process(docker_prefix() + ["rm", "-f", name], workspace, 4, 4096, threading.Event())
        remaining = max(0.001, 5 - (time.monotonic() - started))
        # --rm may already have removed the container. Confirm absence without parsing translated errors.
        absent = run_process(docker_prefix() + ["ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.ID}}"],
                             workspace, remaining, 4096, threading.Event())
        return {"attempted": True, "status": result["status"], "returncode": result["returncode"],
                "confirmed": absent["status"] == "finished" and absent["returncode"] == 0 and not absent["output"].strip()}
    except OSError as error:
        return {"attempted": True, "status": "error", "confirmed": False, "message": str(error)}
