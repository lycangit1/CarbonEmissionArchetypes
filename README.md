# Global Carbon Emission Archetypes (Unsupervised ML & Simplex CLR Analytics)

An academic and interactive decision-support system analyzing sovereign emission portfolios across 211 countries and territories using compositional data analysis (CoDa), unsupervised machine learning benchmarks, Explainable AI (XAI) surrogate decision trees, and a cross-archetype policy equivalence comparison engine.

[![Tests](https://img.shields.io/badge/pytest-7%20passed-brightgreen.svg)](#automated-integrity-tests)
[![Dataset](https://img.shields.io/badge/EDGAR-AR5%20GHG%201970--2024-blue.svg)](#data-provenance--exclusion-criteria)
[![Model Winner](https://img.shields.io/badge/GMM-k%3D3%20tied%20(Rank%201)-emerald.svg)](#unsupervised-clustering-benchmark)

---

## 1. Data Provenance & Exclusion Criteria

- **Primary Source:** European Commission Joint Research Centre (JRC) EDGAR database (`EDGAR_AR5_GHG_1970_2024.xlsx`).
- **Metric & Units:** All greenhouse gas emissions ($\text{CO}_2, \text{CH}_4, \text{N}_2\text{O}$, fluorinated gases) aggregated using **IPCC AR5 100-year Global Warming Potentials (GWP-100)** expressed in **Million metric tonnes of $\text{CO}_2$-equivalent per year ($\text{Mt CO}_2\text{e/yr}$)**.
  > *Note on Workbook Scope:* The underlying EDGAR AR5 workbook provides aggregate multi-gas carbon-equivalent footprints across all sectors and does not isolate a standalone $\text{CO}_2$-only sub-sheet. All sectoral proportions represent total multi-gas $\text{CO}_2\text{e}$.
- **Exclusion of International Bunkers:**
  - Non-sovereign international aggregates `AIR` (International Aviation, 508.57 $\text{Mt CO}_2\text{e}$) and `SEA` (International Shipping, 746.42 $\text{Mt CO}_2\text{e}$) are excluded from sovereign clustering and archived to `excluded_aggregates.csv`.
- **Exclusion of Incomplete Reporting Entities:**
  - Territories reporting fewer than 3 non-zero sectors out of the 5 macroeconomic sectors are excluded to prevent simplex degeneracy. Exactly 12 micro-territories (`AIA`, `BMU`, `CYM`, `FLK`, `FRO`, `GIB`, `GLP`, `MTQ`, `MYT`, `REU`, `SHN`, `SPM`) are archived to `excluded_entities.csv`.
- **Analyzed Cohort:** Exactly **211 sovereign countries and autonomous parties** clustered for baseline year 2023.
- **Zero-Value Treatment:** 21 countries reporting structural zero emissions in one or two sectors were imputed with a constant offset of $\delta = 10^{-5}$ prior to log-ratio transformation.

---

## 2. Mathematical Formulation & Pipeline Architecture

### A. Compositional Data Analysis (CoDa) on the Simplex
National emissions are partitioned into 5 macro-economic sectors:
$$\mathbf{x} = [x_{\text{Energy}}, x_{\text{Industry}}, x_{\text{Transport}}, x_{\text{Agriculture}}, x_{\text{Buildings}}] \in \mathcal{S}^5$$
where $x_j > 0$ and $\sum_{j=1}^5 x_j = 1$.

Because simplex data violate standard Euclidean assumptions (the sum-to-one constraint induces spurious negative correlations), vectors are projected into unconstrained real space via the **Centered Log-Ratio (CLR)** transformation:
$$\text{clr}(\mathbf{x}) = \left[ \ln\frac{x_1}{g(\mathbf{x})}, \ln\frac{x_2}{g(\mathbf{x})}, \dots, \ln\frac{x_D}{g(\mathbf{x})} \right], \quad g(\mathbf{x}) = \left(\prod_{j=1}^D x_j\right)^{1/D}$$

### B. Pre-Declared Model Selection Rule
Before benchmarking, the model selection rule was declared in code:
1. **Rejection Gate:** Reject any clustering configuration where:
   - Any cluster contains fewer than 5 sovereign nations ($\min(n_k) < 5$), OR
   - Unassigned noise outliers exceed 10% of total nations ($n_{\text{noise}} > 21$).
2. **Multi-Criteria Ranking:** Valid configurations are ranked across three internal validation metrics:
   - **Silhouette Score ($S$):** Cluster cohesion vs. neighbor separation (higher is better).
   - **Davies-Bouldin Index ($DB$):** Ratio of within-cluster scatter to separation (lower is better).
   - **Calinski-Harabasz Index ($CH$):** Between-cluster to within-cluster dispersion (higher is better).
3. **Winner Criterion:** Lowest average rank across the three metrics.

---

## 3. Unsupervised Clustering Benchmark Results

Benchmarked across K-Means ($k \in [2, 10]$), Gaussian Mixture Models (testing covariance types `full`, `diag`, `tied`, `spherical`), Agglomerative Hierarchical Clustering (Ward linkage), and DBSCAN ($\varepsilon \in [0.5, 3.5]$, $\text{min\_samples} \in [3, 8]$):

| Algorithm | Optimal Configuration | Silhouette Score ($\uparrow$) | Davies-Bouldin ($\downarrow$) | Calinski-Harabasz ($\uparrow$) | Average Rank | Cluster Sizes | Noise Count | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **GMM (tied)** | **$k=3$, cov=tied** | **0.5739** | **0.8784** | 81.13 | **2.67** | **(6, 14, 191)** | **0** | **WINNER** |
| **K-Means** | $k=2$ | 0.4530 | 1.0247 | **90.51** | 3.67 | (178, 33) | 0 | Valid Alternative |
| **Ward Hierarchical** | $k=2$ | 0.2954 | 1.1883 | 84.57 | 5.33 | (138, 73) | 0 | Valid Alternative |
| **DBSCAN** | $\varepsilon=1.5, \text{min}=3$ | 0.6128 | 2.8530 | 22.29 | N/A | (196, 3) | 12 | **REJECTED** ($\min(n_k)=3 < 5$) |

### Summary of the 3 Discovered Archetypes:
1. **Cluster 0: Agriculture-Dominant Economies ($n=6$, 2.8% of nations)**
   - *Centroid Proportions:* Agriculture 63.2%, Industry 17.9%, Transport 13.0%, Buildings 5.8%, Energy 0.1%.
   - *Example Nations:* Costa Rica, Nepal, Iceland, Guam, Niue, Virgin Islands (USA).
2. **Cluster 1: Energy & Transport-Intensive Economies ($n=14$, 6.6% of nations)**
   - *Centroid Proportions:* Transport 43.1%, Energy 38.6%, Buildings 8.9%, Industry 6.7%, Agriculture 2.7%.
   - *Example Nations:* United Arab Emirates, Bahrain, Qatar, Kuwait, Singapore, Luxembourg, Saudi Arabia.
3. **Cluster 2: Diversified Balanced Economies ($n=191$, 90.5% of nations)**
   - *Centroid Proportions:* Energy 29.8%, Agriculture 24.6%, Transport 20.2%, Industry 15.9%, Buildings 9.5%.
   - *Example Nations:* United States, China, India, Germany, Brazil, United Kingdom, Japan.

### Robustness & Stability:
- **Bootstrap Validation (50 iterations with replacement):** Mean Adjusted Rand Index $\text{ARI} = 0.7629 \pm 0.1192$, confirming high statistical stability.
- **5-Year Longitudinal Stability (2023 vs. 2019–2023 Average):** 210 of 211 countries (99.53%) remained in their exact cluster. Only 1 country (Brunei Darussalam, `BRN`) transitioned from Cluster 2 to Cluster 1 following large-scale downstream refinery and petrochemical commissioning.

---

## 4. Explainable AI (XAI) & Equivalence Engine

### A. Surrogate Decision Tree Rule Induction
To translate high-dimensional GMM boundaries into interpretable, rule-based criteria for policymakers, a depth $\le 3$ surrogate decision tree was calibrated:
- **5-Fold Cross-Validated Accuracy:** **97.14%** (100% training accuracy).
- **Rule Thresholds:**
  - **Rule 1 (Cluster 0):** $\text{Agriculture} > 52.28\%$
  - **Rule 2 (Cluster 1):** $\text{Agriculture} \le 52.28\%$ $\land$ $\text{Transport} > 41.52\%$
  - **Rule 3 (Cluster 2):** $\text{Agriculture} \le 52.28\%$ $\land$ $\text{Transport} \le 41.52\%$

### B. Cross-Archetype Equivalence Engine
The Equivalence Comparison Engine models the equity disparity of uniform percentage carbon reduction mandates across disparate economic structures:
$$\Delta E_i = \left(\frac{X}{100}\right) \cdot E_{\text{total}, i}$$
If a country concentrates abatement entirely in its primary structural sector:
$$\text{Sector Cut}_i = \left(\frac{\Delta E_i}{E_{\text{dominant}, i}}\right) \times 100\%$$
- **Backend Diversity Constraint:** Enforces that comparisons must select strictly 3 countries representing **3 distinct archetypes** (returns HTTP 400 otherwise).
- **Methodological Disclaimer:** *Descriptive, not causal.* Evaluates sectoral concentration asymmetry without modeling capital vintage turnover or general equilibrium price dynamics.

---

## 5. Repository Structure

```
cO2 pipeline/
├── app.py                             # Zero-ML lightweight Flask API backend
├── requirements.txt                   # Web dependencies (Flask, Werkzeug, numpy, pandas, pytest)
├── vercel.json                        # Serverless deployment configuration
├── data_pipeline.py                   # Offline ingestion, validation, and CoDa pipeline
├── model_training.py                  # Offline multi-algorithm benchmark and model selection
├── xai_equivalence.py                 # Offline surrogate tree induction and PCA/t-SNE/Ward precomputation
├── tests/
│   └── test_integrity.py             # Pytest automated test suite (7 integrity tests)
├── frontend/                          # Single canonical frontend directory
│   ├── index.html                     # Semantic HTML5 dashboard layout
│   ├── script.js                      # Client-side visualization engine (Plotly + Chart.js)
│   ├── style.css                      # Modern dark-mode responsive stylesheet
│   └── decarbonization_catalog.json   # Verbatim sectoral decarbonization policy pathways
├── edgar_provenance_metadata.json     # Workbook provenance and checksum metadata
├── pipeline_execution_summary.json    # Pipeline execution log
├── excluded_entities.csv              # Excluded micro-territories with audit reasons
├── excluded_aggregates.csv            # Excluded international aviation/shipping
├── final_clustered_proportions.csv    # Clustered dataset of all 211 nations
├── model_evaluation_summary.json      # Ground truth benchmark scores and winner metadata
├── clustering_benchmark_all_runs.csv  # Full log of all tested algorithm configurations
├── pca_coordinates.json               # Precomputed 2D and 3D PCA coordinates and loadings
├── tsne_coordinates.json              # Precomputed 2D t-SNE coordinates
├── dendrogram_data.json               # Precomputed Ward linkage and dendrogram coordinates
├── sector_feature_importance.json     # Feature importance and XAI tree thresholds
└── xai_equivalence_results.json       # Precomputed baseline equivalence benchmarks
```

---

## 6. How to Run Locally

### A. Environment Setup
```bash
# 1. Clone repository
git clone https://github.com/shivam-kumar8/carbonemissionarchetypes.git
cd carbonemissionarchetypes

# 2. Create virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt
```

### B. Run Automated Integrity Tests
```bash
pytest -v tests/test_integrity.py
```
*All 7 tests verify numerical parity against JSON/CSV pipeline artifacts, cluster assignment matching, DBSCAN sums ($199 + 12 = 211$), duplicate archetype rejection (HTTP 400), and zero ML runtime imports.*

### C. Launch Flask Dashboard
```bash
python app.py
```
Open [http://localhost:5000](http://localhost:5000) in your web browser.

---

## 7. Re-running the Offline ML Pipeline (Optional)

If reproducing from the raw EDGAR Excel workbook:
```bash
# 1. Ingestion, cleaning, and CoDa CLR transformation
python data_pipeline.py

# 2. Multi-algorithm benchmarking and GMM model selection
python model_training.py

# 3. Surrogate tree induction, manifold precomputation (PCA/t-SNE/Ward)
python xai_equivalence.py
```
*Note: Runtime dependencies for the offline pipeline require `scikit-learn`, `scipy`, and `openpyxl`. The deployed web application (`app.py`) runs strictly from precomputed artifacts and requires none of these.*
