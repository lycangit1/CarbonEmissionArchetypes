# Global Carbon Emission Archetypes (18-Subsector Simplex CLR & Unsupervised ML)

An academic and interactive decision-support dashboard partitioning **213 clean sovereign nations and territories** across **18 active IPCC 1996 emission sub-sectors** using Compositional Data Analysis (CoDa), a frozen multi-algorithm clustering benchmark, post-hoc Explainable AI (XAI) surrogate rules, an OWID/Climate Watch cross-compilation check, and a descriptive 3-archetype equivalence comparison engine.

---

## 1. Data Source, Year & Frozen Protocol

- **Primary Dataset:** European Commission JRC `EDGAR_AR5_GHG_1970_2024.xlsx` (sheet `IPCC 1996`), providing multi-gas **IPCC AR5 GWP-100 CO₂-equivalent** emissions (`GWP_100_AR5_GHG`, units: Gg).
- **Analysis Year & Temporal Window:** **2023** primary snapshot; **2019–2023** 5-year mean for temporal stability checking.
- **Sub-Sector Feature Rule (`feature_selection_report.json`):** A sub-sector is retained as a standalone feature only if **≥ 20%** of candidate nations have share **≥ 1%**; all others are merged into `'Other'`. This yields **17 kept sub-sectors** plus `Metals` (`10.31%`) merged into `'Other'` (**18 active simplex features**).
- **Entity Filtering (`excluded_entities.csv`):** Excluded `2` non-country international bunker aggregates (`AIR`, `SEA`) and `10` micro-entities with `< 6` non-zero kept sub-sectors (`ASM, MHL, MNP, MYT, NFK, NRU, PCN, TKL, TUV, WLF`), leaving **`N = 213` clean countries** (`173` having structural zeros replaced via Martìn-Fernàndez multiplicative replacement at default `ε = 1e-5` before CLR transformation).
- **Frozen Protocol SHA-256 (`protocol.json`):** `527f4428e2dc97be3a40e57254de1cd96c5712d7392dde27908879308754c778`

---

## 2. Exact Script Execution Order

Run the offline ML pipeline strictly in order prior to serving the Flask dashboard:

```bash
# 1. Clean EDGAR 2023 & 2019-2023 data, apply 18-subsector selection & CLR/ILR transforms
python data_pipeline.py

# 2. Benchmark 108 configurations across 4 algorithm families, bootstrap ARI, and validation checks
python model_training.py

# 3. Train 1-SE pruned surrogate Decision Tree, RF comparison & catalog diagnostics
python xai_equivalence.py

# 4. Run secondary OWID / Climate Watch 2023 cross-compilation check
python owid_crosscheck.py

# 5. Launch lightweight Flask server (zero scikit-learn/scipy/shap runtime imports)
python app.py
```

---

## 3. Final Clustering Benchmark Results (`model_evaluation_summary.json`)

Evaluated across **108 configurations** (`62` valid under pre-declared constraints: `min_cluster_size >= 3`, `largest_cluster_share <= 70%`, `noise <= 10%`, `k >= 2`), ranked globally by average rank across **Silhouette**, **Davies-Bouldin**, **Calinski-Harabasz**, **Gap Statistic**, and **100-resample Bootstrap ARI**:

| Algorithm | Config | k | Silhouette (↑) | DB (↓) | CH (↑) | Gap (↑) | BIC (↓) | Bootstrap ARI (Mean / p5) | Cluster Counts | Noise | Largest Share | Global Rank | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: | :---: | :---: | :--- |
| **K-Means** | `k=3` | 3 | **0.2513** | **1.4888** | 64.50 | 1.1134 | — | **0.8877** / **0.7103** | `{0: 43, 1: 97, 2: 73}` | 0 | 45.54% | **#1 (11.00)** | **WINNER** |
| **Agglomerative (ward)** | `k=5, linkage=ward` | 5 | 0.2257 | 1.5374 | 44.79 | 1.2214 | — | 0.6555 / 0.5055 | `{0: 79, 1: 61, 2: 35, 3: 33, 4: 5}` | 0 | 37.09% | #3 (14.80) | Valid |
| **GMM (spherical)** | `k=2, cov=spherical` | 2 | 0.2182 | 1.5448 | **65.86** | 0.9609 | 16896.4 | 0.8705 / 0.2211 | `{0: 136, 1: 77}` | 0 | 63.85% | #4 (17.00) | Valid (stable) |
| **DBSCAN** | `eps=9.0, min_samples=5` | 2 | 0.1852 | 3.0681 | 7.51 | -37.4977 | — | 0.2437 / 0.0000 | `{0: 196, 1: 5}` | 12 | 92.02% | N/A | **REJECTED** (`92.0% > 70%`) |

### Why `k = 3` (K-Means) Was Selected
`K-Means (k=3)` placed **Global Rank #1** (composite rank score `11.00`) without tuning toward any target `k`. It achieves the highest Silhouette (`0.2513`), lowest Davies-Bouldin (`1.4888`), highest Bootstrap ARI (`0.8877`, 5th percentile `0.7103`, labeled `"stable"`), and balanced cluster sizes (`43`, `97`, `73` — max share `45.54%`).

### Discovered Archetypes (Macro-Domain Summary & Key Sub-Sector Drivers)

| Cluster | Archetype Name | Nations | Power & Energy | Industry | Transport | Agriculture | Buildings & Waste | Key Sub-Sector Drivers |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **0** | **Transport-Led Economies** | 43 (20.19%) | 29.20% (`1.05x`) | 10.15% (`0.72x`) | **30.28% (`1.55x`)** | 11.82% (`0.52x`) | 18.56% (`1.17x`) | `Aviation (domestic)` (`3.00x`), `Other transport` (`2.48x`) |
| **1** | **Power & Industry-Oriented Economies** | 97 (45.54%) | **34.39% (`1.24x`)** | **18.82% (`1.33x`)** | 19.63% (`1.00x`) | 13.08% (`0.58x`) | 14.08% (`0.89x`) | `Chemicals` (`2.18x`), `Other energy industries` (`2.12x`) |
| **2** | **Agriculture-Dominant Economies** | 73 (34.27%) | 17.96% (`0.65x`) | 10.20% (`0.72x`) | 13.25% (`0.68x`) | **41.89% (`1.85x`)** | 16.70% (`1.05x`) | `Rice` (`2.41x`), `Coal mining` (`2.03x`) |

---

## 4. Validation, Sensitivity, Baselines & Cross-Checks (`validation_report.json`)

- **Bootstrap & Temporal Stability:**
  - 100-resample Bootstrap ARI: **`0.8877 ± 0.0937`** (`p5 = 0.7103`, labeled `"stable"`; mean per-country stability `95.82%`, `4` boundary nations `< 0.60`).
  - 5-Year Longitudinal Stability (`2023` vs. `2019–2023` mean): **`99.53%`** (`ARI = 0.9867`, only `1` nation shifted cluster: `CYP`).
- **Corrected Zero-Handling Sensitivity (recomputed from unimputed `raw_proportions_df.csv`):**
  - Cohort `ε = 1e-5` vs. default `1e-5`: **ARI = `1.0000`** (`{1: 97, 2: 73, 0: 43}`)
  - Cohort `ε = 0.0001` vs. default `1e-5`: **ARI = `0.7610`** (`{1: 86, 2: 84, 0: 43}`)
  - Cohort `ε = 0.001` vs. default `1e-5`: **ARI = `0.5966`** (`{1: 88, 0: 81, 2: 44}`)
  - Including all `223` candidates vs. `213` clean cohort: **ARI = `0.9674`** on the `213` common countries.
- **CLR vs. ILR Sanity Check:** **ARI = `1.0000`** (expected algebraic identity because ILR and CLR preserve identical pairwise Euclidean distances).
- **Step 7 Rule-Based Baseline Comparison:** A non-clustering 5-sector argmax heuristic (`k=5`: Energy `93`, Agriculture `61`, Transport `42`, Industry `14`, Buildings `3`) evaluated on the 18-subsector CLR coordinates yields **Silhouette = `0.0056`**, **DB = `4.1655`**, **CH = `9.10`**, compared to `K-Means (k=3)` (**Silhouette = `0.2513`**, **DB = `1.4888`**, **CH = `64.50`**).
- **OWID / Climate Watch Cross-Check (`owid_crosscheck_report.json`):** Evaluated at common year **2023** (`10` OWID sectors after dropping `Land-use change and forestry`, `188` clean OWID countries, `184` matched with EDGAR): OWID's own protocol winner (`K-Means k=5`, `Sil = 0.3251`, `ARI = 0.8586`) shows modest agreement with EDGAR `K-Means (k=3)` (**`ARI = 0.2910`**; fixed `k=3` K-Means **`ARI = 0.2635`**). Note: OWID sectoral GHG data is a second compilation derived from Climate Watch and is **not independent of EDGAR**.
- **Post-Hoc XAI Surrogate (`xai_equivalence_results.json`):** Pruned `max_depth = 3` tree (`min_leaf_samples = 3`, `5` leaves covering `213/213` countries with zero gaps): Train Accuracy **`88.73%`**, 5-Fold CV **`81.67%`**, Held-Out Fidelity **`81.67%`**. Random Forest surrogate (`100` trees, `max_depth=5`): Train **`100.00%`**, 5-Fold CV **`88.76%`** (`15/18` sub-sectors carry zero importance in the compact depth-3 tree).

---

## 5. Limitations

1. **Single-Year Cross-Sectional Snapshot (`2023`):** Primary clustering uses the 2023 annual inventory (supplemented only by a 2019–2023 temporal stability check rather than full dynamic trajectory clustering).
2. **Aggregate $\text{CO}_2\text{e}$ (Not $\text{CO}_2$-Only):** `EDGAR_AR5_GHG_1970_2024.xlsx` reports combined AR5 GWP-100 $\text{CO}_2$-equivalent across GHGs without a standalone fossil $\text{CO}_2$-only series.
3. **Overlapping Compositional Profiles (Modest Silhouette):** While bootstrap resampling is stable (`ARI = 0.8877`), the Silhouette score (`0.2513`) indicates overlapping boundaries across economies along a continuous compositional simplex rather than isolated islands.
4. **Sensitivity at Larger Zero Offsets (`ε = 10⁻³`):** Because `173/213` nations contain structural zeros in at least one rare sub-sector, raising the replacement constant to `ε = 10⁻³` compresses log-ratios and shifts boundary nations (`ARI = 0.5966` vs. `10⁻⁵`).
5. **Excluded International Bunkers & Territories:** `AIR`, `SEA`, and `10` sparse micro-territories (`< 6` active sub-sectors) fall outside the clustered cohort (`N=213`).
6. **Non-Independence of OWID Cross-Check:** OWID sectoral emissions compile Climate Watch estimates (which partially share underlying inventory reporting), and differences in sector taxonomy explain the modest cross-compilation agreement (`ARI = 0.2910`).

---

## 6. Automated Tests & Deployment

```bash
# Install runtime web dependencies (no scikit-learn, scipy, or shap required)
pip install -r requirements.txt

# Run automated integrity tests
pytest -v

# Syntax-check frontend script
node -c frontend/script.js
```

`vercel.json` routes all requests to `app.py` (`@vercel/python`), which serves static assets from `frontend/` and reads precomputed JSON/CSV artifacts directly with pure NumPy/Pandas.
