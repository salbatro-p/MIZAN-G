# GitHub publication preparation

Prepared on **2026-10-25** for the connected account **salbatro-p**.

## Contents and provenance

This checkout derives from the verified MIZAN **0.2.1** local source release. Application code, tests, prompts, configuration, and lockfiles are unchanged. Repository additions are the GitHub README, preserved local README, SVG banner, contributor guidance, issue/PR templates, and Git/editor housekeeping.

The original release archive SHA-256 is:

```text
8dc72131ff200326a5f9a0c69552367db33157fde148ace09d6714d46a4446fc
```

Original release metadata is retained in `releases/v0.2.1/`. It describes the original source archive, not this checkout's presentation additions. The root `SOURCE_MANIFEST.json` describes this prepared checkout, excluding itself and Git metadata. Git preserves source bytes without automatic line-ending conversion so these hashes remain reproducible after checkout.

The built frontend is intentionally excluded from Git. `scripts/setup.ps1` builds it from the preserved source and lockfile. The original local archive still includes its verified build. User databases, `.mizan`, local rollback data, dependencies, credentials, and scratch files are not part of this checkout.

Reports are preserved historical fixture evidence, and may contain the local paths where they were produced. The original archive and rollback directories referenced in older notes remain local to the delivery environment; they are not uploaded private user data. The original `README.md` is retained as `README_LOCAL_AR.md`.

## Validation and publication status

Local application results are recorded in `../reports/validation-v0.2.1.json`. GitHub preparation did not change runtime behavior and does not claim new remote CI results. The prepared source is also checked against the original manifest for unchanged code and tested with the relocated offline smoke script using already-installed dependencies.

The repository was prepared locally on 2026-10-25. On 2026-10-26, access was confirmed to the empty private repository [salbatro-p/MIZAN-G](https://github.com/salbatro-p/MIZAN-G). This snapshot is prepared for its initial publication. The publication check compares every remote file's Git blob hash with this checkout; its final result is saved separately in the local delivery directory as `MIZAN-GitHub-PUBLICATION.json`. This document alone is not proof of a completed upload.

No license was added, and no automatic workflow, public hosting, external collaborators, or model downloads were enabled.
