# TG-20 local commits and publication file plan

Local commits are complete for core integration, SAR/optical diagnostics and GFM.
The documentation commit carrying this file completes the saved work.
No push, merge, PR/Taiga update or protected-branch change is authorized/performed.

## Source history and safety snapshot

- Safety branch: `codex/TG-20-integration-backup-20261208`, commit `541e58183ca31b2bcddd83aea4b204cbdad59702`.
- The safety snapshot preserves the reviewed 61-file mixed worktree based on TG-20 `24c37ee`.
- It excludes ignored satellite data and is not for publication.
- Original shared-history branch: `codex/TG-20-pr15-18-history` at `6b41bece5b47f07dcece997d53dfd062a0eee406`.
- All 23 original PR #15-18 commits retain their original SHA, author and dates.
- Local prerequisite import: `6bf636e79ab471d3215bf846b6485318a07401bd` (38 paths).
- This aggregate import explicitly attributes the implementation to Yerkebulan.
- It exists only to make the local TG-20 branch self-contained; do not publish/cherry-pick it.
- Current branch retains the original main/TG-20 history; no reset/rebase/merge was performed.

## Own publication commits and exact files

### TG-20: integrate inventory with shared city pipeline

Commit: `f8efc66366056e65f6dd228d3dea815fa4153b81`

- `.gitignore`
- `config/inventory.yaml`
- `docs/tg20-pipeline-integration.md`
- `requirements.txt`
- `src/README.md`
- `src/pipeline/__main__.py`
- `src/pipeline/config.example.yaml`
- `src/pipeline/download_dem.py`
- `src/pipeline/flood_inventory.py`
- `src/pipeline/flood_optical.py`
- `src/pipeline/inventory.py`
- `src/pipeline/inventory_review.py`
- `tests/pipeline/test_cli.py`
- `tests/pipeline/test_config.py`
- `tests/pipeline/test_flood_inventory.py`
- `tests/pipeline/test_inventory.py`

### TG-20: add reproducible SAR and optical diagnostics

Commit: `9150c060e3678dceb8ad57fdbd730f09b87303b8`

- `docs/atyrau-pilot-2026-12-08.md`
- `docs/tg20-sar-optical-diagnostics.md`
- `src/pipeline/inventory_diagnostic_analysis.py`
- `src/pipeline/inventory_diagnostic_evidence.py`
- `src/pipeline/inventory_diagnostic_maps.py`
- `src/pipeline/inventory_diagnostics.py`
- `tests/pipeline/test_inventory_diagnostics.py`

### TG-20: add conservative Copernicus GFM reference checks

Commit: `78451dd87c32aa907db608207a522387b2a5d7b3`

- `docs/tg20-gfm-availability.md`
- `src/pipeline/gfm_reference.py`
- `tests/pipeline/test_gfm_reference.py`

### Publication/provenance documentation

This final documentation commit contains the following files. Its exact identity
is recorded by Git and the final local publication manifest (a self-hash cannot
be embedded in its own committed content).

- `README.md`
- `docs/README.md`
- `docs/tg20-commit-files.txt`
- `docs/tg20-integration-commit-plan.md`
- `docs/tg20-publication-plan.md`

`docs/tg20-commit-files.txt` now lists only the own publication paths,
not the 38-path shared prerequisite. The earlier 61-file snapshot allowlist is
preserved verbatim on the safety branch and in the ignored pre-commit manifest.

## Publication strategy

Prefer transferring only the four own commits after the original shared stack
is accepted into main through normal team review. Do not push this entire local
branch as an update to PR #22: it contains the aggregate local prerequisite.

Prepare a clean publication base containing the accepted common stack and the
original TG-20 implementation from `24c37ee` (or its already accepted equivalent).
If TG-20 is not already present, carry that original six-file implementation
once, retaining its authorship, before the four own commits. Resolve dependency
context conflicts using the reviewed final implementation; do not import the
shared stack again.

If PR #22 is still the integration review vehicle, update it only after its base
has been arranged against accepted main and separately authorized. If it has
already been accepted, a new draft PR containing only the own integration
commits is preferable. A dependent draft before the common stack is accepted
would require a jointly agreed base containing both prerequisites; none was created.

## Excluded data and verification

- All pilot01/pilot02 files and prior processed results retain their SHA256.
- All local rasters, training CSVs, diagnostics, PNGs, GFM data and authentication
  material remain outside commits under existing ignore rules.
- The small AOI GeoPackage belongs to the original shared stack, not own publication paths.
- No publication file is over 1 MiB or a satellite raster/training CSV/credential file.
- Pytest before commits: 140 passed; 5 unrelated network tests deselected by shared policy.
- Ruff check and format passed; git diff --check and staged checks passed.
- Scientific acceptance is still pending. Technical publication does not approve labels.
