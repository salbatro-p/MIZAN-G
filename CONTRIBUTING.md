# Contributing to MIZAN

Read [the current state](PROJECT_STATE.md), [requirements](docs/REQUIREMENTS.md), and [validation record](docs/VALIDATION.md) before choosing work. Keep simulation results separate from real model results.

## Local development

Use Python 3.12+ and Node.js 24+. On Windows, run `scripts/setup.ps1` once, then `scripts/check.ps1` after a relevant change. Do not reinstall dependencies merely to begin a new session.

For frontend development after setup:

```powershell
# Terminal 1, repository root
.\scripts\start.ps1

# Terminal 2
cd web
npm run dev
```

Vite's configured proxy connects to the local API. Browser QA scripts require an installed Microsoft Edge and a temporary API service, unless the script explicitly provides its own HTTP fixtures. Use an independent data directory for QA and stop its service when finished.

## Changes and review

- Keep application changes focused; describe the problem, resulting behavior, and validation in the pull request.
- Add regression coverage for a confirmed behavioral defect. Run affected tests first, then broaden only when the change warrants it.
- Update shared configuration cases when changing validation in Python or TypeScript.
- Keep secrets, `.mizan`, dependencies, and temporary files out of commits.
- Retain prior reports as historical evidence. Record skipped checks and unavailable resources explicitly.
- Update the changelog and state when behavior changes. A new package needs a new manifest and archive verification; do not silently reuse the original release's verification claim.

## Current testing boundaries

The baseline was verified locally on Windows. Docker runtime acceptance, real model inference, Linux/WSL, and the official evaluator are not verified. Never label mock-based tests or SIMULATION as proof of those capabilities.

This initial repository preparation does not install or enable an automatic GitHub Actions workflow. Local validation is documented; remote CI can be added and verified separately.
