# Global Carbon Emission Archetypes (Unsupervised ML & Simplex CLR Analytics)

An academic and interactive decision-support system analyzing sovereign emission portfolios across **204 clean countries and territories** using Compositional Data Analysis (CoDa), two-rule unsupervised machine learning benchmarks, Explainable AI (XAI) complete-leaf surrogate trees, and a cross-archetype policy equivalence comparison engine.

[![Tests](https://img.shields.io/badge/pytest-7%20passed-brightgreen.svg)](#6-automated-integrity-tests)
[![Dataset](https://img.shields.io/badge/EDGAR-AR5%20GHG%201970--2024-blue.svg)](#1-data-provenance--exclusion-criteria)
[![Model Winner](https://img.shields.io/badge/Winner-K--Means%20(k%3D2%2C%20Rank%201.00)-emerald.svg)](#3-unsupervised-clustering-benchmark-results)

---

## 1. Data Provenance & Exclusion Criteria

- **Primary Source:** European Commission Joint Research Centre (JRC) EDGAR database (`EDGAR_AR5_GHG_1970_2024.xlsx`).
- **Metric & Units:** All greenhouse gas emissions ($\text{CO}_2, \text{CH}_4, \text{N}_2\text{O}$, fluorinated gases) aggregated using **IPCC AR5 100-year Global Warming Potentials (GWP-100)** expressed in **Gigagrams / Million metric tonnes of $\text{CO}_2$-equivalent per year ($\text{CO}_2\text{e}$)**.
- **Exclusion of International Bunkers (`excluded_aggregates.csv`):**
  - Non-sovereign international aggregates `AIR` (International Aviation) and `SEA` (International Shipping) are excluded from sovereign clustering.
- **Exclusion of Incomplete & Structural-Zero Entities (`excluded_entities.csv`):**
  - **12 micro-territories reporting fewer than 3 non-zero sectors:** `ASM`, `FRO`, `FSM`, `MHL`, `MNP`, `MYT`, `NFK`, `NRU`, `PCN`, `TKL`, `TUV`, `WLF`.
  - **7 territories with structural zeros in the 5 modeled sectors:** `AIA`, `GIB`, `GUM`, `NIU`, `PLW`, `TCA`, `VIR` (excluded because artificial zero imputation creates spurious log-ratio outliers and artificial clusters).
  - **Total Excluded:** **19 territories + 2 international bunkers** (21 total entities outside clustering).
- **Analyzed Clean Cohort:** Exactly **204 clean sovereign nations** with strictly positive values across all 5 sectors (zero imputation needed).
- **Full Emissions Reconciliation (`emissions_reconciliation.csv`):** Reconciles `five_sector_total_Gg`, `raw_edgar_total_Gg`, and `excluded_sectors_other_Gg = raw_edgar_total_Gg - five_sector_total_Gg` (waste IPCC 6, fossil fuel fires, solvents, and other sectors excluded from 5-sector modeling) with zero unexplained gap (e.g., China: $15,111,589.77\text{ Gg}$ 5-sector total + $300,193.67\text{ Gg}$ waste/other = $15,411,783.44\text{ Gg}$ raw EDGAR total).

---

## 2. Zero-Handling Sensitivity Analysis (`sensitivity_zero_handling.json`)

To verify the impact of zero-imputation on simplex geometry, clustering was repeated with the 7 zero-reporting entities included under offsets $\varepsilon \in \{10^{-5}, 10^{-4}, 10^{-3}\}$ and compared against clean exclusion on the $204$ common nations:

| Imputation Offset ($\varepsilon$) | ARI vs. Clean ($N=204$ common) | Combined Counts ($N=211$) | Finding |
| :--- | :---: | :---: | :--- |
| $\varepsilon = 10^{-5}$ | **0.1977** | (178, 33) | Severe geometric warping and boundary instability |
| $\varepsilon = 10^{-4}$ | **0.9417** | (124, 87) | Moderate stability |
| $\varepsilon = 10^{-3}$ | **0.9804** | (122, 89) | Approximates clean partition |

Excluding structural-zero territories removes artificial imputation sensitivity altogether.

---

## 3. Unsupervised Clustering Benchmark Results

Evaluated across **164 configurations** spanning K-Means ($k=2..10$), Gaussian Mixture Models (`full`, `diag`, `tied`, `spherical`, `reg_covar=1e-3`), Agglomerative Hierarchical Clustering (`ward`, `average`, `complete`), and DBSCAN on clean CLR coordinates under **two pre-declared rules**:
- **Rule 1 (Validity Filter):** $\min(\text{cluster size}) \ge 5$ AND $\text{noise} \le 10\%$.
- **Rule 2 (Concentration Cap):** Largest cluster share $\le 60\%$.

| Algorithm Family | Best Configuration | Silhouette ($\uparrow$) | Davies-Bouldin ($\downarrow$) | Calinski-Harabasz ($\uparrow$) | Cluster Sizes | Noise | Largest Share | Avg Rank | Selection Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **K-Means** | **$k=2$** | **0.2993** | **1.1806** | **103.79** | **(84, 120)** | **0** | **58.82%** | **1.00** | **WINNER (Passed Both Rules)** |
| **GMM (diag)** | $k=3$, cov=diag | 0.2773 | 1.2587 | 85.24 | (29, 65, 110) | 0 | 53.92% | 1.00 (fam) | Valid Alternative (Passed Both Rules) |
| **Agglomerative (ward)** | $k=4$, linkage=ward | 0.1527 | 1.5157 | 67.42 | (19, 48, 50, 87) | 0 | 42.65% | 1.00 (fam) | Valid Alternative (Passed Both Rules) |
| **DBSCAN** | $\varepsilon=1.3, \text{min}=2$ | 0.4233 | 2.9293 | 17.32 | (185, 7) | 12 | 90.69% | 1.50 | **REJECTED by Rule 2** ($90.7\% > 60\%$) |

### Discovered Archetypes (K-Means, $k=2$)
1. **Cluster 0: Energy & Industry-Oriented Systems ($n=84$, $41.18\%$)**
   - *Centroid:* Energy $43.12\%$, Transport $23.99\%$, Industry $19.02\%$, Buildings $8.37\%$, Agriculture $5.50\%$.
   - *Examples:* United States, China, Germany, United Arab Emirates, Japan.
2. **Cluster 1: Agriculture-Dominant Economies ($n=120$, $58.82\%$)**
   - *Centroid:* Agriculture $36.58\%$, Energy $21.77\%$, Transport $18.88\%$, Industry $13.39\%$, Buildings $9.38\%$.
   - *Examples:* India, Brazil, Argentina, New Zealand, Kenya.

---

## 4. Stability, Invariance & Explainable AI (XAI) Verification

- **Bootstrap Stability (50 resamples, optimal Hungarian label matching):**
  - Mean ARI: **$0.6904 \pm 0.2702$** (5th percentile: **$0.2109$**).
  - Because $0.6904 < 0.70$ warning threshold (`pipeline_config.json`), global archetype assignments are explicitly labeled as **moderately stable**.
  - Per-country stability (`country_stability.csv`): mean **$90.71\%$**; $26$ of $204$ boundary countries exhibit stability $< 0.60$ and are flagged as `"unstable"`.
- **CLR vs. ILR Compositional Invariance:**
  - Adjusted Rand Index between CLR and Isometric Log-Ratio (Helmert contrast matrix) K-Means solutions: **$1.0000$**.
- **Longitudinal 5-Year Stability (2023 vs. 2019–2023 average):**
  - **$98.53\%$** consistency ($201$ of $204$ nations keep their exact cluster; $3$ boundary countries shifted).
- **Complete-Leaf XAI Decision Tree ($\text{max\_depth} \le 3$) & Random Forest Comparison:**
  - **Tree Training Accuracy:** **$100.00\%$**
  - **5-Fold CV Accuracy:** **$96.10\% \pm 3.31\%$**
  - **Held-Out Fidelity:** **$96.10\%$**
  - **All 6 Leaf Rules:** Extracted across every leaf node; programmatically verified with **zero unmatched gaps**, strictly 1 leaf match per nation, and **$100.0\%$ prediction agreement** with the tree.
  - **Random Forest Comparison (100 trees, depth 5):** Training accuracy **$100.00\%$**, 5-Fold CV **$98.05\%$**. Explicitly notes that `Energy` and `Industry` have zero permutation importance in the depth-3 tree due to orthogonal depth limits.

---

## 5. Limitations

1. **Single-Year Cross-Sectional Baseline (2023):** Primary clustering uses the 2023 annual inventory snapshot (supplemented by a 2019–2023 average stability test rather than full multi-decade dynamic trajectories).
2. **Aggregate $\text{CO}_2\text{e}$ Scope (Not $\text{CO}_2$-Only):** The `EDGAR_AR5_GHG_1970_2024.xlsx` workbook provides multi-gas AR5 GWP-100 $\text{CO}_2$-equivalent inventories and does not isolate a standalone fossil $\text{CO}_2$-only series.
3. **Moderate Bootstrap Stability & Continuum Boundaries:** A mean bootstrap ARI of $0.6904$ ($< 0.70$) and $26$ boundary nations with stability $< 0.60$ reflect that sovereign emission portfolios lie along a continuous transition gradient rather than strictly isolated islands.
4. **Excluded Territories & Bunkers:** $19$ small territories (12 reporting $< 3$ active sectors + 7 with structural zeros) and $2$ international bunker aggregates (`AIR`, `SEA`) are excluded outside the clustered cohort of $204$ sovereign nations.
5. **Descriptive Policy Equivalence:** The Equivalence Comparison Engine is strictly descriptive, not causal; it compares single-sector reduction burdens without general equilibrium feedback or capital turnover modeling.

---

## 6. Automated Integrity Tests

```bash
pytest -v tests/test_integrity.py
```

Verifies:
1. Zero runtime or AST imports of `scikit-learn`, `scipy`, or `shap` in `app.py`.
2. Exact cell-by-cell parity between `/api/evaluate_models` and `model_evaluation_summary.json` (plus DBSCAN $192 + 12 = 204$).
3. 100% single-leaf rule coverage across all $204$ nations and exact agreement with Decision Tree predictions.
4. Distinct JSON keys for `tree_train_accuracy`, `tree_cv_accuracy_5fold`, `tree_heldout_fidelity`, and `temporal_stability_2019_2023`.
5. Backend diversity enforcement in `/api/equivalence` (HTTP 400 when all selections share one archetype; HTTP 200 when spanning Cluster 0 & Cluster 1).
6. Exact CSV assignment matching and zero-gap emissions reconciliation across all $204$ nations.

---

## 7. Quick Start (Local Development)

```bash
# Install lightweight web dependencies
pip install -r requirements.txt

# Run automated integrity tests
pytest -v tests/test_integrity.py

# Launch Flask dashboard at http://localhost:5000
python app.py
```

*(To reproduce offline artifacts: `python data_pipeline.py && python model_training.py && python xai_equivalence.py` using an environment with `scikit-learn`, `scipy`, and `openpyxl`.)*
