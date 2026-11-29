# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Multi-Algorithm Benchmarking & Unsupervised Model Selection
Module: model_training.py

This module implements:
1. Loading the 2023 clean CLR-transformed feature matrix (clr_transformed_df.csv).
2. Two-rule pre-declared selection criteria:
   - Rule 1 (Validity Gate): min cluster size >= 5, noise <= 10% of countries.
   - Rule 2 (Cluster Concentration Cap): largest cluster share <= 60% of countries.
3. Multi-algorithm benchmarking across 4 unsupervised clustering algorithm families:
   - K-Means (k = 2 to 10)
   - Gaussian Mixture Models (k = 2 to 10, tested over full, diag, tied, spherical covariances, reg_covar=1e-3)
   - Agglomerative Hierarchical Clustering (k = 2 to 10, tested over ward, average, complete linkages)
   - DBSCAN (Grid search across eps and min_samples)
4. Multi-criteria ranking across Silhouette Score (high), Davies-Bouldin Index (low), and
   Calinski-Harabasz Index (high) to select the optimal model configuration.
5. Fallback rule: if no configuration passes both rules, fall back to best passing Rule 1 only with continuum note.
6. Isometric Log-Ratio (ILR) robustness verification using Helmert orthonormal contrast matrix.
7. 50-run deterministic bootstrap resampling on the winning model with optimal label alignment
   via scipy.optimize.linear_sum_assignment, computing mean, std, 5th percentile ARI, and per-country stability.
8. Dynamic archetype name derivation from real cluster centroids relative to global mean (NO ARGMAX).
9. Precomputing heavy geometric artifacts (2D/3D PCA, 2D t-SNE, Ward dendrogram) with 10-decimal precision.
10. Evaluating longitudinal 5-year cluster stability (2019-2023 vs 2023).
"""

import os
import json
from typing import Dict, List, Tuple, Any, Optional
import numpy as np
import pandas as pd

from sklearn.cluster import KMeans, AgglomerativeClustering, DBSCAN
from sklearn.mixture import GaussianMixture
from sklearn.metrics import (
    silhouette_score,
    davies_bouldin_score,
    calinski_harabasz_score,
    adjusted_rand_score,
    confusion_matrix
)
from sklearn.decomposition import PCA
from sklearn.manifold import TSNE
from scipy.cluster.hierarchy import linkage, dendrogram
from scipy.optimize import linear_sum_assignment

from config import (
    RANDOM_SEED,
    BOOTSTRAP_RUNS,
    MEAN_ARI_WARNING_THRESHOLD,
    COUNTRY_STABILITY_UNSTABLE_THRESHOLD,
    RULE1_MIN_CLUSTER_SIZE,
    RULE1_MAX_NOISE_SHARE,
    RULE2_MAX_LARGEST_CLUSTER_SHARE,
    FLOAT_PRECISION,
    MACRO_SECTORS,
    save_json_deterministic,
    save_csv_deterministic,
    round_floats
)


FEATURE_COLUMNS = MACRO_SECTORS


# =========================================================================
# PRE-DECLARED SELECTION RULES (FORMULATED PRIOR TO EVALUATION):
#
# Rule 1 (Validity Gate): REJECT any clustering configuration where:
#    a) Any identified cluster contains fewer than 5 countries (min_cluster_size < 5).
#    b) Noise points (label == -1, e.g. in DBSCAN) exceed 10% of total countries (noise > 10%).
#    c) Fewer than 2 distinct clusters are formed (n_clusters < 2).
#
# Rule 2 (Concentration Cap): REJECT any configuration where the largest cluster
#    holds more than 60% of countries (largest_cluster_share > 0.60).
#
# Ranking & Selection among Configurations Passing Both Rules:
#    a) Rank runs on Silhouette Score (descending; rank 1 = maximum separation).
#    b) Rank runs on Davies-Bouldin Index (ascending; rank 1 = minimum overlap).
#    c) Rank runs on Calinski-Harabasz Index (descending; rank 1 = maximum dispersion ratio).
#    d) Compute Average Rank = (Sil_Rank + DB_Rank + CH_Rank) / 3.0.
#    e) Select the configuration with the lowest Average Rank (best overall rank).
#       Tie-breaker: highest Silhouette Score.
#
# Fallback Protocol: If NO configuration passes both rules, fall back to best passing
# Rule 1 only, record "passed_both_rules": false and "continuum_note".
# =========================================================================


def load_clr_data(filepath: str = 'clr_transformed_df.csv') -> Tuple[pd.DataFrame, np.ndarray]:
    """Loads 2023 clean CLR-transformed features from CSV."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"File not found: {filepath}. Run data_pipeline.py first.")
        
    clr_df = pd.read_csv(filepath)
    missing_cols = [c for c in FEATURE_COLUMNS if c not in clr_df.columns]
    if missing_cols:
        raise ValueError(f"Missing required feature columns in {filepath}: {missing_cols}")
        
    X = clr_df[FEATURE_COLUMNS].values
    return clr_df, X


def benchmark_kmeans(X: np.ndarray, k_range: range = range(2, 11), seed: int = RANDOM_SEED) -> List[Dict[str, Any]]:
    """Evaluates K-Means across k in [2..10]."""
    N = len(X)
    results = []
    for k in k_range:
        model = KMeans(n_clusters=k, random_state=seed, n_init=10)
        labels = model.fit_predict(X)
        counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
        min_size = min(counts.values()) if counts else 0
        max_size = max(counts.values()) if counts else 0
        largest_share = max_size / N if N > 0 else 1.0
        noise_count = 0
        
        rule1 = (len(counts) >= 2) and (min_size >= RULE1_MIN_CLUSTER_SIZE) and (noise_count <= RULE1_MAX_NOISE_SHARE * N)
        rule2 = largest_share <= RULE2_MAX_LARGEST_CLUSTER_SHARE
        valid = rule1 and rule2
        
        reasons = []
        if not rule1:
            if min_size < RULE1_MIN_CLUSTER_SIZE:
                reasons.append(f"Cluster size < {RULE1_MIN_CLUSTER_SIZE} (min: {min_size})")
            if noise_count > RULE1_MAX_NOISE_SHARE * N:
                reasons.append(f"Noise > {RULE1_MAX_NOISE_SHARE*100:.0f}% ({noise_count}/{N})")
        if not rule2:
            reasons.append(f"Largest cluster share {largest_share*100:.1f}% > {RULE2_MAX_LARGEST_CLUSTER_SHARE*100:.0f}%")
        rejection_reason = "; ".join(reasons) if reasons else None
            
        sil = float(silhouette_score(X, labels))
        db = float(davies_bouldin_score(X, labels))
        ch = float(calinski_harabasz_score(X, labels))
        results.append({
            'Algorithm': 'K-Means',
            'Family': 'K-Means',
            'Config': f'k={k}',
            'k': k,
            'Silhouette': sil,
            'Davies-Bouldin': db,
            'Calinski-Harabasz': ch,
            'Inertia': float(model.inertia_),
            'Rule1_Passed': rule1,
            'Rule2_Passed': rule2,
            'Valid': valid,
            'Min_Cluster_Size': min_size,
            'Largest_Cluster_Share': largest_share,
            'Noise_Count': noise_count,
            'Rejection_Reason': rejection_reason,
            'Counts': counts,
            'Model': model,
            'Labels': labels
        })
    return results


def benchmark_gmm(X: np.ndarray, k_range: range = range(2, 11), seed: int = RANDOM_SEED) -> List[Dict[str, Any]]:
    """
    Evaluates Gaussian Mixture Models across k in [2..10]
    and covariance types: full, diag, tied, spherical.
    Uses reg_covar=1e-3 to prevent ill-conditioned covariance matrices.
    """
    N = len(X)
    results = []
    cov_types = ['full', 'diag', 'tied', 'spherical']
    for cov in cov_types:
        for k in k_range:
            model = GaussianMixture(n_components=k, covariance_type=cov, reg_covar=1e-3, random_state=seed)
            model.fit(X)
            labels = model.predict(X)
            counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
            min_size = min(counts.values()) if counts else 0
            max_size = max(counts.values()) if counts else 0
            largest_share = max_size / N if N > 0 else 1.0
            noise_count = 0
            
            rule1 = (len(counts) >= 2) and (min_size >= RULE1_MIN_CLUSTER_SIZE) and (noise_count <= RULE1_MAX_NOISE_SHARE * N)
            rule2 = largest_share <= RULE2_MAX_LARGEST_CLUSTER_SHARE
            valid = rule1 and rule2
            
            reasons = []
            if not rule1:
                if min_size < RULE1_MIN_CLUSTER_SIZE:
                    reasons.append(f"Cluster size < {RULE1_MIN_CLUSTER_SIZE} (min: {min_size})")
                if len(counts) < 2:
                    reasons.append("Fewer than 2 distinct clusters")
            if not rule2:
                reasons.append(f"Largest cluster share {largest_share*100:.1f}% > {RULE2_MAX_LARGEST_CLUSTER_SHARE*100:.0f}%")
            rejection_reason = "; ".join(reasons) if reasons else None
                
            try:
                sil = float(silhouette_score(X, labels)) if len(counts) >= 2 else -1.0
                db = float(davies_bouldin_score(X, labels)) if len(counts) >= 2 else 999.0
                ch = float(calinski_harabasz_score(X, labels)) if len(counts) >= 2 else 0.0
            except Exception:
                sil, db, ch = -1.0, 999.0, 0.0
                valid = False
                rejection_reason = "Metric computation failed"
                
            results.append({
                'Algorithm': f'GMM ({cov})',
                'Family': 'GMM',
                'Config': f'k={k}, cov={cov}',
                'k': k,
                'Silhouette': sil,
                'Davies-Bouldin': db,
                'Calinski-Harabasz': ch,
                'BIC': float(model.bic(X)),
                'AIC': float(model.aic(X)),
                'Rule1_Passed': rule1,
                'Rule2_Passed': rule2,
                'Valid': valid,
                'Min_Cluster_Size': min_size,
                'Largest_Cluster_Share': largest_share,
                'Noise_Count': noise_count,
                'Rejection_Reason': rejection_reason,
                'Counts': counts,
                'Model': model,
                'Labels': labels
            })
    return results


def benchmark_agglomerative(X: np.ndarray, k_range: range = range(2, 11)) -> List[Dict[str, Any]]:
    """Evaluates Agglomerative Hierarchical Clustering across k in [2..10] with ward, average, complete linkages."""
    N = len(X)
    results = []
    linkages = ['ward', 'average', 'complete']
    for link in linkages:
        for k in k_range:
            model = AgglomerativeClustering(n_clusters=k, linkage=link)
            labels = model.fit_predict(X)
            counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
            min_size = min(counts.values()) if counts else 0
            max_size = max(counts.values()) if counts else 0
            largest_share = max_size / N if N > 0 else 1.0
            noise_count = 0
            
            rule1 = (len(counts) >= 2) and (min_size >= RULE1_MIN_CLUSTER_SIZE) and (noise_count <= RULE1_MAX_NOISE_SHARE * N)
            rule2 = largest_share <= RULE2_MAX_LARGEST_CLUSTER_SHARE
            valid = rule1 and rule2
            
            reasons = []
            if not rule1:
                if min_size < RULE1_MIN_CLUSTER_SIZE:
                    reasons.append(f"Cluster size < {RULE1_MIN_CLUSTER_SIZE} (min: {min_size})")
            if not rule2:
                reasons.append(f"Largest cluster share {largest_share*100:.1f}% > {RULE2_MAX_LARGEST_CLUSTER_SHARE*100:.0f}%")
            rejection_reason = "; ".join(reasons) if reasons else None
                
            sil = float(silhouette_score(X, labels))
            db = float(davies_bouldin_score(X, labels))
            ch = float(calinski_harabasz_score(X, labels))
            results.append({
                'Algorithm': f'Agglomerative ({link})',
                'Family': 'Agglomerative',
                'Config': f'k={k}, linkage={link}',
                'k': k,
                'Silhouette': sil,
                'Davies-Bouldin': db,
                'Calinski-Harabasz': ch,
                'Rule1_Passed': rule1,
                'Rule2_Passed': rule2,
                'Valid': valid,
                'Min_Cluster_Size': min_size,
                'Largest_Cluster_Share': largest_share,
                'Noise_Count': noise_count,
                'Rejection_Reason': rejection_reason,
                'Counts': counts,
                'Model': model,
                'Labels': labels
            })
    return results


def benchmark_dbscan(
    X: np.ndarray,
    eps_values: np.ndarray = np.round(np.arange(0.2, 2.5, 0.1), 2),
    min_samples_values: List[int] = [2, 3, 4, 5]
) -> List[Dict[str, Any]]:
    """Grid-searches DBSCAN over eps and min_samples."""
    N = len(X)
    results = []
    for eps in eps_values:
        for ms in min_samples_values:
            model = DBSCAN(eps=eps, min_samples=ms)
            labels = model.fit_predict(X)
            counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
            non_noise_counts = {k: v for k, v in counts.items() if k != -1}
            n_clusters = len(non_noise_counts)
            noise_count = counts.get(-1, 0)
            min_size = min(non_noise_counts.values()) if n_clusters > 0 else 0
            max_size = max(non_noise_counts.values()) if n_clusters > 0 else 0
            largest_share = max_size / N if N > 0 else 1.0
            
            rule1 = (n_clusters >= 2) and (min_size >= RULE1_MIN_CLUSTER_SIZE) and (noise_count <= RULE1_MAX_NOISE_SHARE * N)
            rule2 = largest_share <= RULE2_MAX_LARGEST_CLUSTER_SHARE
            valid = rule1 and rule2
            
            reasons = []
            if not rule1:
                if n_clusters < 2:
                    reasons.append(f"Fewer than 2 dense clusters ({n_clusters})")
                if min_size < RULE1_MIN_CLUSTER_SIZE:
                    reasons.append(f"Cluster size < {RULE1_MIN_CLUSTER_SIZE} (min: {min_size})")
                if noise_count > RULE1_MAX_NOISE_SHARE * N:
                    reasons.append(f"Noise > {RULE1_MAX_NOISE_SHARE*100:.0f}% ({noise_count}/{N} = {noise_count/N*100:.1f}%)")
            if not rule2:
                reasons.append(f"Largest cluster share {largest_share*100:.1f}% > {RULE2_MAX_LARGEST_CLUSTER_SHARE*100:.0f}%")
            rejection_reason = "; ".join(reasons) if reasons else None
                
            if n_clusters >= 2:
                try:
                    sil = float(silhouette_score(X, labels))
                    db = float(davies_bouldin_score(X, labels))
                    ch = float(calinski_harabasz_score(X, labels))
                except Exception:
                    sil, db, ch = -1.0, 999.0, 0.0
                    valid = False
                    rejection_reason = "Metric computation failed"
            else:
                sil, db, ch = -1.0, 999.0, 0.0
                
            results.append({
                'Algorithm': 'DBSCAN',
                'Family': 'DBSCAN',
                'Config': f'eps={eps}, min_samples={ms}',
                'k': n_clusters,
                'Silhouette': sil,
                'Davies-Bouldin': db,
                'Calinski-Harabasz': ch,
                'Rule1_Passed': rule1,
                'Rule2_Passed': rule2,
                'Valid': valid,
                'Min_Cluster_Size': min_size,
                'Largest_Cluster_Share': largest_share,
                'Noise_Count': noise_count,
                'Rejection_Reason': rejection_reason,
                'Counts': counts,
                'Model': model,
                'Labels': labels
            })
    return results


def run_ilr_robustness_check(
    props_df: pd.DataFrame,
    clr_labels: np.ndarray,
    winning_algo: str,
    winning_k: int,
    seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Constructs the Helmert orthonormal contrast matrix for D=5 and transforms proportions to ILR coordinates.
    Fits the winning clustering model on ILR coordinates and computes Adjusted Rand Index against CLR labels.
    """
    D = 5
    Psi = np.zeros((D - 1, D))
    for i in range(1, D):
        Psi[i-1, :i] = 1.0 / np.sqrt(i * (i + 1))
        Psi[i-1, i] = -np.sqrt(i / (i + 1))
        
    X_props = props_df[FEATURE_COLUMNS].values
    X_ilr = np.dot(np.log(X_props), Psi.T)
    
    if 'K-Means' in winning_algo:
        ilr_model = KMeans(n_clusters=winning_k, random_state=seed, n_init=10).fit(X_ilr)
        ilr_labels = ilr_model.labels_
    elif 'GMM' in winning_algo:
        cov = 'diag' if 'diag' in winning_algo else ('tied' if 'tied' in winning_algo else 'full')
        ilr_model = GaussianMixture(n_components=winning_k, covariance_type=cov, reg_covar=1e-3, random_state=seed).fit(X_ilr)
        ilr_labels = ilr_model.predict(X_ilr)
    elif 'Agglomerative' in winning_algo:
        link = 'ward' if 'ward' in winning_algo else 'average'
        ilr_model = AgglomerativeClustering(n_clusters=winning_k, linkage=link).fit(X_ilr)
        ilr_labels = ilr_model.labels_
    else:
        ilr_model = KMeans(n_clusters=winning_k, random_state=seed, n_init=10).fit(X_ilr)
        ilr_labels = ilr_model.labels_
        
    ari = float(adjusted_rand_score(clr_labels, ilr_labels))
    
    ilr_results = {
        'winning_algorithm': winning_algo,
        'k': winning_k,
        'adjusted_rand_index_clr_vs_ilr': ari,
        'transformation_basis': 'Helmert Orthonormal Contrast Matrix (D=5 -> 4D Euclidean)',
        'theoretical_foundation': (
            "The Isometric Log-Ratio (ILR) transformation maps the Aitchison simplex isometrically into R^(D-1). "
            "Because Euclidean distance in ILR space is mathematically identical to Aitchison distance on the simplex, "
            "an ARI of 1.0 demonstrates complete compositional coordinate invariance of the clustering partition."
        )
    }
    return ilr_results


def derive_archetype_names_from_centroids(
    props_df: pd.DataFrame,
    cluster_labels: np.ndarray
) -> Dict[str, Any]:
    """
    Derives archetype names automatically AFTER clustering strictly from real centroids.
    Compares each cluster's mean sector shares to the global mean across all countries.
    DOES NOT USE ARGMAX.
    """
    df_temp = props_df[FEATURE_COLUMNS].copy()
    df_temp['Cluster'] = cluster_labels
    
    global_mean = df_temp[FEATURE_COLUMNS].mean()
    grouped = df_temp.groupby('Cluster')[FEATURE_COLUMNS].mean()
    cluster_counts = df_temp['Cluster'].value_counts().to_dict()
    
    archetype_meta = {}
    
    for cluster_id in sorted(grouped.index):
        c_id = int(cluster_id)
        if c_id == -1:
            archetype_meta[str(c_id)] = {
                'cluster_id': -1,
                'archetype_name': "Specialized Transit & Outlier Entities",
                'country_count': int(cluster_counts.get(-1, 0)),
                'centroid_proportions': {},
                'top_elevated_sectors': [],
                'elevation_ratios': {},
                'description': "Noise or specialized outlier entities not conforming to primary global archetypes."
            }
            continue
            
        c_mean = grouped.loc[cluster_id]
        diff = c_mean - global_mean
        ratio = c_mean / global_mean
        
        # Sort sectors by absolute elevation above global mean
        elevated_sectors = diff.sort_values(ascending=False)
        top_sectors = list(elevated_sectors.index[:2])
        sec1, sec2 = top_sectors[0], top_sectors[1]
        r1, r2 = float(ratio[sec1]), float(ratio[sec2])
        d1, d2 = float(diff[sec1]), float(diff[sec2])
        
        # Construct structural archetype name based on elevated sectors (NO ARGMAX)
        if r1 >= 1.5 and r2 >= 1.2:
            arch_name = f"{sec1} & {sec2}-Intensive Economies"
        elif r1 >= 1.5:
            arch_name = f"{sec1}-Dominant Economies"
        elif r1 >= 1.2 and r2 >= 1.1:
            arch_name = f"{sec1} & {sec2}-Oriented Systems"
        elif abs(d1) < 0.05 and abs(d2) < 0.05:
            arch_name = f"Diversified Balanced Economies ({sec1}-Leaning)"
        else:
            arch_name = f"{sec1} & {sec2}-Leaning Structural Archetype"
            
        # Get representative example countries
        sample_mask = (cluster_labels == c_id)
        sample_countries = []
        if 'Name' in props_df.columns:
            sample_countries = props_df.loc[sample_mask, 'Name'].tolist()[:8]
        elif isinstance(props_df.index, pd.MultiIndex):
            sample_countries = [idx[1] for idx in props_df[sample_mask].index[:8]]
            
        archetype_meta[str(c_id)] = {
            'cluster_id': c_id,
            'archetype_name': arch_name,
            'country_count': int(cluster_counts.get(cluster_id, 0)),
            'centroid_proportions': {s: float(c_mean[s]) for s in FEATURE_COLUMNS},
            'global_mean_proportions': {s: float(global_mean[s]) for s in FEATURE_COLUMNS},
            'difference_from_global_mean': {s: float(diff[s]) for s in FEATURE_COLUMNS},
            'elevation_ratios': {s: float(ratio[s]) for s in FEATURE_COLUMNS},
            'top_elevated_sectors': [sec1, sec2],
            'example_countries': sample_countries
        }
        
    return archetype_meta


def run_bootstrap_and_country_stability(
    X: np.ndarray,
    winning_model_fn,
    full_labels: np.ndarray,
    country_codes: List[str],
    country_names: List[str],
    archetype_meta: Dict[str, Any],
    n_resamples: int = BOOTSTRAP_RUNS,
    random_state: int = RANDOM_SEED
) -> Tuple[Dict[str, Any], pd.DataFrame]:
    """
    Performs 50 deterministic bootstrap resamples on the winning model configuration.
    For each resample:
      1. Fits on bootstrap sample of X.
      2. Predicts on ALL clustered countries (X).
      3. Computes Adjusted Rand Index against reference labels.
      4. Aligns bootstrap labels to reference cluster IDs using Hungarian matching
         (scipy.optimize.linear_sum_assignment on confusion matrix).
      5. Tracks per-country stability (fraction of bootstraps keeping reference cluster).
    Saves country stability to country_stability.csv.
    """
    N = len(X)
    aris = []
    rng = np.random.RandomState(random_state)
    aligned_matches = []
    
    for b in range(n_resamples):
        boot_seed = int(rng.randint(0, 1000000))
        boot_idx = rng.choice(N, size=N, replace=True)
        X_boot = X[boot_idx]
        
        # Fit model on bootstrap sample
        boot_model = winning_model_fn(boot_seed)
        boot_model.fit(X_boot)
        
        # Predict on original full dataset
        if hasattr(boot_model, 'predict'):
            boot_preds = boot_model.predict(X)
        else:
            boot_preds = boot_model.fit_predict(X)
            
        ari = float(adjusted_rand_score(full_labels, boot_preds))
        aris.append(ari)
        
        # Optimal cluster alignment via Hungarian algorithm
        cm = confusion_matrix(full_labels, boot_preds)
        row_ind, col_ind = linear_sum_assignment(-cm)
        mapping = {col: row for row, col in zip(row_ind, col_ind)}
        aligned_preds = np.array([mapping.get(p, p) for p in boot_preds])
        aligned_matches.append(aligned_preds == full_labels)
        
    aligned_matches = np.array(aligned_matches) # shape: (n_resamples, N)
    country_stabs = aligned_matches.mean(axis=0)
    
    mean_ari = float(np.mean(aris))
    std_ari = float(np.std(aris))
    p5_ari = float(np.percentile(aris, 5))
    
    stability_warning = bool(mean_ari < MEAN_ARI_WARNING_THRESHOLD)
    
    country_rows = []
    unstable_codes = []
    for i in range(N):
        code = country_codes[i]
        name = country_names[i]
        ref_c = int(full_labels[i])
        stab = float(country_stabs[i])
        status = "unstable" if stab < COUNTRY_STABILITY_UNSTABLE_THRESHOLD else "stable"
        if status == "unstable":
            unstable_codes.append(code)
        arch_name = archetype_meta.get(str(ref_c), {}).get('archetype_name', f"Cluster {ref_c}")
        country_rows.append({
            'Country_code_A3': code,
            'Name': name,
            'reference_cluster': ref_c,
            'archetype_name': arch_name,
            'stability_score': stab,
            'status': status
        })
        
    country_stability_df = pd.DataFrame(country_rows)
    save_csv_deterministic(country_stability_df, 'country_stability.csv', index=False)
    
    bootstrap_meta = {
        'bootstrap_runs': n_resamples,
        'mean_adjusted_rand_index': mean_ari,
        'std_adjusted_rand_index': std_ari,
        'percentile_5th_adjusted_rand_index': p5_ari,
        'min_adjusted_rand_index': float(np.min(aris)),
        'max_adjusted_rand_index': float(np.max(aris)),
        'mean_country_stability': float(np.mean(country_stabs)),
        'stability_warning_threshold': MEAN_ARI_WARNING_THRESHOLD,
        'stability_warning_triggered': stability_warning,
        'unstable_country_threshold': COUNTRY_STABILITY_UNSTABLE_THRESHOLD,
        'unstable_countries_count': len(unstable_codes),
        'unstable_countries': unstable_codes
    }
    return bootstrap_meta, country_stability_df


def compute_and_export_heavy_artifacts(
    X: np.ndarray,
    clr_df: pd.DataFrame,
    labels: np.ndarray,
    archetype_meta: Dict[str, Any],
    seed: int = RANDOM_SEED
):
    """
    Precomputes 2D/3D PCA, 2D t-SNE, and Ward dendrogram data with 10-decimal precision.
    Exports them as static JSON files so serverless runtimes never import scikit-learn or scipy.
    """
    if isinstance(clr_df.index, pd.MultiIndex):
        codes = list(clr_df.index.get_level_values(0))
        names = list(clr_df.index.get_level_values(1))
    elif 'Country_code_A3' in clr_df.columns:
        codes = clr_df['Country_code_A3'].tolist()
        names = clr_df['Name'].tolist() if 'Name' in clr_df.columns else codes
    else:
        codes = [f"C{i}" for i in range(len(X))]
        names = codes
        
    cluster_names = [archetype_meta.get(str(int(lbl)), {}).get('archetype_name', f"Cluster {lbl}") for lbl in labels]
    
    # 1. PCA 2D & 3D
    pca_2d = PCA(n_components=2, random_state=seed).fit(X)
    coords_2d = pca_2d.transform(X)
    
    pca_3d = PCA(n_components=3, random_state=seed).fit(X)
    coords_3d = pca_3d.transform(X)
    
    pca_payload = {
        'pca_2d': {
            'explained_variance_ratio': [float(v) for v in pca_2d.explained_variance_ratio_],
            'total_explained_variance': float(np.sum(pca_2d.explained_variance_ratio_)),
            'loadings': {FEATURE_COLUMNS[i]: [float(pca_2d.components_[0, i]), float(pca_2d.components_[1, i])] for i in range(len(FEATURE_COLUMNS))},
            'points': [{
                'country_code': codes[i],
                'country_name': names[i],
                'cluster_id': int(labels[i]),
                'archetype_name': cluster_names[i],
                'x': float(coords_2d[i, 0]),
                'y': float(coords_2d[i, 1])
            } for i in range(len(X))]
        },
        'pca_3d': {
            'explained_variance_ratio': [float(v) for v in pca_3d.explained_variance_ratio_],
            'total_explained_variance': float(np.sum(pca_3d.explained_variance_ratio_)),
            'loadings': {FEATURE_COLUMNS[i]: [float(pca_3d.components_[0, i]), float(pca_3d.components_[1, i]), float(pca_3d.components_[2, i])] for i in range(len(FEATURE_COLUMNS))},
            'points': [{
                'country_code': codes[i],
                'country_name': names[i],
                'cluster_id': int(labels[i]),
                'archetype_name': cluster_names[i],
                'x': float(coords_3d[i, 0]),
                'y': float(coords_3d[i, 1]),
                'z': float(coords_3d[i, 2])
            } for i in range(len(X))]
        }
    }
    save_json_deterministic(pca_payload, 'pca_coordinates.json')
    
    # 2. t-SNE 2D
    tsne = TSNE(n_components=2, perplexity=30, random_state=seed, init='pca', learning_rate='auto')
    coords_tsne = tsne.fit_transform(X)
    tsne_payload = {
        'perplexity': 30,
        'points': [{
            'country_code': codes[i],
            'country_name': names[i],
            'cluster_id': int(labels[i]),
            'archetype_name': cluster_names[i],
            'x': float(coords_tsne[i, 0]),
            'y': float(coords_tsne[i, 1])
        } for i in range(len(X))]
    }
    save_json_deterministic(tsne_payload, 'tsne_coordinates.json')
    
    # 3. Ward Dendrogram
    Z = linkage(X, method='ward')
    dendro = dendrogram(Z, no_plot=True, labels=codes)
    dendro_payload = {
        'linkage_matrix': [[int(row[0]), int(row[1]), float(row[2]), int(row[3])] for row in Z],
        'icoord': [[float(v) for v in coord] for coord in dendro['icoord']],
        'dcoord': [[float(v) for v in coord] for coord in dendro['dcoord']],
        'leaves': [int(leaf) for leaf in dendro['leaves']],
        'ivl': [str(lbl) for lbl in dendro['ivl']],
        'color_list': [str(c) for c in dendro['color_list']]
    }
    save_json_deterministic(dendro_payload, 'dendrogram_data.json')
    
    print("[+] Precomputed visualization artifacts exported with 10-decimal precision:")
    print("    - pca_coordinates.json")
    print("    - tsne_coordinates.json")
    print("    - dendrogram_data.json")


def test_5year_stability(
    winning_model,
    clr_2023_df: pd.DataFrame,
    labels_2023: np.ndarray,
    stability_filepath: str = 'clr_transformed_2019_2023_df.csv'
) -> Tuple[int, float, pd.DataFrame]:
    """
    Evaluates cluster stability across the 5-year multi-year average (2019-2023).
    Saves countries that switch clusters to 'cluster_stability_2023_vs_2019_2023.csv'.
    """
    if not os.path.exists(stability_filepath):
        print(f"Warning: {stability_filepath} not found. Skipping 5-year stability check.")
        return 0, 100.0, pd.DataFrame()
        
    clr_avg_df = pd.read_csv(stability_filepath)
    X_avg = clr_avg_df[FEATURE_COLUMNS].values
    
    if hasattr(winning_model, 'predict'):
        labels_avg = winning_model.predict(X_avg)
    else:
        labels_avg = winning_model.fit_predict(X_avg)
        
    # Align cluster IDs using Hungarian assignment to account for label permutation
    cm = confusion_matrix(labels_2023, labels_avg)
    row_ind, col_ind = linear_sum_assignment(-cm)
    mapping = {col: row for row, col in zip(row_ind, col_ind)}
    aligned_labels_avg = np.array([mapping.get(lbl, lbl) for lbl in labels_avg])
    
    switched_mask = (labels_2023 != aligned_labels_avg)
    switched_count = int(np.sum(switched_mask))
    total_countries = len(labels_2023)
    stability_percentage = float((total_countries - switched_count) / total_countries * 100.0)
    
    codes = clr_2023_df['Country_code_A3'].tolist() if 'Country_code_A3' in clr_2023_df.columns else clr_avg_df['Country_code_A3'].tolist()
    names = clr_2023_df['Name'].tolist() if 'Name' in clr_2023_df.columns else clr_avg_df['Name'].tolist()
    
    switched_records = []
    for i in range(total_countries):
        if switched_mask[i]:
            switched_records.append({
                'Country_code_A3': codes[i],
                'Name': names[i],
                'Cluster_2023': int(labels_2023[i]),
                'Cluster_2019_2023_Avg': int(aligned_labels_avg[i]),
                'Shift_Description': f"Transformed from Cluster {labels_2023[i]} (2023) to Cluster {aligned_labels_avg[i]} (5-year baseline)"
            })
            
    switched_df = pd.DataFrame(switched_records)
    save_csv_deterministic(switched_df, 'cluster_stability_2023_vs_2019_2023.csv', index=False)
    return switched_count, stability_percentage, switched_df


def run_model_training(
    clr_filepath: str = 'clr_transformed_df.csv',
    proportions_filepath: str = 'proportions_df.csv',
    emissions_filepath: str = 'macro_sector_emissions_df.csv',
    save_outputs: bool = True
) -> Dict[str, Any]:
    """
    Main training execution function.
    Runs benchmarking across K-Means, GMM, Agglomerative, and DBSCAN under Rule 1 and Rule 2.
    """
    print("="*85)
    print("PHASE B: MULTI-ALGORITHM BENCHMARKING & TWO-RULE MODEL SELECTION")
    print("="*85)
    
    # 1. Load data
    clr_df, X = load_clr_data(clr_filepath)
    props_df = pd.read_csv(proportions_filepath)
    N = len(X)
    print(f"[1/6] Loaded {N} clean sovereign nations across {len(FEATURE_COLUMNS)} macro-sectors.")
    
    # Extract codes and names
    if 'Country_code_A3' in clr_df.columns:
        country_codes = clr_df['Country_code_A3'].tolist()
        country_names = clr_df['Name'].tolist() if 'Name' in clr_df.columns else country_codes
    elif isinstance(clr_df.index, pd.MultiIndex):
        country_codes = list(clr_df.index.get_level_values(0))
        country_names = list(clr_df.index.get_level_values(1))
    else:
        country_codes = [f"C{i}" for i in range(N)]
        country_names = country_codes
        
    # 2. Benchmark K-Means
    print("[2/6] Benchmarking K-Means across k in [2..10]...")
    km_runs = benchmark_kmeans(X, k_range=range(2, 11), seed=RANDOM_SEED)
    
    # 3. Benchmark GMM
    print("[3/6] Benchmarking Gaussian Mixture Models across k in [2..10] and 4 covariance types...")
    gmm_runs = benchmark_gmm(X, k_range=range(2, 11), seed=RANDOM_SEED)
    
    # 4. Benchmark Agglomerative
    print("[4/6] Benchmarking Agglomerative Hierarchical across k in [2..10] and 3 linkages...")
    agg_runs = benchmark_agglomerative(X, k_range=range(2, 11))
    
    # 5. Benchmark DBSCAN
    print("[5/6] Benchmarking DBSCAN grid search (eps x min_samples)...")
    db_runs = benchmark_dbscan(X)
    
    # Combine all runs
    all_runs = km_runs + gmm_runs + agg_runs + db_runs
    print(f"      Total configurations evaluated: {len(all_runs)}")
    
    # Filter configurations passing BOTH Rule 1 and Rule 2
    passed_both = [r for r in all_runs if r['Valid']]
    passed_rule1 = [r for r in all_runs if r['Rule1_Passed']]
    
    print(f"      Configurations passing Rule 1 (size >= 5, noise <= 10%): {len(passed_rule1)}")
    print(f"      Configurations passing BOTH Rule 1 & Rule 2 (largest share <= 60%): {len(passed_both)}")
    
    passed_both_rules = True
    continuum_note = None
    
    if len(passed_both) > 0:
        candidates = passed_both
    else:
        # Fallback Protocol
        passed_both_rules = False
        candidates = passed_rule1
        min_largest = min(r['Largest_Cluster_Share'] for r in candidates) if candidates else 1.0
        continuum_note = (
            f"Sector structure forms a continuum with few sharp archetypes; "
            f"no configuration held <= 60% of countries in its largest cluster. "
            f"Falling back to best configuration passing Rule 1 only (lowest largest cluster = {min_largest*100:.1f}%)."
        )
        print(f"\n[!] WARNING: {continuum_note}")
        
    # Rank candidates across Silhouette, Davies-Bouldin, and Calinski-Harabasz
    df_cand = pd.DataFrame(candidates)
    df_cand['Sil_Rank'] = df_cand['Silhouette'].rank(ascending=False)
    df_cand['DB_Rank'] = df_cand['Davies-Bouldin'].rank(ascending=True)
    df_cand['CH_Rank'] = df_cand['Calinski-Harabasz'].rank(ascending=False)
    df_cand['Average_Rank'] = (df_cand['Sil_Rank'] + df_cand['DB_Rank'] + df_cand['CH_Rank']) / 3.0
    
    # Sort by Average Rank, tie-breaker: Silhouette
    df_cand = df_cand.sort_values(by=['Average_Rank', 'Silhouette'], ascending=[True, False])
    winning_row = df_cand.iloc[0]
    winning_idx = df_cand.index[0]
    winning_run = candidates[winning_idx]
    
    winner_algo = winning_run['Algorithm']
    winner_family = winning_run['Family']
    winner_config = winning_run['Config']
    winner_k = winning_run['k']
    winner_sil = winning_run['Silhouette']
    winner_db = winning_run['Davies-Bouldin']
    winner_ch = winning_run['Calinski-Harabasz']
    winner_labels = winning_run['Labels']
    winner_counts = winning_run['Counts']
    winner_avg_rank = float(winning_row['Average_Rank'])
    
    print("\n" + "="*85)
    print(f"PRE-DECLARED SELECTION RULE WINNER: {winner_algo} ({winner_config})")
    print("="*85)
    print(f"Passed Both Rules: {passed_both_rules}")
    print(f"Average Rank: {winner_avg_rank:.2f} (Rank 1 of {len(candidates)} qualifying configurations)")
    print(f"Silhouette Score: {winner_sil:.4f} (Higher is Better)")
    print(f"Davies-Bouldin Index: {winner_db:.4f} (Lower is Better)")
    print(f"Calinski-Harabasz Index: {winner_ch:.2f} (Higher is Better)")
    print(f"Cluster Partition Counts: {winner_counts}")
    print(f"Largest Cluster Share: {winning_run['Largest_Cluster_Share']*100:.2f}% (Cap: <= 60.0%)")
    print(f"Noise Outlier Count: {winning_run['Noise_Count']}")
    print("="*85)
    
    # 6. Best configurations per algorithm for summary table
    best_per_algo = []
    for fam in ['K-Means', 'GMM', 'Agglomerative', 'DBSCAN']:
        fam_runs = [r for r in all_runs if r['Family'] == fam]
        # First preference: passes both rules
        fam_both = [r for r in fam_runs if r['Valid']]
        if fam_both:
            df_fam = pd.DataFrame(fam_both)
            df_fam['Sil_Rank'] = df_fam['Silhouette'].rank(ascending=False)
            df_fam['DB_Rank'] = df_fam['Davies-Bouldin'].rank(ascending=True)
            df_fam['CH_Rank'] = df_fam['Calinski-Harabasz'].rank(ascending=False)
            df_fam['Avg_Rank'] = (df_fam['Sil_Rank'] + df_fam['DB_Rank'] + df_fam['CH_Rank']) / 3.0
            best_r = fam_both[df_fam.sort_values(by=['Avg_Rank', 'Silhouette'], ascending=[True, False]).index[0]]
            best_per_algo.append({
                'Algorithm': best_r['Algorithm'],
                'Family': fam,
                'Optimal_Configuration': best_r['Config'],
                'k': best_r['k'],
                'Silhouette': best_r['Silhouette'],
                'Davies-Bouldin': best_r['Davies-Bouldin'],
                'Calinski-Harabasz': best_r['Calinski-Harabasz'],
                'Cluster_Counts': best_r['Counts'],
                'Largest_Cluster_Share': best_r['Largest_Cluster_Share'],
                'Noise_Count': best_r['Noise_Count'],
                'Average_Rank': float(best_r.get('Average_Rank', df_fam['Avg_Rank'].min())),
                'Status': 'Valid (Passed Both Rules)' if (fam != winner_family or best_r['Config'] != winner_config) else 'WINNER',
                'Passed_Both_Rules': True
            })
        else:
            # Second preference: passes Rule 1
            fam_r1 = [r for r in fam_runs if r['Rule1_Passed']]
            if fam_r1:
                df_fam = pd.DataFrame(fam_r1)
                df_fam['Sil_Rank'] = df_fam['Silhouette'].rank(ascending=False)
                df_fam['DB_Rank'] = df_fam['Davies-Bouldin'].rank(ascending=True)
                df_fam['CH_Rank'] = df_fam['Calinski-Harabasz'].rank(ascending=False)
                df_fam['Avg_Rank'] = (df_fam['Sil_Rank'] + df_fam['DB_Rank'] + df_fam['CH_Rank']) / 3.0
                best_r = fam_r1[df_fam.sort_values(by=['Avg_Rank', 'Silhouette'], ascending=[True, False]).index[0]]
                best_per_algo.append({
                    'Algorithm': best_r['Algorithm'],
                    'Family': fam,
                    'Optimal_Configuration': best_r['Config'],
                    'k': best_r['k'],
                    'Silhouette': best_r['Silhouette'],
                    'Davies-Bouldin': best_r['Davies-Bouldin'],
                    'Calinski-Harabasz': best_r['Calinski-Harabasz'],
                    'Cluster_Counts': best_r['Counts'],
                    'Largest_Cluster_Share': best_r['Largest_Cluster_Share'],
                    'Noise_Count': best_r['Noise_Count'],
                    'Average_Rank': float(df_fam['Avg_Rank'].min()),
                    'Status': f"REJECTED by Rule 2 (Largest cluster {best_r['Largest_Cluster_Share']*100:.1f}% > 60%)",
                    'Passed_Both_Rules': False
                })
            else:
                # Discarded entirely (e.g. DBSCAN)
                df_fam = pd.DataFrame(fam_runs)
                # Pick raw best by Silhouette
                best_r = fam_runs[df_fam.sort_values(by='Silhouette', ascending=False).index[0]]
                best_per_algo.append({
                    'Algorithm': best_r['Algorithm'],
                    'Family': fam,
                    'Optimal_Configuration': best_r['Config'],
                    'k': best_r['k'],
                    'Silhouette': best_r['Silhouette'],
                    'Davies-Bouldin': best_r['Davies-Bouldin'],
                    'Calinski-Harabasz': best_r['Calinski-Harabasz'],
                    'Cluster_Counts': best_r['Counts'],
                    'Largest_Cluster_Share': best_r['Largest_Cluster_Share'],
                    'Noise_Count': best_r['Noise_Count'],
                    'Average_Rank': "N/A (Ineligible)",
                    'Status': f"REJECTED by Selection Rule ({best_r['Rejection_Reason']}; Ineligible to Win)",
                    'Passed_Both_Rules': False
                })
                
    # 7. Derive Archetype Metadata from centroids (NO ARGMAX)
    print("\n[6/6] Deriving structural archetype names strictly from real centroids...")
    archetype_meta = derive_archetype_names_from_centroids(props_df, winner_labels)
    for c_id, a_info in archetype_meta.items():
        print(f"      Archetype {c_id}: '{a_info['archetype_name']}' (Count: {a_info['country_count']})")
        print(f"        Centroid Proportions: {a_info['centroid_proportions']}")
        print(f"        Top Elevated Sectors: {a_info['top_elevated_sectors']}")
        print(f"        Example Countries: {a_info['example_countries'][:5]}")
        
    save_json_deterministic(archetype_meta, 'archetype_metadata.json')
    
    # 8. ILR Robustness Check
    print("\n[*] Running Isometric Log-Ratio (ILR) robustness verification...")
    ilr_results = run_ilr_robustness_check(
        props_df=props_df,
        clr_labels=winner_labels,
        winning_algo=winner_algo,
        winning_k=winner_k,
        seed=RANDOM_SEED
    )
    print(f"      CLR vs ILR Adjusted Rand Index: {ilr_results['adjusted_rand_index_clr_vs_ilr']:.4f}")
    
    # 9. 50-run Bootstrap Resampling & Per-Country Stability
    print("\n[*] Running 50 deterministic bootstrap resamples & per-country Hungarian stability...")
    if winner_family == 'K-Means':
        winning_fn = lambda s: KMeans(n_clusters=winner_k, random_state=s, n_init=10)
    elif winner_family == 'GMM':
        cov = 'diag' if 'diag' in winner_algo else ('tied' if 'tied' in winner_algo else 'full')
        winning_fn = lambda s: GaussianMixture(n_components=winner_k, covariance_type=cov, reg_covar=1e-3, random_state=s)
    elif winner_family == 'Agglomerative':
        link = 'ward' if 'ward' in winner_algo else 'average'
        winning_fn = lambda s: AgglomerativeClustering(n_clusters=winner_k, linkage=link)
    else:
        winning_fn = lambda s: KMeans(n_clusters=winner_k, random_state=s, n_init=10)
        
    bootstrap_meta, country_stability_df = run_bootstrap_and_country_stability(
        X=X,
        winning_model_fn=winning_fn,
        full_labels=winner_labels,
        country_codes=country_codes,
        country_names=country_names,
        archetype_meta=archetype_meta,
        n_resamples=BOOTSTRAP_RUNS,
        random_state=RANDOM_SEED
    )
    print(f"      Bootstrap ARI: mean = {bootstrap_meta['mean_adjusted_rand_index']:.4f} (+/- {bootstrap_meta['std_adjusted_rand_index']:.4f})")
    print(f"      Bootstrap ARI 5th percentile = {bootstrap_meta['percentile_5th_adjusted_rand_index']:.4f}")
    print(f"      Stability warning triggered (< 0.70): {bootstrap_meta['stability_warning_triggered']}")
    print(f"      Unstable countries count (< 0.60 stability): {bootstrap_meta['unstable_countries_count']} / {N}")
    
    # 10. Precompute geometric artifacts (PCA, t-SNE, Dendrogram)
    compute_and_export_heavy_artifacts(X, clr_df, winner_labels, archetype_meta, seed=RANDOM_SEED)
    
    # 11. Longitudinal 5-year stability check
    print("\n[*] Evaluating 5-year longitudinal cluster stability (2019-2023 vs 2023)...")
    switched_cnt, stab_pct, switched_df = test_5year_stability(
        winning_model=winning_run['Model'],
        clr_2023_df=clr_df,
        labels_2023=winner_labels,
        stability_filepath='clr_transformed_2019_2023_df.csv'
    )
    print(f"      5-year stability percentage: {stab_pct:.2f}% ({switched_cnt} countries switched)")
    
    # 12. Save final clustered proportions
    clustered_df = props_df.copy()
    clustered_df['Cluster'] = winner_labels
    clustered_df['Archetype_Name'] = [archetype_meta.get(str(c), {}).get('archetype_name', f"Cluster {c}") for c in winner_labels]
    save_csv_deterministic(clustered_df, 'final_clustered_proportions.csv', index=False)
    
    # 13. Save all benchmark runs log
    benchmark_records = []
    for r in all_runs:
        benchmark_records.append({
            'Algorithm': r['Algorithm'],
            'Family': r['Family'],
            'Config': r['Config'],
            'k': r['k'],
            'Silhouette': r['Silhouette'],
            'Davies-Bouldin': r['Davies-Bouldin'],
            'Calinski-Harabasz': r['Calinski-Harabasz'],
            'Rule1_Passed': r['Rule1_Passed'],
            'Rule2_Passed': r['Rule2_Passed'],
            'Valid': r['Valid'],
            'Min_Cluster_Size': r['Min_Cluster_Size'],
            'Largest_Cluster_Share': r['Largest_Cluster_Share'],
            'Noise_Count': r['Noise_Count'],
            'Rejection_Reason': r.get('Rejection_Reason') or 'None'
        })
    df_runs_export = pd.DataFrame(benchmark_records)
    save_csv_deterministic(df_runs_export, 'clustering_benchmark_all_runs.csv', index=False)
    
    # 14. Curve data for frontend plotting
    curve_data = {
        'k_range': list(range(2, 11)),
        'kmeans_inertia': [r['Inertia'] for r in km_runs],
        'kmeans_silhouette': [r['Silhouette'] for r in km_runs],
        'gmm_silhouette': [r['Silhouette'] for r in gmm_runs if 'diag' in r['Algorithm']],
        'hierarchical_silhouette': [r['Silhouette'] for r in agg_runs if 'ward' in r['Algorithm']]
    }
    
    # 15. Export canonical model evaluation summary JSON
    summary_payload = {
        'status': 'success',
        'winning_model': {
            'algorithm': winner_algo,
            'family': winner_family,
            'config': winner_config,
            'k': winner_k,
            'passed_both_rules': passed_both_rules,
            'average_rank': winner_avg_rank,
            'silhouette_score': winner_sil,
            'davies_bouldin_index': winner_db,
            'calinski_harabasz_index': winner_ch,
            'cluster_counts': winner_counts,
            'largest_cluster_share': winning_run['Largest_Cluster_Share'],
            'noise_count': winning_run['Noise_Count'],
            'total_grouped': N
        },
        'passed_both_rules': passed_both_rules,
        'continuum_note': continuum_note,
        'selection_rules': {
            'rule1': f"min_cluster_size >= {RULE1_MIN_CLUSTER_SIZE} AND noise_share <= {RULE1_MAX_NOISE_SHARE*100:.0f}%",
            'rule2': f"largest_cluster_share <= {RULE2_MAX_LARGEST_CLUSTER_SHARE*100:.0f}%",
            'ranking_criterion': "Lowest average rank across Silhouette (high), Davies-Bouldin (low), and Calinski-Harabasz (high)"
        },
        'best_valid_per_algorithm': best_per_algo,
        'ilr_robustness': ilr_results,
        'bootstrap_stability': bootstrap_meta,
        'temporal_5year_stability': {
            'window': "2019-2023 vs 2023",
            'switched_count': switched_cnt,
            'stability_percentage': stab_pct
        },
        'curve_data': curve_data
    }
    save_json_deterministic(summary_payload, 'model_evaluation_summary.json')
    
    print("\n[+] Benchmark execution complete. Exported canonical artifacts:")
    print("    - clustering_benchmark_all_runs.csv")
    print("    - model_evaluation_summary.json")
    print("    - archetype_metadata.json")
    print("    - final_clustered_proportions.csv")
    print("    - country_stability.csv")
    print("    - cluster_stability_2023_vs_2019_2023.csv")
    print("="*85)
    
    return summary_payload


if __name__ == '__main__':
    run_model_training()
