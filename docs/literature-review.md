# Literature review

Taiga: #8 «Обзор литературы» (first version, pre-defense 1), #60 «Расширить литобзор до 20+ научных статей».

**26 peer-reviewed publications**: 24 journal articles and 2 conference papers (NeurIPS, ISPRS). **17 of 26 are from 2021–2026**, the rest are foundational works (AHP, SHAP, Sentinel-1 flood mapping, spatial validation) that the method depends on. Six publications are about Kazakhstan; two of them study the spring 2024 floods in our cities (Kulsary, Atyrau).

Changes after pre-defense 1: the committee noted that only 5 of 12 sources were from the last five years. 14 publications were added (12 of them from 2021–2026), and the review is now grouped by theme with a comparison of approaches.

Bibliographic data checked against publisher or indexing pages (DOAJ, Springer, MDPI, Elsevier, dblp): first version on 21 October 2026, new entries (marked ★) on 3 December 2026. After the review of PR #19 all records were checked again against Crossref and the publisher pages on 9 December 2026; where a field (pages, issue) is not published, it is left out rather than guessed.

Numbering: references are numbered in the order they first appear in this document. The DOCX report has its own first-appearance numbering; Appendix A of the report maps both.

Scope: this is a focused review of the publications listed here, not a systematic search. Statements about what is missing in the literature refer to these 26 publications.

## 1. Analysis table

### A. Classical and statistical methods

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 1 | Saaty, 1990 | How to make a decision: The analytic hierarchy process | European Journal of Operational Research, 48(1), 9–26. doi:10.1016/0377-2217(90)90057-I | AHP theory | Pairwise comparison gives consistent criteria weights | Weights stay subjective | AHP baseline (expert weights, CR < 0.1) |
| 2 | Rahmati, Pourghasemi & Zeinivand, 2016 | Flood susceptibility mapping using frequency ratio and weights-of-evidence models in the Golastan Province, Iran | Geocarto International, 31(1), 42–70. doi:10.1080/10106049.2015.1041559 | Frequency Ratio, Weights-of-Evidence; Iran | Simple bivariate models reach good accuracy | Ignore interactions between factors | Frequency Ratio baseline |
| 3 | Tehrany, Pradhan & Jebur, 2014 | Flood susceptibility mapping using a novel ensemble weights-of-evidence and support vector machine models in GIS | Journal of Hydrology, 512, 332–343. doi:10.1016/j.jhydrol.2014.03.008 | WoE + SVM ensemble; Malaysia | Ensemble beats single models; factor ranking | Older ML, no explanation of single predictions | Ensemble idea, factor ranking |
| 4 ★ | Singha, Chakraborty, Sahoo, Pham & Xuan, 2025 | A novel framework for flood susceptibility assessment using hybrid analytic hierarchy process-based machine learning methods | Natural Hazards, 121(11), 13765–13810. doi:10.1007/s11069-025-07335-8 | Hybrid AHP + ML | Expert weighting and ML are combined in one framework | Expert part remains subjective; static factors | Supports keeping AHP as a reference next to ML |

### B. Machine learning and ensembles

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 5 | Khosravi et al., 2018 | A comparative assessment of decision trees algorithms for flash flood susceptibility modeling at Haraz watershed, northern Iran | Science of the Total Environment, 627, 744–755. doi:10.1016/j.scitotenv.2018.01.266 | Decision-tree algorithms; Iran | Tree models reach high AUC on flood inventories | One watershed | Tree models for the main model |
| 6 | Pham et al., 2021 | Flood risk assessment using hybrid artificial intelligence models integrated with multi-criteria decision analysis in Quang Nam Province, Vietnam | Journal of Hydrology, 592, 125815. doi:10.1016/j.jhydrol.2020.125815 | Hybrid AI + MCDA; Vietnam | ML susceptibility + MCDA improves risk maps | Complex hybrids are hard to explain | Combining baselines with ML |
| 7 ★ | Pandey et al., 2021 | Flood susceptibility modeling in a subtropical humid low-relief alluvial plain environment: application of novel ensemble machine learning approach | Frontiers in Earth Science, 9, 659296. doi:10.3389/feart.2021.659296 | Bagging ensembles with FR / EBF; Middle Ganga Plain, India; random 70:30 split | Ensembles work in flat floodplains, where elevation differences are small | Random (non-spatial) split; model performance depends on the setting | Flat-terrain setting like Atyrau and Kulsary; we use spatial splits instead |
| 8 ★ | Seydi, Kanani-Sadat, Hasanlou, Sahraei, Chanussot & Amani, 2023 | Comparison of machine learning algorithms for flood susceptibility mapping | Remote Sensing, 15(1), 192. doi:10.3390/rs15010192 | Cascade Forest vs SVM, DT, RF, DNN, LightGBM, XGBoost, CatBoost; 21 factors; two basins in Iran | Systematic comparison of 7+ algorithms on two areas | Flood samples from mixed sources; no explanations per location | List of candidate models and factors; testing on more than one area |
| 9 ★ | Ajin, Costache, Bărbulescu, Fanti & Segoni, 2025 | Flood susceptibility assessment using multi-tier feature selection and ensemble boosting machine learning models | Water, 17(14), 2041. doi:10.3390/w17142041 | AdaBoost, CatBoost, LightGBM, XGBoost + SHAP; Buzău catchment, Romania | CatBoost AUC 0.972; SHAP: slope, distance from rivers, TWI, land cover most important | One catchment; no test of transfer to other areas | Feature selection before modelling; our factor list matches its top factors |

### C. Explainable AI (XAI)

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 10 | Lundberg & Lee, 2017 | A unified approach to interpreting model predictions | Advances in Neural Information Processing Systems 30 (NeurIPS 2017), 4765–4774 | SHAP values | Consistent, additive per-feature attributions for any model | Explains the model, not the real world | Per-factor explanation for every cell |
| 11 ★ | Pradhan, Lee, Dikshit & Kim, 2023 | Spatial flood susceptibility mapping using an explainable artificial intelligence (XAI) model | Geoscience Frontiers, 14(6), 101625. doi:10.1016/j.gsf.2023.101625 | CNN + SHAP; Jinju, South Korea | AUROC 0.884; land use and soil attributes most important; argues that black-box models are rarely used by stakeholders | Explanations shown as plots for experts, not as a tool for residents | Main argument for SHAP; we deliver explanations through a web map |
| 12 ★ | Aydin & Iban, 2023 | Predicting and analyzing flood susceptibility using boosting-based ensemble machine learning algorithms with SHapley Additive exPlanations | Natural Hazards, 116(3), 2957–2991. doi:10.1007/s11069-022-05793-y | NGBoost, LightGBM, CatBoost, RF, GB, XGBoost, AdaBoost + SHAP; 14 factors; Adana, Türkiye | SHAP: low elevation, low slope, closeness to rivers, agriculture, sparse vegetation raise susceptibility | One province; no city comparison | Factor groups and how to read SHAP results |
| 13 ★ | Tella, Pham, Zahidi, Fai & Ibrahim, 2026 | Advancing flood susceptibility mapping with explainable AI: a novel application of Accumulated Local Effects (ALE) | Water Resources Management, 40(4), 140. doi:10.1007/s11269-025-04430-0 (online 18 Feb 2026) | LR, RF, XGBoost + ALE; urban area | Ensembles outperform LR (accuracy 94%, AUC 0.98); ALE shows threshold effects of factors that logistic regression oversimplifies | Single city | ALE as a check of SHAP dependence plots; urban XAI gap |

### D. Remote sensing and flood inventories

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 14 | Twele et al., 2016 | Sentinel-1-based flood mapping: a fully automated processing chain | International Journal of Remote Sensing, 37(13), 2990–3004. doi:10.1080/01431161.2016.1192304 | Sentinel-1 SAR thresholding | Automated SAR flood extents are reliable | Single-image thresholding is sensitive to wind and vegetation | Basis of the flood inventory |
| 15 ★ | DeVries, Huang, Armston, Huang, Jones & Lang, 2020 | Rapid and robust monitoring of flood events using Sentinel-1 and Landsat data on the Google Earth Engine | Remote Sensing of Environment, 240, 111664. doi:10.1016/j.rse.2020.111664 | Multi-temporal Sentinel-1 change detection + historical Landsat water, in Earth Engine | Change detection against a reference period maps floods fast and robustly; permanent water is removed with historical data | Needs a clean reference period; urban areas remain hard | Our Sentinel-1 method in TG-20 (reference 2023 → flood 2024, permanent water removed) |
| 16 | Bentivoglio et al., 2022 | Deep learning methods for flood mapping: a review of existing applications and future research directions | Hydrology and Earth System Sciences, 26, 4345–4378. doi:10.5194/hess-26-4345-2022 | Review | Deep models rarely explain their results | Review, no new model | Justifies the interpretability focus |

### E. Validation and limits of ML susceptibility studies

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 17 ★ | Ploton et al., 2020 | Spatial validation reveals poor predictive performance of large-scale ecological mapping models | Nature Communications, 11, 4540. doi:10.1038/s41467-020-18321-y | Random vs spatial cross-validation; forest biomass mapping | Validation that ignores spatial structure gives over-optimistic accuracy; spatial validation can show near-zero real predictive power | Different domain (ecology) | Spatially blocked validation of all our models |
| 18 ★ | Pourzangbar, Oberle, Kron & Franca, 2025 | Analysis of the utilization of machine learning to map flood susceptibility | Journal of Flood Risk Management, 18(2), e70042. doi:10.1111/jfr3.70042 | Critical review of ML flood susceptibility studies | Few studies test generalisation; tree models may overfit on scarce data; snowmelt and other factors are often missing; interpretability is limited | Review | Checklist of weaknesses we address: transfer test, snowmelt factor, explanations |

### F. Global context and exposure

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 19 | Tellman et al., 2021 | Satellite imaging reveals increased proportion of population exposed to floods | Nature, 596, 80–86. doi:10.1038/s41586-021-03695-w | MODIS, 2000–2018, global | Share of population exposed to floods grew 20–24% | 250 m, global | Motivation: rising exposure |
| 20 | Ward et al., 2015 | Usefulness and limitations of global flood risk models | Nature Climate Change, 5, 712–715. doi:10.1038/nclimate2742 | Global flood models | Global models are good for screening, too coarse for local decisions | Perspective paper | Why a local model; global maps as a baseline |

### G. Kazakhstan

| # | Authors, year | Title | Source | Method / data / area | Key finding | Limitation | What we use |
|---|---|---|---|---|---|---|---|
| 21 | Apshikur, Kurmangaliyev, Goltsev, Alimkulov & Kapasov, 2023 | The method of multi-criteria analysis for determining the flood-hazardous area and the development of protective structures | International Archives of the Photogrammetry, Remote Sensing and Spatial Information Sciences, XLVIII-5/W2-2023, 9–17. doi:10.5194/isprs-archives-XLVIII-5-W2-2023-9-2023 | GIS multi-criteria analysis; Ust-Kamenogorsk | MCA identifies flood-hazardous zones of a Kazakh city | Expert weights, one city | Kazakhstan context, factor choice |
| 22 | Makhmudova, Alimkulov, Mussina, Talipova, Birimbayeva, Baspakova, Abdullayeva, Imamova, Zagidullina, Birimbayev, Ibrayev, Li & Alzhanov, 2026 | Modeling flood-prone areas using statistical and GIS approaches: insights from the Yertis River basin, Kazakhstan | Environments, 13(6), 303. doi:10.3390/environments13060303 | DEM-based statistical / GIS scenarios; Yertis basin | Flood-prone zones of cities along the Yertis | No ML, no explanation per location | Validation context for KZ cities |
| 23 ★ | Laiskhanov, Sharapkhanova, Myrzakhmetov, Levin, Taukebayev, Nurmagambetuly & Kaster, 2025 | Geo-ecological analysis of the causes and consequences of flooding in the Western Region of Kazakhstan | Urban Science, 9(1), 20. doi:10.3390/urbansci9010020 | Kazhydromet station and gauge data, Copernicus imagery, NDVI / NDWI; Zhem basin incl. **Kulsary** | The 2024 flood was driven by heavy winter precipitation, deep snow cover and rapid spring warming | Descriptive, no susceptibility model | Causes of the 2024 Kulsary flood; snow water equivalent as a factor |
| 24 ★ | Laiskhanov, Sharapkhanova & Nurmagambetuly, 2025 | Geographical analysis of the flooding situation near Atyrau during the spring flood | Journal of Geography and Environmental Management, 76(1) (in Kazakh, published 25 Mar 2025; pages not listed in Crossref). doi:10.26577/JGEM20257619 | Gauge data, Sentinel-2A mapping in ArcGIS Pro; **Atyrau**, spring 2024 | Maps the spatial extent of the 2024 flood around Atyrau and its climatic, terrain and human drivers | Optical imagery (clouds); no predictive model | Reference flood extent for checking our Atyrau masks |
| 25 ★ | Rakhymbek, Zhomartkan, Nurekenov & Zhantassova, 2024 | Flood risk mapping in the Irtysh River basin using satellite data | Scientific Journal of Astana IT University, 19, 140–149 (30 Sep 2024). doi:10.37943/19LRYW4856 | Satellite imagery + DEM, water-level scenarios; Ust-Kamenogorsk | Terrain data and high-resolution imagery show flood progression for urban preparedness | Scenario simulation, no ML or explanation | Local (AITU) prior work on DEM-based flood mapping |
| 26 ★ | Zhomartkan, Pavlenko, Baiburin & Alhuyi-Nazari, 2025 | Modeling and web-based visualization of flood zones: a case study of the Buktyrma River section | Scientific Journal of Astana IT University, 215–230 (30 Sep 2025). doi:10.37943/23KFOU5095 | HEC-RAS hydraulic model, Copernicus DEM, Landsat-7 NDWI check, web-GIS; East Kazakhstan | Open data and software are enough for a usable web map of flood zones | One river reach; hydraulic model needs discharge data | Same open data (Copernicus DEM); confirms value of a web map; hydrodynamic modelling stays out of our scope |

## 2. Comparison of approaches

Numbers below are what each study reports for its own data and its own validation design. They are **not directly comparable**: areas, flood inventories, sample sizes and especially validation schemes differ, and random splits give higher scores than spatial ones [17]. Where a study does not report a metric in a form we could check, the cell says so.

| Approach | Examples | Needs a flood inventory | Reported results (study: model, metric, validation) | Explains a single location | Transfer to new areas tested | Main weakness |
|---|---|---|---|---|---|---|
| Expert MCDA (AHP) | [1], [4], [21] | No (weights from experts; an inventory is still needed to validate) | [21]: no accuracy metric reported; [4]: hybrid AHP + ML, metrics in the paper not extracted here | Partly (weights) | No | Subjective weights |
| Bivariate statistics (FR, WoE) | [2], [3] | **Yes**: class frequencies are computed from observed floods | [7]: CART-FR AUC 0.828 (success) / 0.802 (prediction), random 70:30 point split | Per factor class | No | Ignores factor interactions |
| Tree ensembles / boosting | [5], [7], [8], [9] | Yes | [7]: CART-EBF AUC 0.843 / 0.819, random 70:30; [8]: Cascade Forest AUC > 0.95, accuracy > 95%, kappa > 0.8 on two basins (best of 7 models); [9]: CatBoost AUC 0.972, AP 0.971 | No (only with XAI) | [8] two areas, each modelled separately; none trained on one area and tested on another | Black box; optimistic with random splits [17], [18] |
| ML + XAI (SHAP, ALE) | [9], [11], [12], [13] | Yes | [11]: CNN AUROC 0.884; [13]: RF / XGBoost accuracy 94 %, AUC 0.98 vs. lower for LR; [12]: boosting models, metrics not extracted here | **Yes** (SHAP / ALE per prediction) | No | Explanations shown to experts as plots |
| Deep learning | [11], [16] | Yes, large | [11] as above; [16] is a review of deep flood *mapping* (not susceptibility) | Only with XAI | Rarely; [16], [18] | Data-hungry, hard to explain |
| Hydraulic / scenario models | [25], [26] | No (needs discharge, terrain and roughness) | [26]: water extent checked visually against Landsat-7 NDWI; no skill score reported | Yes (depth, extent) | Expensive per river reach | Needs hydrological data and calibration |
| Descriptive event studies | [23], [24] | — | Not predictive | — | — | Explain one past event |

Validation designs: [7] uses a random 70:30 split of flood and non-flood points; for [8], [9], [11] and [13] the numbers above are from their own test sets, and none of them tests a model on an area it was not trained on. Because spatial validation can lower such scores a lot [17], the project plans spatial validation (section 4) and will not compare its own numbers directly with these.

## 3. What is known

- **Factors.** Across studies the strongest factors are terrain (elevation, slope, TWI), distance to rivers and land cover [9], [11], [12]. Soil matters in some areas [11]. In Kazakhstan, snow and rapid spring warming drive the floods [23], a factor that ML studies often omit [18].
- **Models.** Tree ensembles and boosting give the highest accuracy in most comparisons [7], [8], [9]; AHP and FR remain useful transparent baselines [1], [2], [4].
- **Inventories.** Sentinel-1 change detection against a dry reference period gives reliable flood extents and is available in Earth Engine [14], [15]. Deep-learning flood mapping improves extents but rarely explains its output [16]. All radar methods need images: over northern Kazakhstan Sentinel-1 took almost no images in spring 2024, so inventories for Petropavl and Oral need other sources (see the data catalog).
- **Explanations.** SHAP is the most common way to open black-box susceptibility models [11], [12]; ALE can complement it [13].

## 4. Limitations of existing work that the project takes into account

Status as of December 2026: everything in the right-hand column is **planned** and will be reported as a result only after the experiments (TG-20 – TG-23, TG-57).

| Limitation | Seen in | Planned response in the project | Status |
|---|---|---|---|
| Random train / test splits inflate accuracy | [7], [17] | Spatially blocked cross-validation inside the training area and a fixed spatial hold-out for the final test (methodology, section 4) | planned |
| Models tested on one area only; transfer rarely checked | [8], [9], [12], [18] | Train on one city, test on another (TG-57) | planned |
| Snowmelt missing from factor sets | [18], [23] | Snow water equivalent from TerraClimate (download implemented; use as a factor to be tested by ablation) | data step done, factor not yet tested |
| Explanations only as expert plots | [11], [12] | SHAP values per cell, served through an API and a web map in plain language | planned |
| Black-box accuracy without a transparent reference | [5], [8] | AHP and FR baselines, plus global flood hazard maps [20] as external comparison | planned |
| Kazakh studies are descriptive, MCA- or scenario-based, without ML and per-location explanations | [21]–[26] | ML susceptibility with explanations, several Kazakh cities with one method | planned |

## 5. How the planned solution differs

These are the intended contributions, not results yet.

1. **Local explanations.** SHAP explanations for every location of Kazakh cities, in addition to global factor importance.
2. **Several cities, one method.** Petropavl, Kulsary and Atyrau (MVP) and later Oral, all flooded in 2024, on the same grid and factors, with a transfer test between cities.
3. **Checked against a real event.** Flood extents of spring 2024 are used for training and for checking the maps where images exist (GFM and Sentinel-1 for Kulsary and Atyrau; other sources still being collected for Petropavl).
4. **For non-experts.** Results as a web map with address search and plain-language explanations.
5. **Open and reproducible.** Open data and a scripted pipeline from raw data to factors.

## 6. Gap

Kazakhstan already has flood work: multi-criteria GIS mapping in Ust-Kamenogorsk [21], statistical and GIS modelling of flood-prone areas in the Yertis basin [22], DEM- and satellite-based scenario mapping [25], hydraulic modelling with a web map on the Buktyrma [26], and descriptive studies of the 2024 floods in Kulsary and Atyrau [23], [24]. Among the 26 publications reviewed here, none combines **all** of the following for Kazakh cities: (a) a machine-learning susceptibility model trained on observed 2024 flood extents, (b) spatially independent validation, (c) a test of transfer between cities, (d) explanations for a single location, and (e) an open, reproducible data workflow. The project aims at this combination; whether it is achieved will be shown by the experiments.

## Other sources (not counted as scientific publications)

- The Astana Times, 12 April 2024: official figures on the spring 2024 floods.
- Copernicus GloFAS; WRI Aqueduct Floods; ThinkHazard!; Kazhydromet bulletins: see [existing systems](existing-systems.md).
- Datasets and their references: see [data catalog](data-catalog.md).
