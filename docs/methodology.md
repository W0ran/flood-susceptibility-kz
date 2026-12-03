# Methodology, Methods and Approach of the Work

Taiga: #61 «Раздел "Methodology, Methods and Approach of the Work"». Supervisor task 4.

This section explains **how** the project is carried out: the overall research and development methodology, the specific methods and techniques, and the sequence of practical steps. Every choice is linked to the project objectives (O1–O7, see [project proposal](project-proposal.md)) and requirements ([requirements](requirements.md)).

## 1. Methodology

The project builds a software artefact (a GIS model with a web map) **and** answers research questions about it (how accurate is it, which factors drive flood susceptibility in Kazakh cities, does a model trained in one city work in another). We therefore combine three methodologies, each for the part it fits best.

| Methodology | Used for | Why it fits |
|---|---|---|
| **Design Science Research (DSR)** (Hevner et al., 2004; Peffers et al., 2007) | Overall frame of the diploma | DSR is the standard methodology for research whose outcome is a purposeful IT artefact that solves a real problem and is evaluated rigorously. Our problem (no open, explainable, city-level flood information) and our artefact (model + web map) match this definition. |
| **Quantitative experimental research** | Building and evaluating the models | Model quality is measured, not argued: models are compared on the same data under controlled conditions (same factors, same spatial splits, same metrics) against explicit baselines. |
| **Scrum** (Schwaber & Sutherland, 2020) | Organising the team's work | Two-week sprints with a backlog in Taiga fit a 3-person student team working alongside studies and jobs; work is visible to the supervisor and committee; every task is traceable to a branch, a pull request and a review. |

### Mapping to the DSR process (Peffers et al., 2007)

| DSR activity | What we do | Output | Status |
|---|---|---|---|
| 1. Identify problem and motivate | Spring 2024 floods, survey of 22 respondents, literature gap | [relevance evidence](relevance-evidence.md), [literature review](literature-review.md) | Done |
| 2. Define objectives of a solution | Functional and non-functional requirements with acceptance criteria | [requirements](requirements.md) | Done |
| 3. Design and development | Data pipeline, factors, models, API, web map | `src/`, [architecture](../diagrams/) | In progress |
| 4. Demonstration | MVP for Petropavl, then all four cities; clickable prototype | Maps, prototype, IEEE DG 2027 paper | Planned (Dec 2026) |
| 5. Evaluation | Model metrics vs baselines, transfer between cities, software tests, usability (SUS) | [evaluation plan](evaluation-plan.md) | Planned (Jan–Mar 2027) |
| 6. Communication | Pre-defenses, conference paper, diploma text | Presentations, paper, thesis | Ongoing |

## 2. Methods

### 2.1 Problem analysis and requirements

| Method | Purpose | Details | Objective |
|---|---|---|---|
| Structured literature review | Know existing approaches and their limits | 26 peer-reviewed publications, analysis table, comparison of approaches, gap | O1 |
| Comparison of existing systems | Show why a new solution is needed | 4 systems × 8 criteria | O1 |
| Online survey | Confirm the need and user priorities | Google Forms, 14 questions, n = 22 | O2 |
| Semi-structured interviews | Check assumptions about planners and MES | 3–5 interviews, guide and protocol in `docs/interviews/` | O2 |
| Requirements engineering (MoSCoW) | Fix scope and acceptance criteria | FR1–FR8, NFRs with measurable criteria | O2, O7 |
| System modelling | Agree on structure before coding | System context, use case and component diagrams (Mermaid) | O7 |

### 2.2 Geospatial data processing

| Method | Purpose | Details | Objective |
|---|---|---|---|
| Study area definition | Same rules for every city | Urban extent + 5 km analysis area; + 20 km processing area for hydrology; buffers in UTM ([study areas](study-areas.md)) | O3 |
| Open data collection | Inputs for factors | Copernicus DEM, ESA WorldCover, OpenStreetMap, SoilGrids, TerraClimate ([data catalog](data-catalog.md)) | O3 |
| Raster harmonisation | Make layers comparable cell by cell | One 30 m grid per city in its UTM zone; mode resampling for land cover, bilinear for continuous layers | O3 |
| Terrain and hydrological analysis | Compute conditioning factors | Elevation, slope, curvature, Topographic Wetness Index (Beven & Kirkby, 1979), Height Above Nearest Drainage (Nobre et al., 2011), distance to river, drainage density, land cover, soil texture, snow water equivalent | O3 |
| Multicollinearity check | Keep factors independent | Variance inflation factor (VIF) and correlation matrix; factors with VIF > 10 are dropped or merged | O3 |

### 2.3 Flood inventory (training and test labels)

| Method | Purpose | Details | Objective |
|---|---|---|---|
| Sentinel-1 SAR change detection | Map where water was in spring 2024 | Backscatter of the flood window (April–May 2024) compared with a dry reference (Aug–Oct 2023) in Google Earth Engine (DeVries et al., 2020) | O4 |
| Permanent water masking | Keep only flood water | JRC Global Surface Water removes rivers and lakes that are always wet | O4 |
| Cross-check with independent sources | Trust the labels | Comparison with published maps of the 2024 floods near Atyrau and in the Zhem basin (Laiskhanov et al., 2025) and official reports | O4 |
| Balanced sampling | Create the training set | Equal numbers of flood and non-flood points inside the analysis area, minimum distance between points | O4 |

### 2.4 Modelling and explanation

| Method | Role | Why | Objective |
|---|---|---|---|
| Analytic Hierarchy Process (Saaty, 1990) | Baseline 1 | Transparent expert weighting, needs no inventory; consistency ratio < 0.1 | O5 |
| Frequency Ratio | Baseline 2 | Simple statistical model, explainable per factor class | O5 |
| Global flood hazard maps (JRC, Aqueduct) | Baseline 3 | Shows the added value over existing products | O6 |
| Random Forest (Breiman, 2001) | Main model | Strong accuracy on tabular data, robust to noise, few assumptions | O5 |
| Gradient boosting (XGBoost; Chen & Guestrin, 2016) | Challenger model | Often the most accurate in recent comparisons; checked against RF | O5 |
| SHAP (Lundberg & Lee, 2017) | Explanation | Additive contribution of every factor for every cell; basis of the "why" panel (FR2) | O5, O7 |

### 2.5 Evaluation

| Method | What it shows | Target / rule | Objective |
|---|---|---|---|
| Spatially blocked cross-validation (Roberts et al., 2017; Ploton et al., 2020) | Honest accuracy without spatial leakage | Blocks of several km; train and test never share a block | O6 |
| Classification metrics | Quality of the models | AUC-ROC ≥ 0.80, F1 ≥ 0.75, Cohen's Kappa | O6 |
| Agreement with the 2024 flood | Usefulness of the map | ≥ 70% of flooded area in High / Very high classes | O6 |
| Transfer test | Generalisation | Train on one city, test on another | O6 |
| Explanation stability | Trust in SHAP | Rank correlation of factor importance ≥ 0.8 over 10 bootstrap retrains | O6 |
| Sensitivity analysis | Robustness of AHP | Class map changes ≤ 15% when weights change ±20% | O6 |

### 2.6 Software engineering and testing

| Method | Purpose | Details | Objective |
|---|---|---|---|
| Version control with review | Traceable individual contribution | GitHub, task ID in every branch and commit, pull request + one review, tags per pre-defense | O7 |
| Automated testing | Correctness of pipeline and API | pytest (pipeline, API contracts), Playwright (end-to-end UI), CI on every pull request | O7 |
| Usability testing | Can non-experts use it | 5+ users, 3 tasks, System Usability Scale (Brooke, 1996): SUS ≥ 70, answer in ≤ 60 s | O7 |

## 3. Approach of the work

The work runs in stages. Each stage has one clear output, and a stage starts only when the outputs it depends on exist. Stages map to epics in Taiga (Э0–Э10).

```mermaid
flowchart LR
    E0["Э0 Analysis & design<br/>(done, pre-defense 1)"] --> E1["Э1 Study areas &<br/>data collection"]
    E1 --> E2["Э2 Flood inventory<br/>Sentinel-1 2024"]
    E1 --> E3["Э3 Factors<br/>terrain · drainage · land use"]
    E2 --> E4["Э4 MVP: Petropavl<br/>models + SHAP"]
    E3 --> E4
    E4 --> E5["Э5 IEEE DG 2027 paper"]
    E4 --> E6["Э6 All cities,<br/>transfer, comparison"]
    E6 --> E7["Э7 Storage & API"]
    E7 --> E8["Э8 Web client"]
    E9["Э9 Testing, CI, SUS<br/>(throughout)"] -.-> E8
    E10["Э10 Report, literature,<br/>defenses (throughout)"] -.-> E6
```

| Stage | Period | Practical steps | Output |
|---|---|---|---|
| Э0 Analysis and design | Sep – Oct 2026 | Survey, literature, comparisons, requirements, diagrams, mockups, evaluation plan | Pre-defense 1 materials (tag `prob-period-1`) |
| Э1 Study areas and data | Dec 2026 | Define analysis and processing areas; download DEM, land cover, OSM, soil, climate; align to 30 m grid; data catalog | `data/aoi/`, aligned rasters, [data catalog](data-catalog.md) |
| Э2 Flood inventory | Dec 2026 | Sentinel-1 change detection, permanent water removal, cross-check, point sampling | Flood masks and labelled points per city |
| Э3 Factors | Dec 2026 | Compute 8–10 factors, VIF check, raster tests | Factor stack per city |
| Э4 MVP (Petropavl) | Dec 2026 | AHP, FR, RF / XGBoost with spatial CV; SHAP; 5-class map; metrics table | First results for the paper |
| Э5 Paper | until 17 Dec 2026 | Write and submit to IEEE DG 2027 | Submitted paper |
| Э6 All cities | Jan 2027 | Repeat for Oral, Kulsary, Atyrau; transfer test; compare SHAP across cities and with global maps | City comparison |
| Э7 Storage and API | Jan – Feb 2027 | PostGIS / COG, FastAPI, tiles, export | Working API |
| Э8 Web client | Feb – Mar 2027 | Map, "why" panel, comparison, search, languages, mobile | Web prototype (pre-defense 2) |
| Э9 Testing and evaluation | throughout, peak Feb – Mar 2027 | Unit, contract, end-to-end tests in CI; usability test with SUS | Test reports |
| Э10 Report and defenses | throughout | Literature, DOCX report, thesis, presentations | Diploma documents |

**Why this order.** Data and labels come first because every later result depends on them; the model is built for one city before scaling, so problems are found early and the first results are available for the paper; the API and web map come after the model because they only display its outputs. Testing and documentation run alongside, so they are not left for the end.

## 4. Justification summary

| Objective | Main methods | Evidence of success |
|---|---|---|
| O1 Review methods, data and systems | Literature review, system comparison | 26 publications, gap stated |
| O2 Confirm need and requirements | Survey, interviews, MoSCoW | Verified findings, requirements with criteria |
| O3 Collect data, build factors | GIS processing, common grid, VIF | Factor stack per city, data catalog |
| O4 Flood inventory | Sentinel-1 change detection, permanent water mask | Flood masks checked against reports |
| O5 Models and explanations | AHP, FR, RF / XGBoost, SHAP | Trained models, per-cell explanations |
| O6 Validate and compare cities | Spatial CV, metrics, transfer, baselines | AUC ≥ 0.80, ≥ 70% agreement with 2024 flood |
| O7 Web prototype | Requirements, diagrams, testing, SUS | Working prototype, tests in CI, SUS ≥ 70 |

## References (methods)

- Beven, K. J., & Kirkby, M. J. (1979). A physically based, variable contributing area model of basin hydrology. *Hydrological Sciences Bulletin*, 24(1), 43–69.
- Breiman, L. (2001). Random forests. *Machine Learning*, 45(1), 5–32.
- Brooke, J. (1996). SUS: A "quick and dirty" usability scale. In *Usability Evaluation in Industry* (pp. 189–194). Taylor & Francis.
- Chen, T., & Guestrin, C. (2016). XGBoost: A scalable tree boosting system. *Proceedings of the 22nd ACM SIGKDD Conference on Knowledge Discovery and Data Mining*, 785–794.
- DeVries, B., et al. (2020). Rapid and robust monitoring of flood events using Sentinel-1 and Landsat data on the Google Earth Engine. *Remote Sensing of Environment*, 240, 111664.
- Hevner, A. R., March, S. T., Park, J., & Ram, S. (2004). Design science in information systems research. *MIS Quarterly*, 28(1), 75–105.
- Laiskhanov, S., et al. (2025). Geo-ecological analysis of the causes and consequences of flooding in the Western Region of Kazakhstan. *Urban Science*, 9(1), 20.
- Lundberg, S. M., & Lee, S.-I. (2017). A unified approach to interpreting model predictions. *Advances in Neural Information Processing Systems 30*.
- Nobre, A. D., et al. (2011). Height Above the Nearest Drainage – a hydrologically relevant new terrain model. *Journal of Hydrology*, 404(1–2), 13–29.
- Peffers, K., Tuunanen, T., Rothenberger, M. A., & Chatterjee, S. (2007). A design science research methodology for information systems research. *Journal of Management Information Systems*, 24(3), 45–77.
- Ploton, P., et al. (2020). Spatial validation reveals poor predictive performance of large-scale ecological mapping models. *Nature Communications*, 11, 4540.
- Roberts, D. R., et al. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography*, 40(8), 913–929.
- Saaty, T. L. (1990). How to make a decision: The analytic hierarchy process. *European Journal of Operational Research*, 48(1), 9–26.
- Schwaber, K., & Sutherland, J. (2020). *The Scrum Guide*. scrumguides.org.
