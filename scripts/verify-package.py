"""Verify bounded archive paths and hashes, then execute the relocated source."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import zipfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    parser.add_argument("--destination", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    destination = Path(args.destination).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    archive_path = Path(args.archive).resolve()
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        if len(members) > 1500 or sum(m.file_size for m in members) > 50_000_000:
            raise ValueError("Archive exceeds release limits")
        names = []
        for member in members:
            name = member.filename
            relative = PurePosixPath(name)
            if ("\\" in name or ":" in name or relative.is_absolute() or ".." in relative.parts
                    or not relative.parts or relative.parts[0] != "mizan" or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError("Unsafe archive entry")
            if name in names:
                raise ValueError("Duplicate archive entry")
            names.append(name)
        manifest = json.loads(archive.read("mizan/SOURCE_MANIFEST.json"))
        expected_names = {"mizan/" + name for name in manifest["files_sha256"]} | {"mizan/SOURCE_MANIFEST.json"}
        if set(names) != expected_names:
            raise ValueError("Manifest membership differs from archive")
        for name, digest in manifest["files_sha256"].items():
            if hashlib.sha256(archive.read("mizan/" + name)).hexdigest() != digest:
                raise ValueError("Archive hash mismatch: " + name)
        for member in members:
            target = destination / member.filename
            if not target.resolve().is_relative_to(destination):
                raise ValueError("Archive path escapes destination")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))
    source = destination / "mizan"
    process = subprocess.run([sys.executable, str(source / "scripts/offline-smoke.py")], cwd=source,
                             capture_output=True, text=True, timeout=45)
    report = {"archive": str(archive_path), "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
              "archive_hashes_verified": True, "file_count": len(names), "relocated_source_exit_code": process.returncode}
    if process.returncode:
        report.update(status="failed", stdout=process.stdout, stderr=process.stderr)
    else:
        report.update(status="passed", offline_smoke=json.loads(process.stdout))
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if process.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
