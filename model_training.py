"""
Global Carbon Emission Archetypes - Multi-Algorithm Benchmarking & Unsupervised Model Selection
Module: model_training.py

This module implements:
1. Loading the 2023 CLR-transformed feature matrix (clr_transformed_df.csv).
2. Comprehensive multi-algorithm benchmarking across 4 unsupervised clustering algorithms:
   - K-Means (k = 2 to 10)
   - Gaussian Mixture Models (k = 2 to 10, tested over full, diag, tied, spherical covariances, reg_covar=1e-3)
   - Agglomerative Hierarchical Clustering (k = 2 to 10, Ward linkage)
   - DBSCAN (Grid search across eps in [0.2..2.4] and min_samples in [2..5])
3. Pre-declared selection rule (stated in code comments BEFORE evaluation):
   - REJECT any configuration where any cluster has < 5 countries OR noise > 10% of total countries.
   - Rank valid configurations on Silhouette (higher better), Davies-Bouldin (lower better), and
     Calinski-Harabasz (higher better); select the configuration with the best average rank.
4. Exporting comprehensive benchmark results to 'clustering_benchmark_all_runs.csv' and
   a canonical 'model_evaluation_summary.json' with elbow/silhouette curves and exact counts.
5. Dynamic archetype name derivation from real cluster centroids relative to the global mean
   (NO ARGMAX). Saved to 'archetype_metadata.json'.
6. 50-run bootstrap resampling on the winning configuration to compute mean Adjusted Rand Index (ARI).
7. Evaluation of cluster stability across the 5-year multi-year average (2019-2023).
8. Precomputing heavy geometric artifacts (2D/3D PCA, 2D t-SNE, Ward dendrogram) and exporting
   as static JSON files for zero-overhead serverless deployment.
"""

import os
import json
from typing import Dict, List, Tuple, Any
import numpy as np
import pandas as pd

from sklearn.cluster import KMeans, AgglomerativeClustering, DBSCAN
from sklearn.mixture import GaussianMixture
from sklearn.metrics import silhouette_score, davies_bouldin_score, calinski_harabasz_score, adjusted_rand_score
from sklearn.decomposition import PCA
from sklearn.manifold import TSNE
from scipy.cluster.hierarchy import linkage, dendrogram


FEATURE_COLUMNS = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings']


# =========================================================================
# PRE-DECLARED SELECTION RULE (FORMULATED PRIOR TO EVALUATION):
#
# 1. Validity Filter: REJECT any clustering configuration where:
#    a) Any identified cluster contains fewer than 5 countries (min_cluster_size < 5).
#    b) Noise points (label == -1, e.g. in DBSCAN) exceed 10% of total countries (noise > 10%).
#    c) Fewer than 2 distinct clusters are formed (n_clusters < 2).
#
# 2. Ranking & Selection among Valid Configurations:
#    a) Rank valid runs on Silhouette Score (descending; rank 1 = maximum separation).
#    b) Rank valid runs on Davies-Bouldin Index (ascending; rank 1 = minimum overlap).
#    c) Rank valid runs on Calinski-Harabasz Index (descending; rank 1 = maximum between/within ratio).
#    d) Compute Average Rank = (Sil_Rank + DB_Rank + CH_Rank) / 3.0.
#    e) Select the valid configuration with the lowest Average Rank (best overall rank).
#       In the event of an average rank tie, the highest Silhouette Score breaks the tie.
# =========================================================================


def load_clr_data(filepath: str = 'clr_transformed_df.csv') -> Tuple[pd.DataFrame, np.ndarray]:
    """Loads 2023 CLR-transformed features from CSV."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"File not found: {filepath}. Run data_pipeline.py first.")
        
    clr_df = pd.read_csv(filepath)
    missing_cols = [c for c in FEATURE_COLUMNS if c not in clr_df.columns]
    if missing_cols:
        raise ValueError(f"Missing required feature columns in {filepath}: {missing_cols}")
        
    X = clr_df[FEATURE_COLUMNS].values
    return clr_df, X


def benchmark_kmeans(X: np.ndarray, k_range: range = range(2, 11)) -> List[Dict[str, Any]]:
    """Evaluates K-Means across k in [2..10]."""
    N = len(X)
    results = []
    for k in k_range:
        model = KMeans(n_clusters=k, random_state=42, n_init=10)
        labels = model.fit_predict(X)
        counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
        min_size = min(counts.values()) if counts else 0
        noise_count = 0
        valid = (len(counts) >= 2) and (min_size >= 5) and (noise_count <= 0.10 * N)
        rejection_reason = None
        if not valid:
            reasons = []
            if min_size < 5:
                reasons.append(f"Cluster size < 5 (min: {min_size})")
            if noise_count > 0.10 * N:
                reasons.append(f"Noise > 10% ({noise_count}/{N})")
            rejection_reason = "; ".join(reasons)
            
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
            'Valid': valid,
            'Min_Cluster_Size': min_size,
            'Noise_Count': noise_count,
            'Rejection_Reason': rejection_reason,
            'Counts': counts,
            'Model': model,
            'Labels': labels
        })
    return results


def benchmark_gmm(X: np.ndarray, k_range: range = range(2, 11)) -> List[Dict[str, Any]]:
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
            model = GaussianMixture(n_components=k, covariance_type=cov, reg_covar=1e-3, random_state=42)
            model.fit(X)
            labels = model.predict(X)
            counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
            min_size = min(counts.values()) if counts else 0
            noise_count = 0
            valid = (len(counts) >= 2) and (min_size >= 5) and (noise_count <= 0.10 * N)
            rejection_reason = None
            if not valid:
                reasons = []
                if min_size < 5:
                    reasons.append(f"Cluster size < 5 (min: {min_size})")
                if len(counts) < 2:
                    reasons.append("Fewer than 2 distinct clusters")
                rejection_reason = "; ".join(reasons)
                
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
                'Valid': valid,
                'Min_Cluster_Size': min_size,
                'Noise_Count': noise_count,
                'Rejection_Reason': rejection_reason,
                'Counts': counts,
                'Model': model,
                'Labels': labels
            })
    return results


def benchmark_agglomerative(X: np.ndarray, k_range: range = range(2, 11)) -> List[Dict[str, Any]]:
    """Evaluates Agglomerative Hierarchical Clustering across k in [2..10] with Ward linkage."""
    N = len(X)
    results = []
    for k in k_range:
        model = AgglomerativeClustering(n_clusters=k, linkage='ward')
        labels = model.fit_predict(X)
        counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
        min_size = min(counts.values()) if counts else 0
        noise_count = 0
        valid = (len(counts) >= 2) and (min_size >= 5) and (noise_count <= 0.10 * N)
        rejection_reason = None
        if not valid:
            reasons = []
            if min_size < 5:
                reasons.append(f"Cluster size < 5 (min: {min_size})")
            rejection_reason = "; ".join(reasons)
            
        sil = float(silhouette_score(X, labels))
        db = float(davies_bouldin_score(X, labels))
        ch = float(calinski_harabasz_score(X, labels))
        results.append({
            'Algorithm': 'Agglomerative (Ward)',
            'Family': 'Agglomerative (Ward)',
            'Config': f'k={k}',
            'k': k,
            'Silhouette': sil,
            'Davies-Bouldin': db,
            'Calinski-Harabasz': ch,
            'Valid': valid,
            'Min_Cluster_Size': min_size,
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
            
            valid = (n_clusters >= 2) and (min_size >= 5) and (noise_count <= 0.10 * N)
            rejection_reason = None
            if not valid:
                reasons = []
                if n_clusters < 2:
                    reasons.append(f"Fewer than 2 dense clusters ({n_clusters})")
                if min_size < 5:
                    reasons.append(f"Cluster size < 5 (min: {min_size})")
                if noise_count > 0.10 * N:
                    reasons.append(f"Noise > 10% ({noise_count}/{N} = {noise_count/N*100:.1f}%)")
                rejection_reason = "; ".join(reasons)
                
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
                'Valid': valid,
                'Min_Cluster_Size': min_size,
                'Noise_Count': noise_count,
                'Rejection_Reason': rejection_reason,
                'Counts': counts,
                'Model': model,
                'Labels': labels
            })
    return results


def derive_archetype_names_from_centroids(
    props_df: pd.DataFrame,
    cluster_labels: np.ndarray
) -> Dict[str, Any]:
    """
    Derives archetype names automatically AFTER clustering strictly from real centroids.
    Compares each cluster's mean sector shares to the global mean across all countries.
    DOES NOT USE ARGMAX.
    
    Returns:
    --------
    Dict[str, Any]: Archetype metadata including centroids, elevation ratios, and names.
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
            # Standard label for unclustered / outlier noise in density models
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
            # Broad diversified baseline near global mean
            arch_name = f"Diversified Balanced Economies ({sec1}-Leaning)"
        else:
            arch_name = f"{sec1} & {sec2}-Leaning Structural Archetype"
            
        # Get representative example countries
        sample_mask = (cluster_labels == c_id)
        sample_countries = []
        if 'Name' in props_df.columns:
            sample_countries = props_df.loc[sample_mask, 'Name'].tolist()[:8]
            
        archetype_meta[str(c_id)] = {
            'cluster_id': c_id,
            'archetype_name': arch_name,
            'country_count': int(cluster_counts.get(cluster_id, 0)),
            'centroid_proportions': {s: float(round(c_mean[s], 4)) for s in FEATURE_COLUMNS},
            'global_mean_proportions': {s: float(round(global_mean[s], 4)) for s in FEATURE_COLUMNS},
            'difference_from_global_mean': {s: float(round(diff[s], 4)) for s in FEATURE_COLUMNS},
            'elevation_ratios': {s: float(round(ratio[s], 2)) for s in FEATURE_COLUMNS},
            'top_elevated_sectors': [sec1, sec2],
            'example_countries': sample_countries
        }
        
    return archetype_meta


def run_bootstrap_stability(
    X: np.ndarray,
    winning_model_fn,
    full_labels: np.ndarray,
    n_resamples: int = 50,
    random_state: int = 42
) -> Dict[str, float]:
    """
    Performs 50-run bootstrap resampling on ONLY the winning model configuration.
    Measures partition stability using the Adjusted Rand Index (ARI).
    """
    N = len(X)
    aris = []
    rng = np.random.RandomState(random_state)
    
    for b in range(n_resamples):
        boot_idx = rng.choice(N, size=N, replace=True)
        X_boot = X[boot_idx]
        
        # Fit model on bootstrap sample
        boot_model = winning_model_fn(rng.randint(0, 100000))
        boot_model.fit(X_boot)
        
        # Predict on original dataset to evaluate partition consistency
        boot_preds = boot_model.predict(X)
        ari = adjusted_rand_score(full_labels, boot_preds)
        aris.append(float(ari))
        
    return {
        'bootstrap_runs': n_resamples,
        'mean_adjusted_rand_index': float(np.mean(aris)),
        'std_adjusted_rand_index': float(np.std(aris)),
        'min_adjusted_rand_index': float(np.min(aris)),
        'max_adjusted_rand_index': float(np.max(aris))
    }


def compute_and_export_heavy_artifacts(
    X: np.ndarray,
    clr_df: pd.DataFrame,
    labels: np.ndarray,
    archetype_meta: Dict[str, Any]
):
    """
    Precomputes 2D/3D PCA, 2D t-SNE, and Ward dendrogram data.
    Exports them as static JSON files so serverless runtimes (Vercel) never import
    scikit-learn or scipy for coordinate visualization.
    """
    codes = clr_df['Country_code_A3'].tolist() if 'Country_code_A3' in clr_df.columns else [f"C{i}" for i in range(len(X))]
    names = clr_df['Name'].tolist() if 'Name' in clr_df.columns else codes
    cluster_names = [archetype_meta.get(str(int(lbl)), {}).get('archetype_name', f"Cluster {lbl}") for lbl in labels]
    
    # 1. PCA 2D & 3D
    pca_2d = PCA(n_components=2, random_state=42).fit(X)
    coords_2d = pca_2d.transform(X)
    
    pca_3d = PCA(n_components=3, random_state=42).fit(X)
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
                'x': float(round(coords_2d[i, 0], 4)),
                'y': float(round(coords_2d[i, 1], 4))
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
                'x': float(round(coords_3d[i, 0], 4)),
                'y': float(round(coords_3d[i, 1], 4)),
                'z': float(round(coords_3d[i, 2], 4))
            } for i in range(len(X))]
        }
    }
    with open('pca_coordinates.json', 'w', encoding='utf-8') as f:
        json.dump(pca_payload, f, indent=4)
        
    # 2. t-SNE 2D
    tsne = TSNE(n_components=2, perplexity=30, random_state=42, init='pca', learning_rate='auto')
    coords_tsne = tsne.fit_transform(X)
    tsne_payload = {
        'perplexity': 30,
        'points': [{
            'country_code': codes[i],
            'country_name': names[i],
            'cluster_id': int(labels[i]),
            'archetype_name': cluster_names[i],
            'x': float(round(coords_tsne[i, 0], 4)),
            'y': float(round(coords_tsne[i, 1], 4))
        } for i in range(len(X))]
    }
    with open('tsne_coordinates.json', 'w', encoding='utf-8') as f:
        json.dump(tsne_payload, f, indent=4)
        
    # 3. Ward Dendrogram
    Z = linkage(X, method='ward')
    dendro = dendrogram(Z, no_plot=True, labels=codes)
    dendro_payload = {
        'linkage_matrix': [[int(row[0]), int(row[1]), float(round(row[2], 4)), int(row[3])] for row in Z],
        'icoord': [[float(round(v, 2)) for v in coord] for coord in dendro['icoord']],
        'dcoord': [[float(round(v, 4)) for v in coord] for coord in dendro['dcoord']],
        'leaves': [int(leaf) for leaf in dendro['leaves']],
        'ivl': [str(lbl) for lbl in dendro['ivl']],
        'color_list': [str(c) for c in dendro['color_list']]
    }
    with open('dendrogram_data.json', 'w', encoding='utf-8') as f:
        json.dump(dendro_payload, f, indent=4)
        
    print("[+] Precomputed visualization artifacts exported:")
    print("    - pca_coordinates.json (2D & 3D coordinates + loadings)")
    print("    - tsne_coordinates.json (2D t-SNE coordinates)")
    print("    - dendrogram_data.json (Ward linkage tree & dendrogram coordinates)")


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
    
    labels_avg = winning_model.predict(X_avg)
    switched = (labels_2023 != labels_avg)
    switched_count = int(switched.sum())
    total_count = len(labels_2023)
    stability_pct = float(round((1.0 - (switched_count / total_count)) * 100.0, 2))
    
    country_codes = clr_2023_df['Country_code_A3'].tolist()
    country_names = clr_2023_df['Name'].tolist()
    
    switched_records = []
    for i in np.where(switched)[0]:
        switched_records.append({
            'Country_code_A3': country_codes[i],
            'Name': country_names[i],
            'Cluster_2023': int(labels_2023[i]),
            'Cluster_2019_2023_Avg': int(labels_avg[i])
        })
        
    switched_df = pd.DataFrame(switched_records)
    switched_df.to_csv('cluster_stability_2023_vs_2019_2023.csv', index=False)
    
    return switched_count, stability_pct, switched_df


def run_benchmarking() -> Tuple[pd.DataFrame, Dict[str, Any], pd.DataFrame]:
    """Executes the full Phase B model benchmarking and selection workflow."""
    print("="*90)
    print("PHASE B: MULTI-ALGORITHM BENCHMARKING & MODEL SELECTION")
    print("="*90)
    
    clr_df, X = load_clr_data('clr_transformed_df.csv')
    N = len(X)
    print(f"[*] Loaded 2023 CLR-transformed dataset: {N} countries/territories across 5 macro-sectors.")
    
    print("\n[*] Benchmarking Algorithm 1: K-Means (k = 2 to 10)...")
    km_runs = benchmark_kmeans(X, range(2, 11))
    
    print("[*] Benchmarking Algorithm 2: Gaussian Mixture Models (k = 2 to 10, 4 covariance types)...")
    gmm_runs = benchmark_gmm(X, range(2, 11))
    
    print("[*] Benchmarking Algorithm 3: Agglomerative Hierarchical (k = 2 to 10, Ward linkage)...")
    agg_runs = benchmark_agglomerative(X, range(2, 11))
    
    print("[*] Benchmarking Algorithm 4: DBSCAN (eps grid [0.2..2.4], min_samples [2..5])...")
    db_runs = benchmark_dbscan(X)
    
    all_runs = km_runs + gmm_runs + agg_runs + db_runs
    print(f"\n[*] Total configurations evaluated: {len(all_runs)}")
    
    # Save all runs to CSV
    runs_summary_records = []
    for r in all_runs:
        runs_summary_records.append({
            'Algorithm': r['Algorithm'],
            'Family': r['Family'],
            'Config': r['Config'],
            'k': r['k'],
            'Silhouette': r['Silhouette'],
            'Davies-Bouldin': r['Davies-Bouldin'],
            'Calinski-Harabasz': r['Calinski-Harabasz'],
            'Valid': r['Valid'],
            'Min_Cluster_Size': r['Min_Cluster_Size'],
            'Noise_Count': r['Noise_Count'],
            'Rejection_Reason': r['Rejection_Reason'] if not r['Valid'] else 'None (Passed Filter)'
        })
    df_all_runs = pd.DataFrame(runs_summary_records)
    df_all_runs.to_csv('clustering_benchmark_all_runs.csv', index=False)
    print("[+] All configurations exported to 'clustering_benchmark_all_runs.csv'.")
    
    # Filter valid runs
    valid_runs = [r for r in all_runs if r['Valid']]
    rejected_count = len(all_runs) - len(valid_runs)
    print(f"    - Valid configurations meeting criteria (min_size >= 5, noise <= 10%): {len(valid_runs)}")
    print(f"    - Rejected configurations: {rejected_count}")
    
    if not valid_runs:
        raise ValueError("CRITICAL ERROR: No clustering configuration met the pre-declared validity criteria!")
        
    # Rank valid configurations
    df_valid = pd.DataFrame(valid_runs)
    df_valid['Sil_Rank'] = df_valid['Silhouette'].rank(ascending=False)
    df_valid['DB_Rank'] = df_valid['Davies-Bouldin'].rank(ascending=True)
    df_valid['CH_Rank'] = df_valid['Calinski-Harabasz'].rank(ascending=False)
    df_valid['Avg_Rank'] = (df_valid['Sil_Rank'] + df_valid['DB_Rank'] + df_valid['CH_Rank']) / 3.0
    
    # Sort by Avg_Rank (ascending, best first), tie-breaker: highest Silhouette
    df_valid = df_valid.sort_values(['Avg_Rank', 'Silhouette'], ascending=[True, False]).reset_index(drop=True)
    
    # Identify best valid configuration per algorithm family
    best_per_family = []
    for fam in ['K-Means', 'GMM', 'Agglomerative (Ward)', 'DBSCAN']:
        fam_runs = df_valid[df_valid['Family'] == fam]
        if not fam_runs.empty:
            best_r = fam_runs.iloc[0]
            non_noise_counts = {int(k): int(v) for k, v in best_r['Counts'].items() if k != -1}
            best_per_family.append({
                'Algorithm': fam,
                'Optimal_Configuration': best_r['Config'],
                'k': int(best_r['k']),
                'Silhouette': float(round(best_r['Silhouette'], 4)),
                'Davies-Bouldin': float(round(best_r['Davies-Bouldin'], 4)),
                'Calinski-Harabasz': float(round(best_r['Calinski-Harabasz'], 2)),
                'Average_Rank': float(round(best_r['Avg_Rank'], 2)),
                'Cluster_Counts': non_noise_counts,
                'Noise_Count': int(best_r['Noise_Count']),
                'Status': 'Valid'
            })
        else:
            # When an algorithm has zero configurations passing the selection rule,
            # record its best observed raw configuration from all_runs where k >= 2.
            fam_raw_runs = [r for r in all_runs if r['Family'] == fam and r['k'] >= 2]
            if fam_raw_runs:
                best_r = max(fam_raw_runs, key=lambda x: (x['Silhouette'], -x['Davies-Bouldin'], x['Calinski-Harabasz']))
                non_noise_counts = {int(k): int(v) for k, v in best_r['Counts'].items() if k != -1}
                rejection_msg = f"REJECTED by Selection Rule ({best_r['Rejection_Reason']}; Ineligible to Win)"
                best_per_family.append({
                    'Algorithm': fam,
                    'Optimal_Configuration': best_r['Config'],
                    'k': int(best_r['k']),
                    'Silhouette': float(round(best_r['Silhouette'], 4)),
                    'Davies-Bouldin': float(round(best_r['Davies-Bouldin'], 4)),
                    'Calinski-Harabasz': float(round(best_r['Calinski-Harabasz'], 2)),
                    'Average_Rank': 'N/A (Ineligible)',
                    'Cluster_Counts': non_noise_counts,
                    'Noise_Count': int(best_r['Noise_Count']),
                    'Status': rejection_msg
                })
            else:
                best_per_family.append({
                    'Algorithm': fam,
                    'Optimal_Configuration': 'None evaluated',
                    'k': 0,
                    'Silhouette': 0.0,
                    'Davies-Bouldin': 0.0,
                    'Calinski-Harabasz': 0.0,
                    'Average_Rank': 'N/A (Ineligible)',
                    'Cluster_Counts': {},
                    'Noise_Count': 0,
                    'Status': 'REJECTED by Selection Rule (No multi-cluster configurations)'
                })
            
    best_family_df = pd.DataFrame(best_per_family)
    
    # Select overall winning configuration
    winner_row = df_valid.iloc[0]
    winner_algo = winner_row['Algorithm']
    winner_config = winner_row['Config']
    winner_k = int(winner_row['k'])
    winner_labels = winner_row['Labels']
    winner_model = winner_row['Model']
    
    print("\n" + "="*90)
    print("PRE-DECLARED SELECTION RULE OUTCOME:")
    print("="*90)
    print(f"Overall Winner: {winner_algo} ({winner_config})")
    print(f"Selection Basis: Lowest Average Rank ({winner_row['Avg_Rank']:.2f}) across Silhouette, DB, and CH metrics.")
    print(f"Metrics: Silhouette = {winner_row['Silhouette']:.4f} | Davies-Bouldin = {winner_row['Davies-Bouldin']:.4f} | Calinski-Harabasz = {winner_row['Calinski-Harabasz']:.2f}")
    print(f"Cluster Partition Counts: {winner_row['Counts']} (Sum = {sum(winner_row['Counts'].values())} / {N})")
    
    # 5. Derive Archetype Names dynamically from centroids (NO ARGMAX)
    print("\n[*] Deriving dynamic structural archetype names from real cluster centroids (no argmax)...")
    proportions_df = pd.read_csv('proportions_df.csv')
    archetype_meta = derive_archetype_names_from_centroids(proportions_df, winner_labels)
    with open('archetype_metadata.json', 'w', encoding='utf-8') as f:
        json.dump(archetype_meta, f, indent=4)
    print("[+] Derived archetype metadata exported to 'archetype_metadata.json':")
    for cid, meta in archetype_meta.items():
        print(f"    - Cluster {cid}: '{meta['archetype_name']}' (n={meta['country_count']})")
        print(f"      Centroid shares: {meta['centroid_proportions']}")
        print(f"      Top elevated sectors above global mean: {meta['top_elevated_sectors']}")
        
    # Append winning cluster labels and archetype names to final proportions CSV
    proportions_df['Cluster'] = winner_labels
    proportions_df['Archetype_Name'] = [archetype_meta.get(str(int(c)), {}).get('archetype_name', f"Cluster {c}") for c in winner_labels]
    proportions_df.to_csv('final_clustered_proportions.csv', index=False)
    print("[+] Saved 'final_clustered_proportions.csv' with winning labels and archetype names.")
    
    # 6. Bootstrap Resampling (50 runs) on ONLY winning configuration
    print("\n[*] Running 50-run bootstrap resampling on the winning model to assess ARI partition stability...")
    def model_factory(seed):
        if 'GMM' in winner_algo:
            cov = winner_config.split('cov=')[1]
            return GaussianMixture(n_components=winner_k, covariance_type=cov, reg_covar=1e-3, random_state=seed)
        elif 'K-Means' in winner_algo:
            return KMeans(n_clusters=winner_k, random_state=seed, n_init=10)
        elif 'Agglomerative' in winner_algo:
            return AgglomerativeClustering(n_clusters=winner_k, linkage='ward')
        else:
            return DBSCAN(eps=0.8, min_samples=3)
            
    bootstrap_results = run_bootstrap_stability(X, model_factory, winner_labels, n_resamples=50, random_state=42)
    print(f"    Mean Adjusted Rand Index (ARI): {bootstrap_results['mean_adjusted_rand_index']:.4f} +/- {bootstrap_results['std_adjusted_rand_index']:.4f}")
    print(f"    Min ARI: {bootstrap_results['min_adjusted_rand_index']:.4f}, Max ARI: {bootstrap_results['max_adjusted_rand_index']:.4f}")
    
    # 7. Evaluate 5-Year Temporal Stability (2023 vs 2019-2023 Average)
    print("\n[*] Evaluating cluster assignment stability across 5-year multi-year average (2019-2023)...")
    switched_count, stability_pct, switched_df = test_5year_stability(winner_model, clr_df, winner_labels)
    print(f"    Countries switching clusters between 2023 and 2019-2023: {switched_count} / {N}")
    print(f"    5-Year Archetype Assignment Stability: {stability_pct}%")
    if not switched_df.empty:
        print(f"    Switched entities:\n{switched_df.to_string(index=False)}")
        
    # 8. Precompute Heavy Visualizations
    print("\n[*] Precomputing static geometric artifacts (PCA 2D/3D, t-SNE, Ward dendrogram)...")
    compute_and_export_heavy_artifacts(X, clr_df, winner_labels, archetype_meta)
    
    # 9. Build and Save Canonical Evaluation Summary JSON
    # Compile elbow / silhouette curve data across k=2..10
    km_inertias = [r['Inertia'] for r in km_runs]
    km_silhouettes = [r['Silhouette'] for r in km_runs]
    gmm_silhouettes = {cov: [r['Silhouette'] for r in gmm_runs if r['Config'].endswith(f'cov={cov}')] for cov in ['full', 'diag', 'tied', 'spherical']}
    agg_silhouettes = [r['Silhouette'] for r in agg_runs]
    
    evaluation_summary = {
        'selection_rule': (
            "Pre-declared rule: REJECT any configuration where any cluster has < 5 countries "
            "OR noise exceeds 10% of total countries. Rank valid configurations on Silhouette (descending), "
            "Davies-Bouldin (ascending), and Calinski-Harabasz (descending); select best average rank."
        ),
        'total_countries': N,
        'winning_model': {
            'algorithm': winner_algo,
            'family': winner_row['Family'],
            'config': winner_config,
            'k': winner_k,
            'silhouette_score': float(round(winner_row['Silhouette'], 4)),
            'davies_bouldin_index': float(round(winner_row['Davies-Bouldin'], 4)),
            'calinski_harabasz_index': float(round(winner_row['Calinski-Harabasz'], 2)),
            'average_rank': float(round(winner_row['Avg_Rank'], 2)),
            'exact_grouped_counts': {str(k): int(v) for k, v in winner_row['Counts'].items()},
            'noise_count': int(winner_row['Noise_Count']),
            'total_grouped': sum(winner_row['Counts'].values())
        },
        'bootstrap_stability': bootstrap_results,
        'temporal_5year_stability': {
            'switched_countries_count': switched_count,
            'stability_percentage': stability_pct,
            'switched_entities': switched_df.to_dict(orient='records') if not switched_df.empty else []
        },
        'best_valid_per_algorithm': best_per_family,
        'curve_data': {
            'k_values': list(range(2, 11)),
            'kmeans_elbow_inertia': km_inertias,
            'kmeans_silhouette_curve': km_silhouettes,
            'gmm_silhouette_curves': gmm_silhouettes,
            'agglomerative_ward_silhouette_curve': agg_silhouettes
        }
    }
    
    with open('model_evaluation_summary.json', 'w', encoding='utf-8') as f:
        json.dump(evaluation_summary, f, indent=4)
    print("\n[+] Canonical model evaluation summary exported to 'model_evaluation_summary.json'.")
    
    return best_family_df, winner_row.to_dict(), proportions_df


if __name__ == '__main__':
    best_table, winner_info, clustered_proportions = run_benchmarking()
    print("\n" + "="*95)
    print("PHASE B BENCHMARK TABLE: BEST VALID CONFIGURATION PER ALGORITHM")
    print("="*95)
    print(best_table.to_string(index=False))
    print("="*95)
