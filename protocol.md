# Frozen Pre-Registered Analysis Protocol (`protocol.md`)

**Protocol Version:** `2.0.0-subsector-frozen`  
**Cryptographic Seal:** Verified at model evaluation time via SHA-256 hash of `protocol.json` stored inside `model_evaluation_summary.json`.

---

## 1. Data & Provenance Specification
- **Source Workbook:** `EDGAR_AR5_GHG_1970_2024.xlsx`
- **Worksheet:** `"IPCC 1996"`
- **Temporal Scope:**
  - **Primary Analysis:** Year `2023`
  - **Temporal Stability Check:** 5-year mean (`2019–2023`)
- **Units & Weighting:** Gigagrams ($\text{Gg}$) of $\text{CO}_2$-equivalent ($\text{CO}_2\text{e}$) aggregated using **IPCC AR5 100-year Global Warming Potentials (GWP-100)** across all GHGs.

## 2. Sub-Sector Feature Engineering & Selection Rule
Granular IPCC 1996 source codes are mapped into 18 domain sub-sectors:
1. `Power & heat`: `1A1a`
2. `Other energy industries`: `1A1bc`, `1A5`
3. `Coal mining`: `1B1`
4. `Oil & gas fugitive`: `1B2`
5. `Industry fuel use`: `1A2`
6. `Minerals`: `2A`
7. `Chemicals`: `2B`
8. `Metals`: `2C`
9. `Other industrial processes/products`: `2D`, `2E`, `2F`, `2G`, `3`
10. `Road transport`: `1A3b`
11. `Aviation (domestic)`: `1A3a`
12. `Other transport`: `1A3c`, `1A3d`, `1A3e`
13. `Buildings & other`: `1A4`
14. `Livestock`: `4A`
15. `Rice`: `4C`
16. `Soils`: `4D`
17. `Other agriculture`: `4B`, `4E`–`4G`
18. `Waste`: `6A`–`6D`

- **Excluded IPCC Categories:** `5` (land-use change & forestry), `7` (other), and `1C` (international bunkers). All excluded rows and totals are recorded in `emissions_reconciliation.csv`.
- **Code-Enforced Feature Selection Rule:** Keep a sub-sector as its own independent simplex feature **only if $\ge 20\%$ of countries have a share $\ge 1\%$**. Merge all sub-sectors below that threshold into `"Other"`.

## 3. Entity Filtering & Zero-Replacement Rule
- **Excluded Aggregates:** Non-sovereign international bunkers `AIR` and `SEA` are excluded from clustering and saved to `excluded_aggregates.csv`.
- **Minimum Active Sub-Sector Rule:** Exclude any entity with **fewer than 6 non-zero kept sub-sector features** after merging. All excluded entities and exact reasons are logged to `excluded_entities.csv`.
- **Multiplicative Zero Replacement:** Remaining structural zeros in kept sub-sectors are replaced using compositional multiplicative zero replacement (Martín-Fernández et al., 2003) with default $\varepsilon = 10^{-5}$ (`default_zero_epsilon` in `config.py`), strictly preserving pairwise ratios between non-zero components and simplex summation $\sum x_j = 1.0$.
- **Zero-Handling Sensitivity:** Evaluate sensitivity across $\varepsilon \in \{10^{-5}, 10^{-4}, 10^{-3}\}$ and compare retained cohort vs. all-entity inclusion.
- **Log-Ratio Transformations:** Primary analysis runs on Centered Log-Ratio (CLR) coordinates; Isometric Log-Ratio (ILR) via Helmert orthonormal contrast matrix is evaluated as a mathematical sanity check (noting that ILR and CLR share identical Euclidean distances).

## 4. Pre-Declared Validity Constraints & Candidate Algorithms
Every candidate clustering configuration must pass **ALL** validity constraints prior to ranking:
- Minimum cluster size: `min_cluster_size >= 3`
- Maximum cluster concentration: `largest_cluster_share <= 70%` (`0.70`)
- Maximum noise outliers: `noise <= 10%` (`0.10`)
- Minimum cluster count: `n_clusters >= 2`

**Candidate Algorithms ($k = 2 \dots 10$):**
- **K-Means** (`n_init=10`)
- **Gaussian Mixture Models (GMM)** (`covariance_type` $\in \{\text{full}, \text{diag}, \text{tied}, \text{spherical}\}$, `reg_covar=1e-6`)
- **Agglomerative Hierarchical Clustering** (`linkage` $\in \{\text{ward}, \text{average}, \text{complete}\}$)
- **DBSCAN** (grid across $\varepsilon$ and `min_samples`)

## 5. Multi-Criteria Global Ranking & Selection Rule
1. Evaluate validity constraints first across all candidate configurations.
2. On every **VALID** configuration (plus the best raw DBSCAN configuration for transparent failure logging), compute:
   - **Silhouette Score** (higher is better)
   - **Davies-Bouldin Index** (lower is better)
   - **Calinski-Harabasz Index** (higher is better)
   - **Gap Statistic** (higher is better, via uniform bounding-box Monte Carlo reference)
   - **GMM BIC** (reported for GMM models)
   - **100-Resample Bootstrap ARI** (mean & 5th percentile; fit on bootstrap sample, predict on full dataset, with Hungarian optimal cluster alignment via `scipy.optimize.linear_sum_assignment` for per-country stability).
3. Compute **`Global_Rank`** across all VALID configurations together by averaging the ranks of:
   `Silhouette`, `Davies-Bouldin`, `Calinski-Harabasz`, `Gap`, and `Bootstrap_ARI_mean`.
4. Select the configuration with the **lowest average `Global_Rank`**.
   - **Stability Tie-Break & Status:** Mean bootstrap ARI $\ge 0.60$ is required to be labeled `"stable"`.

## 6. Nested Hierarchical Reporting Rule
- **Trigger Condition:** If the winning flat solution has `mean bootstrap ARI < 0.70`, ALSO report:
  1. The most stable coarse solution (macro-families), and
  2. The chosen finer solution nested via Ward hierarchical linkage cut, validating each level separately.

## 7. Reproducibility & Determinism
- Explicit global random seed: `42` (`config.py`).
- All exported floats in JSON and CSV artifacts are deterministically rounded to **10 decimal places**.
