"""Reproducibility metadata; hashes are evidence of inputs, not correctness."""
import hashlib
import importlib.metadata
import platform
from pathlib import Path


def provenance(prompt_snapshot: dict[str, str] | None = None) -> dict:
    root = Path(__file__).resolve().parents[3]
    sources = sorted((root / "src" / "mizan").rglob("*.py"))
    prompts = sorted((root / "prompts").glob("*.txt"))
    hashes = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources + prompts}
    if prompt_snapshot is not None:
        hashes.update({f"prompts/{role}.txt": hashlib.sha256(content.encode("utf-8")).hexdigest()
                       for role, content in prompt_snapshot.items()})
    digest = hashlib.sha256("".join(f"{name}:{value}\n" for name, value in sorted(hashes.items())).encode()).hexdigest()
    versions = {}
    for name in ("pydantic", "fastapi", "uvicorn", "pytest"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "not installed"
    return {"source_sha256": digest, "files_sha256": hashes, "dependencies": versions,
            "python": platform.python_version(), "platform": platform.platform(),
            "seed": None, "temperature": 0, "randomness": "Simulation is deterministic; REAL endpoint seed support is unverified", "policy_version": "heuristic-v1"}
