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
| 4. Demonstration | MVP for Petropavl, Kulsary and Atyrau, then Oral; clickable prototype | Maps, prototype, IEEE DG 2027 paper | Planned (Dec 2026) |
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
| Study area definition | Same rules for every city | `config/cities.yaml` is the authoritative source. Analysis area = urban extent + 5 km by default, **12 km for Kulsary** (the Zhem flows about 11 km from the town); processing area = urban extent + 20 km for hydrology; buffers in metres in the city's UTM zone ([study areas](study-areas.md)) | O3 |
| Open data collection | Inputs for factors | Copernicus DEM (≈ 30 m), ESA WorldCover (10 m), OpenStreetMap (vector), SoilGrids (250 m), TerraClimate v1.1 (≈ 4 km) ([data catalog](data-catalog.md)) | O3 |
| Raster harmonisation | Make layers comparable cell by cell | One 30 m grid per city in its UTM zone; mode resampling for land cover, bilinear for continuous layers. Resampling to 30 m does not add detail: soil and climate keep their original 250 m and 4 km information | O3 |
| Terrain and hydrological analysis | Compute conditioning factors | Elevation, slope, curvature, Topographic Wetness Index (Beven & Kirkby, 1979), Height Above Nearest Drainage (Nobre et al., 2011), distance to river, drainage density, land cover, soil texture, snow water equivalent | O3 |
| Multicollinearity check | Keep factors independent | Variance inflation factor (VIF) and correlation matrix; factors with VIF > 10 are dropped or merged | O3 |

### 2.3 Flood inventory (training and test labels)

| Method | Purpose | Details | Objective |
|---|---|---|---|
| Sentinel-1 SAR change detection | Map where water was in spring 2024 | Backscatter of the flood window (April–May 2024) compared with a dry reference (Aug–Oct 2023) in Google Earth Engine (DeVries et al., 2020) | O4 |
| Copernicus GFM | Reference and fallback | Observed flood extent per Sentinel-1 scene (20 m). GFM is derived from the same Sentinel-1 images, so it is a **reference product, not independent ground truth** | O4 |
| Permanent water masking | Keep only flood water | JRC Global Surface Water (and the GFM reference water layer) removes rivers and lakes that are always wet | O4 |
| Independent cross-check | Trust the labels | Optical images (Sentinel-2, Landsat) on clear days; for Kulsary and the lower Zhem the Sentinel-2 based analysis of Laiskhanov et al. (2025, *Urban Science*); for Atyrau city the separate Sentinel-2 mapping of the flood near Atyrau by Laiskhanov, Sharapkhanova & Nurmagambetuly (2025, *Journal of Geography and Environmental Management*); each source is used only for the area and dates it covers | O4 |
| Sampling | Create the training set | Balanced flood / non-flood points from **eligible** cells only (see below), minimum distance between points | O4 |

**Label eligibility.** A cell is used only if its state in spring 2024 is known:

- *Candidate flood*: detected as water by at least one method in the flood window and not permanent water. It becomes an **accepted positive** only after the checks below.
- *Accepted negative*: observed in the flood window (covered by at least one valid image), not detected as water, not permanent water, and outside exclusion masks (radar shadow, layover, dense urban areas where radar is unreliable, GFM exclusion layer).
- *Unknown*: no valid observation, NoData, outside the image footprint, or in an exclusion mask. **Unknown cells are never used as negatives.**
- *Permanent water*: excluded from both classes.

**Coverage requirement before sampling.** For each city, at least one valid observation near the flood peak must cover the analysis area; the share of the analysis area that is unknown is reported. A city enters model training only if its accepted positives pass a visual check against optical images or reports.

**MVP feasibility.** Sentinel-1 coverage in spring 2024 differs strongly between cities (checked 9.12.2026): Kulsary 5 and Atyrau 9 scenes; **Petropavl 1 scene (17.04), Oral none**. FR and RF experiments for a city are run only when its labels pass the rules above. For Petropavl, alternatives are being checked (the single Sentinel-1 scene, ALOS-2 maps from Sentinel Asia, optical images); if they fail, Petropavl uses only the AHP baseline in the MVP and joins the trained models later. Oral follows in January.

### 2.4 Modelling and explanation

| Method | Role | Why | Objective |
|---|---|---|---|
| Analytic Hierarchy Process (Saaty, 1990) | Baseline 1 | Transparent expert weighting; the only model that can be built without a flood inventory (needs approved expert weights, consistency ratio < 0.1); an inventory is still needed to evaluate it | O5 |
| Frequency Ratio | Baseline 2 | Simple statistical model, explainable per factor class; class ratios are estimated from accepted flood labels of the training partition only | O5 |
| Global flood hazard maps (JRC v2.1, Aqueduct v2) | External comparison | Products made by others, not trained by us. Compared on the same hold-out cells: the 100-year return period depth (> 0 m = hazard) as a binary map, resampled to the 30 m grid by nearest neighbour; reported as AUC where a continuous depth exists and as F1 / share of the 2024 flood covered | O6 |
| Random Forest (Breiman, 2001) | Main model | Strong accuracy on tabular data, robust to noise, few assumptions. Its output is a classification score, not a calibrated flood probability; it is shown as five susceptibility classes | O5 |
| Gradient boosting (XGBoost; Chen & Guestrin, 2016) | Challenger model | Often the most accurate in recent comparisons; checked against RF | O5 |
| SHAP (Lundberg & Lee, 2017) | Explanation | TreeSHAP on the RF score (probability output); background = a sample of training cells; per-cell values for the "why" panel (FR2) and mean absolute values per city. SHAP explains the **model**, not physical causes | O5, O7 |

### 2.5 Evaluation

**Data split (fixed before any model is fitted).**

1. **Outer spatial hold-out.** The eligible cells of each city are divided into spatial blocks (size chosen from the range of spatial autocorrelation of the factors, at least several km; Roberts et al., 2017). About 30% of the blocks form the **test partition**, the rest the training partition. The same block assignment, with a stored seed and block IDs, is used for AHP, FR, RF and the external products. A buffer of one block width separates test blocks from training cells where the data allow.
2. **Inner spatial cross-validation** inside the training partition only, for model selection and hyperparameters (RF / XGBoost).
3. **Training-only fitting** of everything that learns from data: feature selection (VIF), imputation, FR class statistics, class boundaries of the 5-class map and any decision threshold.
4. The test partition is used **once**, for the final numbers, and is never changed. If a target is missed, the result is reported and analysed; the test set is not modified to reach it.
5. **Transfer protocol (frozen):** a model trained on all eligible cells of city A is applied unchanged to the test partition of city B.

Spatial blocking reduces but does not remove spatial dependence (Ploton et al., 2020); remaining autocorrelation is reported.

**Model type.** One model per city for the MVP; a pooled model of several cities is compared in January.

| Method | What it shows | Target / rule | Objective |
|---|---|---|---|
| Classification metrics, RF (TG-23) | Quality of the main model | **RF acceptance targets: AUC-ROC ≥ 0.80, F1 ≥ 0.75** on the test partition; Cohen's Kappa reported | O6 |
| Classification metrics, AHP and FR | Comparison with the main model | No acceptance target; AUC from the continuous index; F1 and Kappa at a threshold chosen on the training partition (Youden index) and then fixed | O6 |
| Agreement with the 2024 flood | Usefulness of the map | ≥ 70% of accepted flood area of the test partition in High / Very high classes | O6 |
| Transfer test | Generalisation | Frozen protocol above; reported, no target | O6 |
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
    E2 --> E4["Э4 MVP: Petropavl, Kulsary, Atyrau<br/>models + SHAP"]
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
| Э4 MVP (Petropavl, Kulsary, Atyrau) | Dec 2026 | AHP for all three; FR, RF / XGBoost where labels pass the eligibility rules (Kulsary, Atyrau first); spatial hold-out and CV; SHAP; 5-class map; metrics table | First results for the paper |
| Э5 Paper | until 17 Dec 2026 | Write and submit to IEEE DG 2027 | Submitted paper |
| Э6 All cities | Jan 2027 | Add Oral and the trained models for Petropavl if labels allow; transfer test; compare SHAP across cities and with global maps | City comparison |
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
| O4 Flood inventory | Sentinel-1 change detection, GFM reference, permanent water mask, eligibility rules | Accepted labels per city, checked against optical images or reports |
| O5 Models and explanations | AHP, FR, RF / XGBoost, SHAP | Trained models, per-cell explanations |
| O6 Validate and compare cities | Spatial hold-out + inner spatial CV, metrics, transfer, baselines | RF: AUC ≥ 0.80, F1 ≥ 0.75; ≥ 70% agreement with the 2024 flood |
| O7 Web prototype | Requirements, diagrams, testing, SUS | Working prototype, tests in CI, SUS ≥ 70 |

## References (methods)

- Beven, K. J., & Kirkby, M. J. (1979). A physically based, variable contributing area model of basin hydrology. *Hydrological Sciences Bulletin*, 24(1), 43–69.
- Breiman, L. (2001). Random forests. *Machine Learning*, 45(1), 5–32.
- Brooke, J. (1996). SUS: A "quick and dirty" usability scale. In *Usability Evaluation in Industry* (pp. 189–194). Taylor & Francis.
- Chen, T., & Guestrin, C. (2016). XGBoost: A scalable tree boosting system. *Proceedings of the 22nd ACM SIGKDD Conference on Knowledge Discovery and Data Mining*, 785–794.
- DeVries, B., et al. (2020). Rapid and robust monitoring of flood events using Sentinel-1 and Landsat data on the Google Earth Engine. *Remote Sensing of Environment*, 240, 111664.
- Hevner, A. R., March, S. T., Park, J., & Ram, S. (2004). Design science in information systems research. *MIS Quarterly*, 28(1), 75–105.
- Laiskhanov, S., et al. (2025). Geo-ecological analysis of the causes and consequences of flooding in the Western Region of Kazakhstan. *Urban Science*, 9(1), 20. (Zhem basin and Kulsary.)
- Laiskhanov, S., Sharapkhanova, Zh., & Nurmagambetuly, Zh. (2025). Geographical analysis of the flooding situation near Atyrau during the spring flood. *Journal of Geography and Environmental Management*, 76(1). doi:10.26577/JGEM20257619
- Lundberg, S. M., & Lee, S.-I. (2017). A unified approach to interpreting model predictions. *Advances in Neural Information Processing Systems 30*.
- Nobre, A. D., et al. (2011). Height Above the Nearest Drainage – a hydrologically relevant new terrain model. *Journal of Hydrology*, 404(1–2), 13–29.
- Peffers, K., Tuunanen, T., Rothenberger, M. A., & Chatterjee, S. (2007). A design science research methodology for information systems research. *Journal of Management Information Systems*, 24(3), 45–77.
- Ploton, P., et al. (2020). Spatial validation reveals poor predictive performance of large-scale ecological mapping models. *Nature Communications*, 11, 4540.
- Roberts, D. R., et al. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography*, 40(8), 913–929.
- Saaty, T. L. (1990). How to make a decision: The analytic hierarchy process. *European Journal of Operational Research*, 48(1), 9–26.
- Schwaber, K., & Sutherland, J. (2020). *The Scrum Guide*. scrumguides.org.
