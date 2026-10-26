"""Build a clean source archive, retaining reproducibility reports and built Lab."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import zipfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".venv", "node_modules", ".npm-cache", ".git", ".mizan", ".pytest_cache", "__pycache__", "work"}


def include(path):
    relative = path.relative_to(ROOT)
    if any(part in SKIP or part.endswith(".egg-info") for part in relative.parts):
        return False
    if path.name == "SOURCE_MANIFEST.json" or path.name == "failure.png":
        return False
    if path.suffix in {".pyc", ".pyo", ".sqlite3", ".db", ".zip", ".tsbuildinfo"}:
        return False
    if path.name.startswith(".env") and path.name != ".env.example":
        return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    target = Path(args.output).resolve()
    if target.is_relative_to(ROOT):
        raise ValueError("Write the archive outside its source directory")
    files = sorted(path for path in ROOT.rglob("*") if path.is_file() and include(path))
    hashes = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    manifest = {"project": "MIZAN", "version": version, "created_at": datetime.now(timezone.utc).isoformat(),
                "file_count": len(files), "files_sha256": hashes,
                "notice": "Local source release. Competition submission compliance is UNVERIFIED."}
    manifest_path = ROOT / "SOURCE_MANIFEST.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file in [*files, manifest_path]:
            archive.write(file, "mizan/" + file.relative_to(ROOT).as_posix())
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(".sha256").write_text(digest + "  " + target.name + "\n", encoding="ascii")
    print(json.dumps({"archive": str(target), "sha256": digest, "files": len(files) + 1, "bytes": target.stat().st_size}, indent=2))


if __name__ == "__main__":
    main()
