# GIS Model for Assessing the Flood Susceptibility of Kazakhstan’s Cities: Terrain, Drainage and Land Use

*ГИС-модель оценки подверженности городов Казахстана наводнениям: рельеф, дренаж и землепользование*

Diploma project · School of Software Engineering · Astana IT University · 2026–2027

The project builds an interpretable model that maps how susceptible districts of Kazakhstan's cities are to flooding, explains which factors drive the risk (SHAP), and lets users compare cities through a web map.

### Links

- **Task board (Taiga):** https://tree.taiga.io/project/yerkosh-flood-susceptibility-kz-diploma/backlog
- **Pre-defense 1 presentation:** [`docs/presentations/pre-defense-1.pdf`](docs/presentations/pre-defense-1.pdf)
- **Documentation:** [`docs/`](docs/)  **Diagrams:** [`diagrams/`](diagrams/)  **Prototype:** [`prototype/`](prototype/)

### Problem, users and expected outcomes

**Problem.** Spring snowmelt floods hit Kazakhstan's cities almost every year; in April 2024 nearly 100,000 people were evacuated across six regions. Residents and planners have no open, city-level map that shows which districts are susceptible and why. Global flood maps are coarse and black-box; local studies stay in papers.

**Target users.** Akimat urban planning departments, emergency services (MES) planners, residents choosing or insuring housing, researchers and students.

**Expected outcomes.** Susceptibility maps (5 classes) for 3-4 cities; per-factor explanation for any location; a city-to-city comparison report; a web prototype with an interactive map; a validated model (AUC and error analysis).

**Scope.** In: susceptibility, 8-10 factors (terrain, drainage, land use), 3-4 cities (candidates: Astana, Petropavl, Atyrau, Oral), open data, web map. Out: real-time forecasting and warnings, hydrodynamic simulation, damage in money. Details: [`docs/project-proposal.md`](docs/project-proposal.md).

### Team

| Member | Group | Role | Main responsibilities |
|---|---|---|---|
| Rakhymbay Yerkebulan | SE-2417 | QA engineer & developer | Data preparation, factor calculation (Python), testing, model validation, CI |
| Tenglesbayev Zhandos | SE-2414 | Developer | Model implementation, susceptibility maps, API and web map |
| Tutkabay Assem | SE-2413 | Analyst & project manager | Literature review, factor weighting, comparative analysis, schedule |

**Supervisor:** Tulebayev Yersultan Bakhytovich, Senior Lecturer

### Repository structure

```
src/        source code: data pipeline, model, API, web client
data/       small sample data and data source descriptions (no large rasters)
docs/       proposal, relevance evidence, literature, comparisons, requirements, plans
diagrams/   system context, use case and component diagrams (editable sources + PNG)
prototype/  UX mockups of key scenarios and draft API
tests/      automated tests (pytest, API and UI tests)
```

### Documentation

| Document | Content |
|---|---|
| [Project proposal](docs/project-proposal.md) | Problem, users, aim, objectives, expected results, scope |
| [Evidence of relevance](docs/relevance-evidence.md) | Survey (n = 22), hypotheses, impact on requirements; [interview guide](docs/interviews/) |
| [Literature review](docs/literature-review.md) | 12 peer-reviewed publications, analysis table, gap |
| [Existing systems](docs/existing-systems.md) | 4 systems × 8 criteria |
| [Technology comparison](docs/technology-comparison.md) | 4 key decisions × 3 alternatives |
| [Requirements](docs/requirements.md) | FR / NFR with MoSCoW priorities and acceptance criteria |
| [Architecture diagrams](diagrams/) | System context, use case, component (draft) |
| [Prototype](prototype/) | Mockups of key scenarios, draft API |
| [Evaluation plan](docs/evaluation-plan.md) | Model metrics, baselines, software testing |
| [Project management](docs/project-management.md) | Roles, milestones, dependencies, risks |
| [Supervisor feedback](docs/supervisor-feedback.md) | Comments and decisions |

### Stack

Python (GDAL, rasterio, geopandas, scikit-learn, SHAP) · QGIS · PostgreSQL + PostGIS · FastAPI · React + Leaflet · pytest, Playwright

### How we work

- Tasks live in [Taiga](https://tree.taiga.io/project/yerkosh-flood-susceptibility-kz-diploma/backlog) (Scrum, 2-week sprints). Every task has an owner, priority, acceptance criteria and a due date.
- Every branch and commit starts with the Taiga task reference `TG-<number>`.
- Branch name: `TG-24-database-schema`. Commit message: `TG-24 Add districts table`.
- The Pull Request description links the Taiga task; the Taiga task gets a comment with the PR link when it moves to «Ожидает проверки».
- No direct pushes to `main`: work in a branch, open a Pull Request, get one review from a teammate, then merge.
- Commit small and often. Each member commits from their own GitHub account.
- Never commit passwords, API keys, tokens or personal data. Large rasters stay out of Git (see `data/README.md`).
- Milestones are tagged: `prob-period-1` (pre-defense 1, as required by the submission form), `pre-defense-2`, `final-pre-defense`. Tags are never moved.

### Use of AI tools

Parts of this stage were prepared with the help of an AI assistant (Claude, Anthropic).

### Status

Current stage: requirements, analysis and design (pre-defense 1, 24 October 2026).

| Done for pre-defense 1 | Next |
|---|---|
| Proposal, survey (n = 22), literature review, existing systems, technology comparison, requirements, diagrams, mockups, evaluation plan | Interviews with 3-5 users (TG-7), clickable Figma prototype (TG-13), AHP weights and city list (TG-16), data collection (TG-18) |

**Known limitations:** the survey sample is mostly Astana students; interviews are not done yet; no runnable code yet (planned from November 2026).

### Setup and testing

Requirements: Python 3.11+. GDAL comes with the `rasterio` wheels, no separate install is needed.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e .                   # makes `python -m pipeline` available

python -m pipeline info --city all # cities, UTM zones and grid sizes
python -m pytest                   # tests (no internet needed)
ruff check .                       # lint
```

Cities and shared settings live in [`config/cities.yaml`](config/cities.yaml). Pipeline steps run per city (`--city petropavl`) or for all cities (`--city all`); see [`src/README.md`](src/README.md).

TG-20 shared-pipeline integration and the Atyrau real pilot are documented in [docs/tg20-pipeline-integration.md](docs/tg20-pipeline-integration.md). The pilot is pending scientific and QGIS acceptance.

### TG-24 PostgreSQL/PostGIS

Versioned schema, safe TG-22 ingestion, administrative point queries and SHAP/class statistics: [setup and architecture](docs/tg24-postgis.md), [verification and benchmark](docs/tg24-verification.md). After preparing a private .env, initialize with: docker compose run --build --rm migrate.

### TG-25 FastAPI

Read-only versioned Cities, Summary, pixel SHAP Explain, Compare and GeoTIFF Export:
[API contract and setup](docs/tg25-api.md), [verification](docs/tg25-verification.md),
[TG-26–31 handoff](docs/tg25-handoff.md). Start locally with
`uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-access-log` after setting a
private SELECT-only `FLOOD_API_DATABASE_URL`. Compose: `docker compose --profile api up --build -d api`.
No real RF results are available yet; the default API reports their absence.

### TG-26 Tile Server

Versioned XYZ PNG tiles, TileJSON, registered layer metadata and five-class legend
are integrated into the same FastAPI service. See [tile contracts and setup](docs/tg26-tile-server.md),
[verification and cold/warm HTTP benchmarks](docs/tg26-verification.md), and
[TG-28/TG-32 handoff](docs/tg26-handoff.md). Real results remain the default;
tile URLs are pinned to the selected immutable run. The server never accepts a client raster URL.

TG-28 Web GIS: React/TypeScript/Leaflet/Vite in src/web. See [architecture and launch](docs/tg28-web-gis.md), [verification](docs/tg28-verification.md) and [handoff](docs/tg28-handoff.md). Default real results only; no mock fallback.
