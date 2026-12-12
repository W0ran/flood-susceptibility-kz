# TG-20 publication order

Publish only after the shared PR #15-18 stack is accepted and the clean base
contains the original TG-20 implementation (24c37ee or its accepted equivalent).
No publication operation has been performed.

## Commits to transfer, in order

1. `f8efc66366056e65f6dd228d3dea815fa4153b81` - TG-20: integrate inventory with shared city pipeline
2. `9150c060e3678dceb8ad57fdbd730f09b87303b8` - TG-20: add reproducible SAR and optical diagnostics
3. `78451dd87c32aa907db608207a522387b2a5d7b3` - TG-20: add conservative Copernicus GFM reference checks
4. The documentation commit carrying this file and the updated file allowlist.

## Exclude from publication

- `541e58183ca31b2bcddd83aea4b204cbdad59702`: complete local safety snapshot, not a development patch.
- `6bf636e79ab471d3215bf846b6485318a07401bd`: aggregate prerequisite import of colleagues' existing code.
- The 23 original shared commits must enter through their own PR/review history,
  not through another copy of their patch under TG-20.

## Exact paths

Core integration, diagnostic and GFM path lists are in
[the commit plan](tg20-integration-commit-plan.md).
[The allowlist](tg20-commit-files.txt) contains their union plus this final
documentation commit. `git show --format=fuller --name-only <SHA>` is authoritative
for each committed patch. The final local JSON manifest also records the exact
SHA and paths of all four own commits, including the documentation commit.

## Review boundary

Keep PR #22, main, TG-21 and the colleagues' branches unchanged until separate
publication authorization. Prefer clean transfer after the common stack is merged;
choose an update to #22 only if it remains the agreed review vehicle, otherwise
use a new draft PR. No duplicate shared-code import, blind force-push or merge.
Flood-label scientific acceptance remains separate from code review.
