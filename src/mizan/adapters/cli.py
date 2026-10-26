from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import time
import threading
from pathlib import Path

from mizan import __version__
from mizan.core import RunConfig
from mizan.inference import build_provider
from mizan.service import RunService, fixtures, TERMINAL
from mizan.storage import RunStore


def output(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def load_config(path: str | None, **overrides) -> RunConfig:
    raw = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    raw.update({key: value for key, value in overrides.items() if value is not None})
    if raw.get("provider") == "real":
        raw.setdefault("endpoint", os.getenv("MIZAN_ENDPOINT", ""))
        raw.setdefault("model", os.getenv("MIZAN_MODEL", ""))
    return RunConfig(**raw)


def doctor() -> dict:
    import psutil
    disk = shutil.disk_usage(Path.cwd())
    return {"version": __version__, "python": sys.version, "platform": platform.platform(),
            "logical_cpus": os.cpu_count(), "ram_bytes": psutil.virtual_memory().total,
            "disk_free_bytes": disk.free, "docker_executable": shutil.which("docker"),
            "real_model_configured": bool(os.getenv("MIZAN_MODEL") and os.getenv("MIZAN_ENDPOINT")),
            "real_model_verified": False, "simulation": "Available only for exact bundled audited fixtures",
            "isolation": "Host fixture runner is not a sandbox; arbitrary repositories require Docker",
            "competition_compatibility": "UNVERIFIED"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MIZAN local repair workbench")
    parser.add_argument("--data-dir", default=os.getenv("MIZAN_DATA_DIR", ".mizan"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    sub.add_parser("fixtures")
    sub.add_parser("list")
    probe = sub.add_parser("probe")
    probe.add_argument("--config")
    probe.add_argument("--provider", choices=["simulation", "real"], default="real")
    run = sub.add_parser("run")
    run.add_argument("--fixture", choices=[f["id"] for f in fixtures()], default="zero_none")
    run.add_argument("--repo")
    run.add_argument("--issue")
    run.add_argument("--config")
    run.add_argument("--provider", choices=["simulation", "real"])
    run.add_argument("--policy", choices=["off", "always", "selective"])
    run.add_argument("--runner", choices=["trusted_fixture", "docker"])
    run.add_argument("--seconds", type=float)
    run.add_argument("--request-id")
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    export = sub.add_parser("export")
    export.add_argument("run_id")
    export.add_argument("--output", required=True)
    retry = sub.add_parser("retry")
    retry.add_argument("run_id")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--output", default=".mizan/evaluation")
    sub.add_parser("competition-validate")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            output(doctor())
        elif args.command == "fixtures":
            output(fixtures())
        elif args.command == "probe":
            config = load_config(args.config, provider=args.provider)
            if config.provider == "real":
                from mizan.inference.execution import invoke_real
                output(invoke_real(config, "probe", 5, threading.Event()))
            else:
                output(build_provider(config).probe())
        elif args.command == "serve":
            import uvicorn
            from mizan.api.app import create_app
            uvicorn.run(create_app(Path(args.data_dir)), host="127.0.0.1", port=args.port, workers=1)
        elif args.command == "list":
            output(RunStore(Path(args.data_dir)).list())
        elif args.command == "export":
            store = RunStore(Path(args.data_dir))
            Path(args.output).write_text(json.dumps({"run": store.get(args.run_id), "events": store.events(args.run_id)},
                                                   ensure_ascii=False, indent=2), encoding="utf-8")
            output({"export": str(Path(args.output).resolve())})
        elif args.command in {"run", "retry"}:
            service = RunService(Path(args.data_dir))
            try:
                if args.command == "retry":
                    record = service.retry(args.run_id)
                else:
                    fixture = next(f for f in fixtures() if f["id"] == args.fixture)
                    if args.repo and not args.issue:
                        raise ValueError("--repo requires an explicit --issue")
                    config = load_config(args.config, provider=args.provider, policy=args.policy,
                                         runner=args.runner, total_seconds=args.seconds)
                    record = service.start(args.repo or fixture["path"], args.issue or fixture["issue"], config, args.request_id)
                while record["status"] not in TERMINAL:
                    time.sleep(0.05)
                    record = service.store.get(record["id"])
                output(record)
                return 0 if record["status"] == "completed" else 1
            except KeyboardInterrupt:
                if "record" in locals():
                    service.cancel(record["id"])
                return 130
            finally:
                service.close()
        elif args.command == "evaluate":
            from mizan.evaluation import run_evaluation
            output(run_evaluation(Path(args.output)))
        elif args.command == "competition-validate":
            output({"status": "UNVERIFIED", "official_validation_run": False,
                    "blockers": ["Official rule contents and harness schema unavailable", "Permitted model not verified", "No competition dataset or evaluator", "Container runtime not validated"],
                    "next": "Read docs/COMPETITION_RULES.md. No agent.yaml or submission format is invented."})
            return 2
        return 0
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        output({"status": "error", "message": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
