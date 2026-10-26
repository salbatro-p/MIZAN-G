"""Bounded repository snapshots and strict source-only patch application."""
from __future__ import annotations

import difflib
import hashlib
from pathlib import Path, PurePosixPath


class UnsafePath(ValueError):
    pass


EXCLUDED = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "outputs", "runs"}
ALLOWED_SUFFIXES = {".py", ".md", ".txt", ".toml", ".cfg", ".ini", ".json", ".yaml", ".yml"}


def safe_child(root: Path, relative: str) -> Path:
    if "\\" in relative or ":" in relative or "\x00" in relative:
        raise UnsafePath("Unsafe path separator or drive")
    path = PurePosixPath(relative)
    if path.is_absolute() or not path.parts or any(part in {"..", "."} for part in path.parts):
        raise UnsafePath("Path must stay inside its workspace")
    resolved = root.resolve()
    current = resolved
    for part in path.parts:
        current = current / part
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise UnsafePath("Links and junctions are not allowed")
    target = current.resolve()
    if not target.is_relative_to(resolved):
        raise UnsafePath("Path escaped workspace")
    return target


def repository_files(repo: Path, *, max_files: int = 300, max_bytes: int = 2_000_000) -> dict[str, str]:
    repo = repo.resolve(strict=True)
    if not repo.is_dir():
        raise ValueError("Repository must be a directory")
    result: dict[str, str] = {}
    total = 0
    # Walk without following links; reject links instead of silently traversing them.
    import os
    for directory, dirs, files in os.walk(repo, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED and not d.startswith("."))
        for name in dirs + files:
            candidate = Path(directory) / name
            if candidate.is_symlink() or (hasattr(candidate, "is_junction") and candidate.is_junction()):
                raise UnsafePath("Repository links are not supported")
        for name in sorted(files):
            candidate = Path(directory) / name
            if name.startswith(".") or candidate.suffix.lower() not in ALLOWED_SUFFIXES:
                continue
            rel = candidate.relative_to(repo).as_posix()
            size = candidate.stat().st_size
            total += size
            if size > 200_000 or total > max_bytes or len(result) >= max_files:
                raise ValueError("Repository snapshot exceeds file or size limits")
            try:
                result[rel] = candidate.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    if not any(name.endswith(".py") for name in result):
        raise ValueError("No Python sources in the bounded repository snapshot")
    return result


def snapshot_hash(files: dict[str, str]) -> str:
    """Versioned, unambiguous identity for the complete text-file mapping.

    Lengths count UTF-8 bytes, so embedded NULs or Unicode cannot move a file
    boundary. Historical v1 hashes remain in old records; new snapshots use v2.
    """
    digest = hashlib.sha256(b"MIZAN-SNAPSHOT\0v2\0")
    digest.update(len(files).to_bytes(8, "big"))
    for name, content in sorted(files.items()):
        for value in (name, content):
            encoded = value.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
    return "sha256-v2:" + digest.hexdigest()


def write_snapshot(files: dict[str, str], destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        target = safe_child(destination, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")


def is_source_path(name: str) -> bool:
    path = PurePosixPath(name)
    return (path.suffix == ".py" and not any(p.lower() in {"tests", "test", "fixed_tests", "verification", "configs"} for p in path.parts)
            and not path.name.startswith("test_") and not path.name.endswith("_test.py")
            and path.name not in {"conftest.py", "setup.py", "sitecustomize.py", "usercustomize.py"})


def apply_patch_files(workspace: Path, originals: dict[str, str], replacements: dict[str, str]) -> str:
    if not replacements or len(replacements) > 20:
        raise ValueError("Patch must replace between 1 and 20 existing source files")
    for name, text in replacements.items():
        safe_child(workspace, name)
        if name not in originals or not is_source_path(name):
            raise UnsafePath("Repair may modify existing Python source only, never tests or configuration")
        if len(text.encode()) > 200_000:
            raise ValueError("Patched source is too large")
        compile(text, name, "exec")
    chunks: list[str] = []
    for name, text in sorted(replacements.items()):
        safe_child(workspace, name).write_text(text, encoding="utf-8", newline="\n")
        for line in difflib.unified_diff(originals[name].splitlines(True), text.splitlines(True), fromfile=f"a/{name}", tofile=f"b/{name}"):
            if not line.endswith("\n"):
                chunks.append(line + "\n\\ No newline at end of file\n")
            else:
                chunks.append(line)
    return "".join(chunks)
