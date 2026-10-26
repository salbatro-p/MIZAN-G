<div align="center">

<img src="docs/assets/mizan-banner.svg" alt="MIZAN — Repair with evidence" width="880" />

**A local Python repair workbench with an evidence trail.**

Python 3.12+ · React + TypeScript · Arabic / English · v0.2.1

[البداية بالعربية](#البداية-بالعربية) · [Quick start](#quick-start) · [Architecture](docs/ARCHITECTURE.md) · [Validation](docs/VALIDATION.md)

</div>

MIZAN takes an issue and a bounded Python repository, proposes repairs in independent copies, runs checks, and preserves the selected patch together with its evidence. MIZAN Lab makes the process visible: runs, diffs, checks, events, budgets, exports, and comparisons.

> **Current scope:** the two bundled examples work in explicit **SIMULATION** mode. Suggestions are deterministic; Python execution, checks, cancellation, and persistence are real. Docker runtime acceptance, real model inference, and official evaluation remain unverified.

## What is included

| Component | Purpose |
|---|---|
| Repair engine | Separate test and repair contexts, candidate selection, bounded tools, and preserved evidence |
| Verification | Structured unittest reports; zero exit alone cannot establish a passed check |
| MIZAN Lab | Arabic/English interface, RTL support, responsive layouts, diffs, events, and exports |
| Local service | FastAPI, SQLite, durable run records, cancellation, and partial recovery after interruption |
| Reproducible examples | Two audited Python fixtures and transparent SIMULATION policies |
| Documentation | Architecture, requirements, review fixes, validation records, and continuation notes |

## Quick start

On Windows, install **Python 3.12+** and **Node.js 24+**, then open PowerShell in the cloned repository:

```powershell
.\scripts\setup.ps1
.\scripts\start.ps1
```

Open **http://127.0.0.1:8000**, select a bundled example, and choose **Start repair**. Stop the service with `Ctrl+C` in its terminal.

`setup.ps1` installs the pinned dependencies and builds the frontend. Network access is needed for the first dependency installation. A Git checkout does not contain `.venv`, `node_modules`, a built `web/dist`, or your local run database. GPU access is not needed for the bundled simulation examples.

Linux instructions are retained in [the detailed local guide](README_LOCAL_AR.md); they have not been runtime-validated in this release.

## البداية بالعربية

ميزان كيجرب إصلاح برنامج Python، وكيحتافظ بالتعديل وبالأدلة اللي تبيّن شنو نجح وشنو فشل. الواجهة كتخليك تتابع التشغيل، توقفه، تشوف الفحوص، وتصدّر النتيجة.

1. ثبّت Python 3.12 أو أحدث وNode.js 24 أو أحدث.
2. شغّل أمرَي الإعداد والتشغيل أعلاه من مجلد المشروع.
3. افتح الرابط المحلي واختر مثالاً واضغط **Start repair**.
4. بدّل اللغة من زر **العربية** في القائمة.

الأمثلة الحالية محاكاة واضحة؛ ما كندّعيوش تشغيل نموذج حقيقي. [الدليل العربي المفصل](README_LOCAL_AR.md) و[حالة المشروع](PROJECT_STATE.md) كيشرحوا الإمكانات والحدود.

## Validation

The v0.2.1 local release has:

- **178 unique Python tests passed**, with one Windows symlink test skipped for unavailable privileges.
- **51 frontend state/API checks passed**, including 43 shared configuration cases.
- A successful TypeScript/Vite build, six targeted browser scenarios verified across recorded rounds, nine integration scenarios, and six regression scenarios.
- A verified source archive and a successful relocated-source SIMULATION smoke check.

The regression browser scenarios include two live simulation scenarios and four explicit API fixtures. The first keyboard file-chooser check timed out; its focused rerun passed, and the unresolved initial cause remains recorded. These are **local validation results, not a GitHub Actions badge or a model benchmark**.

Run the local checks after setup:

```powershell
.\scripts\check.ps1
```

See [the complete validation record](docs/VALIDATION.md), [machine-readable evidence](reports/validation-v0.2.1.json), and [the eleven review fixes](docs/REVIEW_FIXES_0.2.1_AR.md).

## Repository map

```text
src/mizan/       Engine, API, storage, providers, tools, verification, CLI
web/src/         React / TypeScript interface and Arabic / English copy
tests/           Python regression tests
configs/         Defaults, evaluation splits, shared validation cases
examples/        Audited Python repair examples
prompts/         Test and repair instructions
scripts/         Setup, checks, browser QA, packaging and verification
docs/            Architecture, requirements, safety boundaries and release notes
reports/         Recorded simulation evidence and validation reports
```

Reports are historical fixture evidence, not the user's private `.mizan` run store. Some historical reports contain local paths; those paths describe the environment where the checks ran and are not required on your machine.

## Development and boundaries

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing behavior. Use a separate temporary data directory for tests. Keep API keys in the server's environment; `.env.example` is documentation, not a credentials file.

Unknown repositories require the Docker runner with a reviewed, digest-pinned local image. There is no silent host-execution fallback. A successful preflight is not proof of runtime isolation; follow [the sandbox acceptance guide](docs/SANDBOX.md).

The source version remains **0.2.1**. GitHub preparation changes documentation and repository housekeeping only; the application code matches the verified release. See [publication notes](docs/GITHUB_PUBLICATION.md). No open-source license has been selected yet; this repository does not grant an additional license.
