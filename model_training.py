# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Multi-Algorithm Benchmarking, Model Selection & Validation
Module: model_training.py

Implements Steps 2, 3, 4 & 7 of the Frozen Protocol (protocol.json):
1. Evaluates K-Means, GMM (full, diag, tied, spherical, reg_covar=1e-6),
   Agglomerative (ward, average, complete), and DBSCAN across k = 2..10 on clean sub-sector CLR data.
2. Enforces pre-declared validity constraints first:
   min_cluster_size >= 3, largest_cluster_share <= 70%, noise <= 10%, n_clusters >= 2.
3. On all VALID configs (plus best raw DBSCAN config for transparent failure logging), computes:
   - Silhouette Score, Davies-Bouldin Index, Calinski-Harabasz Index
   - Gap Statistic (uniform bounding-box Monte Carlo reference)
   - GMM BIC (GMM only)
   - 100-resample Bootstrap ARI (mean, std, 5th percentile) + Hungarian per-country alignment.
4. Ranks every VALID config globally (Global_Rank = average rank across Silhouette, DB, CH, Gap, Bootstrap_ARI_mean).
   Selects lowest average Global_Rank (with stability tie-break).
5. Evaluates Hierarchical Reporting Rule: if winning Bootstrap ARI mean < 0.70, reports
   most stable coarse macro-family solution and finer nested Ward linkage cut.
6. Derives centroid-based archetype names (never using 'Dominant' unless truly the largest
   absolute share; flagging clusters with < 10 countries as 'Specialised outlier type').
7. Exports per-country stability, top-3 CLR neighbors, top-3 GMM soft probabilities,
   pure-NumPy model_inference_params.json, validation_report.json (with Step 7 5-sector
   biggest-sector rule-based baseline), and precomputed PCA/t-SNE/Dendrogram/Curve artifacts.
8. Seals model_evaluation_summary.json with the SHA-256 hash of protocol.json.
"""

import os
import json
import time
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
from scipy.cluster.hierarchy import linkage, dendrogram, fcluster
from scipy.optimize import linear_sum_assignment

from config import (
    RANDOM_SEED,
    FLOAT_PRECISION,
    DEFAULT_ZERO_EPSILON,
    SENSITIVITY_EPSILONS,
    MIN_CLUSTER_SIZE,
    MAX_LARGEST_CLUSTER_SHARE,
    MAX_NOISE_SHARE,
    MIN_CLUSTERS,
    K_RANGE,
    KMEANS_N_INIT,
    GMM_COVARIANCE_TYPES,
    GMM_REG_COVAR,
    AGGLOMERATIVE_LINKAGES,
    DBSCAN_EPS_GRID,
    DBSCAN_MIN_SAMPLES_GRID,
    BOOTSTRAP_RESAMPLES,
    GAP_REFERENCE_DRAWS,
    STABILITY_TIE_BREAK_MIN_ARI,
    STABLE_LABEL_THRESHOLD,
    HIERARCHICAL_TRIGGER_ARI,
    LEGACY_MACRO_SECTORS,
    get_protocol_sha256,
    save_json_deterministic,
    save_csv_deterministic
)
from data_pipeline import (
    multiplicative_zero_replacement,
    compute_clr_and_ilr
)


def compute_within_cluster_dispersion(X: np.ndarray, labels: np.ndarray) -> float:
    """Computes total within-cluster sum of squared Euclidean distances W_k on non-noise clusters."""
    wk = 0.0
    for lbl in np.unique(labels):
        if lbl == -1:
            continue
        pts = X[labels == lbl]
        if len(pts) > 0:
            centroid = pts.mean(axis=0)
            wk += float(np.sum((pts - centroid) ** 2))
    return max(wk, 1e-12)


def compute_gap_statistic(
    X: np.ndarray,
    labels: np.ndarray,
    fit_predict_fn,
    n_refs: int = GAP_REFERENCE_DRAWS,
    seed: int = RANDOM_SEED
) -> float:
    """
    Computes Tibshirani et al. (2001) Gap Statistic:
        Gap(k) = (1/B) * sum_b log(W_{k,b}^*) - log(W_k)
    using uniform bounding-box Monte Carlo draws over [min(X), max(X)].
    """
    log_wk = np.log(compute_within_cluster_dispersion(X, labels))
    mins = X.min(axis=0)
    maxs = X.max(axis=0)
    rng = np.random.RandomState(seed)

    ref_log_wks = []
    for b in range(n_refs):
        X_ref = rng.uniform(low=mins, high=maxs, size=X.shape)
        ref_labels = fit_predict_fn(X_ref, seed + b + 1)
        ref_log_wks.append(np.log(compute_within_cluster_dispersion(X_ref, ref_labels)))

    return float(np.mean(ref_log_wks) - log_wk)


def predict_from_fitted_or_centroids(model, X_train: np.ndarray, train_labels: np.ndarray, X_target: np.ndarray) -> np.ndarray:
    """
    Predicts cluster labels on X_target. Uses native .predict() for K-Means/GMM,
    or nearest-centroid assignment in Euclidean CLR space for Agglomerative/DBSCAN.
    """
    if hasattr(model, 'predict'):
        return model.predict(X_target)
    unique_lbls = [l for l in np.unique(train_labels) if l != -1]
    if not unique_lbls:
        return np.zeros(len(X_target), dtype=int)
    centroids = np.array([X_train[train_labels == l].mean(axis=0) for l in unique_lbls])
    dists = np.linalg.norm(X_target[:, None, :] - centroids[None, :, :], axis=2)
    nearest_idx = np.argmin(dists, axis=1)
    return np.array([unique_lbls[idx] for idx in nearest_idx])


def align_labels_hungarian(ref_labels: np.ndarray, pred_labels: np.ndarray) -> np.ndarray:
    """
    Aligns pred_labels cluster IDs to ref_labels cluster IDs using optimal linear sum assignment
    on the contingency/confusion matrix so label permutations do not corrupt stability counts.
    """
    ref_unique = sorted(np.unique(ref_labels))
    pred_unique = sorted(np.unique(pred_labels))
    cm = np.zeros((len(ref_unique), len(pred_unique)), dtype=int)
    ref_idx_map = {v: i for i, v in enumerate(ref_unique)}
    pred_idx_map = {v: j for j, v in enumerate(pred_unique)}

    for r_val, p_val in zip(ref_labels, pred_labels):
        cm[ref_idx_map[r_val], pred_idx_map[p_val]] += 1

    row_ind, col_ind = linear_sum_assignment(-cm)
    mapping = {pred_unique[c]: ref_unique[r] for r, c in zip(row_ind, col_ind)}
    return np.array([mapping.get(p, -1) for p in pred_labels])


def evaluate_bootstrap_stability(
    X: np.ndarray,
    ref_labels: np.ndarray,
    fit_fn,
    n_resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Runs 100 deterministic bootstrap resamples: fits model on bootstrap sample,
    predicts labels for ALL N countries, computes ARI vs reference labels,
    and computes Hungarian-aligned per-country stability scores.
    """
    N = len(X)
    rng = np.random.RandomState(seed)
    aris = []
    aligned_matches = []

    for b in range(n_resamples):
        b_seed = int(rng.randint(0, 1000000))
        boot_idx = rng.choice(N, size=N, replace=True)
        X_boot = X[boot_idx]

        model_b, boot_labels = fit_fn(X_boot, b_seed)
        pred_all = predict_from_fitted_or_centroids(model_b, X_boot, boot_labels, X)

        aris.append(float(adjusted_rand_score(ref_labels, pred_all)))
        aligned = align_labels_hungarian(ref_labels, pred_all)
        aligned_matches.append(aligned == ref_labels)

    aligned_mat = np.array(aligned_matches)  # (B, N)
    per_country_stability = aligned_mat.mean(axis=0)

    return {
        'aris': aris,
        'mean': float(np.mean(aris)),
        'std': float(np.std(aris)),
        'p5': float(np.percentile(aris, 5)),
        'per_country_stability': per_country_stability
    }


def check_validity(labels: np.ndarray, N: int) -> Tuple[bool, Optional[str], Dict[int, int], int, float, int]:
    """Evaluates pre-declared protocol validity constraints."""
    counts = {int(c): int(cnt) for c, cnt in pd.Series(labels).value_counts().items()}
    non_noise = {k: v for k, v in counts.items() if k != -1}
    noise_count = int(counts.get(-1, 0))
    n_clusters = len(non_noise)
    min_size = min(non_noise.values()) if n_clusters > 0 else 0
    max_size = max(non_noise.values()) if n_clusters > 0 else 0
    largest_share = float(max_size / N) if N > 0 else 1.0

    reasons = []
    if n_clusters < MIN_CLUSTERS:
        reasons.append(f"Clusters < {MIN_CLUSTERS} ({n_clusters})")
    if min_size < MIN_CLUSTER_SIZE:
        reasons.append(f"Min cluster size {min_size} < {MIN_CLUSTER_SIZE}")
    if largest_share > MAX_LARGEST_CLUSTER_SHARE:
        reasons.append(f"Largest cluster share {largest_share*100:.1f}% > {MAX_LARGEST_CLUSTER_SHARE*100:.0f}%")
    if noise_count > MAX_NOISE_SHARE * N:
        reasons.append(f"Noise {noise_count}/{N} ({noise_count/N*100:.1f}%) > {MAX_NOISE_SHARE*100:.0f}%")

    valid = len(reasons) == 0
    return valid, ("; ".join(reasons) if reasons else None), counts, min_size, largest_share, noise_count


MACRO_DOMAIN_SHORT_LABELS = {
    'Power & Energy': 'Power',
    'Industry': 'Industry',
    'Transport': 'Transport',
    'Agriculture': 'Agriculture',
    'Buildings & Waste': 'Buildings/Waste',
}

MACRO_DOMAIN_SUBSECTORS = {
    'Power & Energy': ['Power & heat', 'Other energy industries', 'Coal mining', 'Oil & gas fugitive'],
    'Industry': ['Industry fuel use', 'Minerals', 'Chemicals', 'Other industrial processes/products', 'Other'],
    'Transport': ['Road transport', 'Aviation (domestic)', 'Other transport'],
    'Agriculture': ['Livestock', 'Rice', 'Soils', 'Other agriculture'],
    'Buildings & Waste': ['Buildings & other', 'Waste'],
}


def derive_archetype_names(
    props_df: pd.DataFrame,
    labels: np.ndarray,
    feature_cols: List[str]
) -> Dict[str, Any]:
    """
    Derives human-readable structural archetype names strictly from real cluster centroids.
    When operating on the 18 EDGAR sub-sectors, rolls sub-sectors into the 5 macro-domains
    (Power & Energy, Industry, Transport, Agriculture, Buildings & Waste) and ranks eligible
    domains (cluster_macro_share >= 0.15) by elevation ratio >= 1.05 (with absolute-share fallback).
    Preserves granular 18-subsector ratios under 'distinguishing_subsectors' for UI subtitles.
    """
    df_tmp = props_df[feature_cols].copy()
    df_tmp['Cluster'] = labels
    overall_mean = df_tmp[feature_cols].mean()
    grouped = df_tmp.groupby('Cluster')[feature_cols].mean()
    counts = df_tmp['Cluster'].value_counts().to_dict()

    use_macro_domains = all(
        sub in feature_cols
        for subs in MACRO_DOMAIN_SUBSECTORS.values()
        for sub in subs
    )

    global_macro_shares = {}
    if use_macro_domains:
        for dom, subs in MACRO_DOMAIN_SUBSECTORS.items():
            global_macro_shares[dom] = float(sum(float(overall_mean[s]) for s in subs))

    archetype_meta = {}
    for cid in sorted(grouped.index):
        c_int = int(cid)
        c_mean = grouped.loc[cid]
        c_count = int(counts[cid])

        # Compute granular sub-sector elevation ratios cleanly
        ratios = {}
        for col in feature_cols:
            om = float(overall_mean[col])
            ratios[col] = float(c_mean[col] / om) if om > 1e-12 else 1.0

        meaningful_cols = [col for col in feature_cols if float(c_mean[col]) >= 0.01]
        if not meaningful_cols:
            meaningful_cols = list(feature_cols)

        sorted_elevated = sorted(meaningful_cols, key=lambda col: ratios[col], reverse=True)
        top_1_2 = sorted_elevated[:2]

        largest_abs_sector = str(c_mean.idxmax())
        largest_abs_share = float(c_mean[largest_abs_sector])

        macro_shares = {}
        macro_ratios = {}
        selected_domains = []

        if use_macro_domains:
            for dom, subs in MACRO_DOMAIN_SUBSECTORS.items():
                c_dom_share = float(sum(float(c_mean[s]) for s in subs))
                g_dom_share = global_macro_shares[dom]
                macro_shares[dom] = c_dom_share
                macro_ratios[dom] = float(c_dom_share / g_dom_share) if g_dom_share > 1e-12 else 1.0

            eligible_domains = [dom for dom, sh in macro_shares.items() if sh >= 0.15]
            if not eligible_domains:
                eligible_domains = list(MACRO_DOMAIN_SUBSECTORS.keys())

            elevated_eligible = sorted(
                [dom for dom in eligible_domains if macro_ratios[dom] >= 1.20],
                key=lambda dom: macro_ratios[dom],
                reverse=True
            )
            if elevated_eligible:
                selected_domains = sorted(
                    elevated_eligible[:2],
                    key=lambda dom: macro_shares[dom],
                    reverse=True
                )
            else:
                selected_domains = sorted(
                    eligible_domains,
                    key=lambda dom: macro_shares[dom],
                    reverse=True
                )[:2]

            largest_macro_dom = max(macro_shares, key=macro_shares.get)
            if len(selected_domains) == 1:
                dom1 = selected_domains[0]
                lbl1 = MACRO_DOMAIN_SHORT_LABELS.get(dom1, dom1)
                if dom1 == largest_macro_dom and macro_shares[dom1] >= 0.40:
                    arch_name = f"{lbl1}-Dominant Economies"
                else:
                    arch_name = f"{lbl1}-Led Economies"
            else:
                lbl1 = MACRO_DOMAIN_SHORT_LABELS.get(selected_domains[0], selected_domains[0])
                lbl2 = MACRO_DOMAIN_SHORT_LABELS.get(selected_domains[1], selected_domains[1])
                arch_name = f"{lbl1} & {lbl2}-Oriented Economies"
        else:
            sec1 = top_1_2[0]
            sec2 = top_1_2[1] if len(top_1_2) > 1 else sec1
            if sec1 == largest_abs_sector and largest_abs_share >= 0.25:
                arch_name = f"{sec1}-Dominant ({sec2}-Elevated)"
            elif sec1 != sec2:
                arch_name = f"{sec1} & {sec2}-Intensive"
            else:
                arch_name = f"{sec1}-Oriented Profile"

        is_outlier_type = bool(c_count < 10)
        outlier_flag = "Specialised outlier type" if is_outlier_type else "Standard archetype"
        if is_outlier_type:
            arch_name = f"{arch_name} [Specialised outlier type]"

        mask = (labels == c_int)
        example_names = []
        if 'Name' in props_df.columns:
            example_names = props_df.loc[mask, 'Name'].tolist()[:8]

        subsector_drivers_summary = ", ".join(
            f"{s} ({ratios[s]:.2f}x)" for s in top_1_2
        )

        entry = {
            'cluster_id': c_int,
            'name': arch_name,
            'archetype_name': arch_name,
            'country_count': c_count,
            'outlier_flag': outlier_flag,
            'is_specialised_outlier_type': is_outlier_type,
            'largest_absolute_share_sector': largest_abs_sector,
            'largest_absolute_share_value': largest_abs_share,
            'top_elevated_subsectors': top_1_2,
            'elevation_ratios': ratios,
            'centroid_proportions': {col: float(c_mean[col]) for col in feature_cols},
            'global_mean_proportions': {col: float(overall_mean[col]) for col in feature_cols},
            'example_countries': example_names,
            'distinguishing_subsectors': {
                'top_elevated_subsectors': top_1_2,
                'top_elevation_ratios': {s: ratios[s] for s in top_1_2},
                'elevation_ratios': ratios,
                'summary': subsector_drivers_summary
            }
        }
        if use_macro_domains:
            entry['macro_domain_shares'] = macro_shares
            entry['macro_elevation_ratios'] = macro_ratios
            entry['global_macro_domain_shares'] = global_macro_shares
            entry['selected_macro_domains'] = selected_domains

        archetype_meta[str(c_int)] = entry
    return archetype_meta


def run_zero_handling_sensitivity(
    raw_props_df: pd.DataFrame,
    all_candidates_emissions_df: pd.DataFrame,
    feature_cols: List[str],
    winner_family: str,
    winner_algo: str,
    winner_k: int,
    ref_labels: np.ndarray,
    seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Step 4 Zero-Handling Sensitivity:
    1. Varying eps in [1e-5, 1e-4, 1e-3] on the retained N=213 unimputed raw_proportions_df cohort vs default eps=1e-5.
    2. Entities included (all 223 candidates) vs excluded (213 retained), evaluating ARI on 213 common entities.
    """
    def fit_winner_model(X_in: np.ndarray):
        if winner_family == 'K-Means':
            m = KMeans(n_clusters=winner_k, random_state=seed, n_init=KMEANS_N_INIT).fit(X_in)
            return m.labels_
        elif winner_family == 'GMM':
            cov = winner_algo.split('(')[1].replace(')', '').strip()
            m = GaussianMixture(n_components=winner_k, covariance_type=cov, reg_covar=GMM_REG_COVAR, random_state=seed).fit(X_in)
            return m.predict(X_in)
        else:
            link = winner_algo.split('(')[1].replace(')', '').strip()
            m = AgglomerativeClustering(n_clusters=winner_k, linkage=link).fit(X_in)
            return m.labels_

    # 1. Varying epsilon on retained N=213 starting from unimputed raw_proportions_df
    eps_runs = {}
    for eps in SENSITIVITY_EPSILONS:
        rep_df, _ = multiplicative_zero_replacement(raw_props_df[feature_cols], eps=eps)
        clr_eps, _ = compute_clr_and_ilr(rep_df)
        lbls_eps = fit_winner_model(clr_eps.values)
        ari_vs_ref = float(adjusted_rand_score(ref_labels, lbls_eps))
        eps_runs[str(eps)] = {
            'epsilon': eps,
            'ari_vs_default_1e_5': ari_vs_ref,
            'cluster_counts': {int(k): int(v) for k, v in pd.Series(lbls_eps).value_counts().items()}
        }

    # 2. Including all 223 entities vs 213 retained (evaluated at default eps=1e-5)
    all_raw_props = all_candidates_emissions_df[feature_cols].div(all_candidates_emissions_df[feature_cols].sum(axis=1), axis=0)
    all_rep, _ = multiplicative_zero_replacement(all_raw_props, eps=DEFAULT_ZERO_EPSILON)
    all_clr, _ = compute_clr_and_ilr(all_rep)
    all_labels = fit_winner_model(all_clr.values)

    retained_codes = raw_props_df['Country_code_A3'].tolist()
    all_codes = all_candidates_emissions_df['Country_code_A3'].tolist()
    common_idx = [all_codes.index(c) for c in retained_codes]
    common_pred_from_all = all_labels[common_idx]
    ari_incl_vs_excl = float(adjusted_rand_score(ref_labels, common_pred_from_all))

    return {
        'cohort_epsilon_sensitivity': eps_runs,
        'entities_included_vs_excluded': {
            'retained_cohort_count': len(raw_props_df),
            'all_candidates_count': len(all_candidates_emissions_df),
            'excluded_micro_entities_count': len(all_candidates_emissions_df) - len(raw_props_df),
            'ari_on_common_countries': ari_incl_vs_excl
        }
    }


def compute_step7_rule_based_baseline(
    legacy_props_df: pd.DataFrame,
    X_subsector_clr: np.ndarray,
    feature_cols: List[str]
) -> Dict[str, Any]:
    """
    Step 7 Rule-Based Baseline:
    Evaluates the simple 5-sector 'biggest sector' (argmax) typology on Silhouette,
    Davies-Bouldin, and Calinski-Harabasz in CLR space.
    """
    shares_5 = legacy_props_df[LEGACY_MACRO_SECTORS].values
    biggest_idx = np.argmax(shares_5, axis=1)
    unique_groups = np.unique(biggest_idx)
    counts = {LEGACY_MACRO_SECTORS[int(i)]: int(np.sum(biggest_idx == i)) for i in unique_groups}

    # Evaluate on 18-subsector CLR manifold AND on 5-sector CLR manifold
    sil_18 = float(silhouette_score(X_subsector_clr, biggest_idx))
    db_18 = float(davies_bouldin_score(X_subsector_clr, biggest_idx))
    ch_18 = float(calinski_harabasz_score(X_subsector_clr, biggest_idx))

    rep_5, _ = multiplicative_zero_replacement(legacy_props_df[LEGACY_MACRO_SECTORS], eps=DEFAULT_ZERO_EPSILON)
    clr_5, _ = compute_clr_and_ilr(rep_5)
    sil_5 = float(silhouette_score(clr_5.values, biggest_idx))
    db_5 = float(davies_bouldin_score(clr_5.values, biggest_idx))
    ch_5 = float(calinski_harabasz_score(clr_5.values, biggest_idx))

    return {
        'baseline_name': 'Simple 5-Sector Biggest-Sector (Argmax) Typology',
        'cluster_counts': counts,
        'n_clusters': len(counts),
        'evaluated_on_18subsector_clr': {
            'silhouette_score': sil_18,
            'davies_bouldin_index': db_18,
            'calinski_harabasz_index': ch_18
        },
        'evaluated_on_legacy_5sector_clr': {
            'silhouette_score': sil_5,
            'davies_bouldin_index': db_5,
            'calinski_harabasz_index': ch_5
        }
    }


def build_hierarchical_nesting(
    X: np.ndarray,
    valid_runs: List[Dict[str, Any]],
    winner_run: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """
    Protocol Hierarchical Reporting Rule:
    If winning flat solution has mean bootstrap ARI < 0.70, ALSO report:
      1. Most stable coarse solution (macro-families, lowest k >= 2 with highest bootstrap ARI), and
      2. Finer solution nested via Ward linkage cut, validating each level separately.
    """
    if winner_run['Bootstrap_ARI_mean'] >= HIERARCHICAL_TRIGGER_ARI:
        return None

    # 1. Most stable coarse solution among valid k in [2, 3, 4]
    coarse_cands = [r for r in valid_runs if r['k'] in (2, 3)]
    if not coarse_cands:
        coarse_cands = valid_runs
    best_coarse = max(coarse_cands, key=lambda r: r['Bootstrap_ARI_mean'])

    # 2. Nested Ward cut: coarse k_macro and finer k_fine
    Z = linkage(X, method='ward')
    k_coarse = best_coarse['k']
    k_fine = winner_run['k'] if winner_run['k'] > k_coarse else max(k_coarse + 1, 5)

    ward_coarse_labels = fcluster(Z, t=k_coarse, criterion='maxclust') - 1
    ward_fine_labels = fcluster(Z, t=k_fine, criterion='maxclust') - 1

    # Validate each Ward nested level separately
    def validate_level(lbls, k_val):
        sil = float(silhouette_score(X, lbls))
        db = float(davies_bouldin_score(X, lbls))
        ch = float(calinski_harabasz_score(X, lbls))
        fit_w = lambda X_b, s: (None, AgglomerativeClustering(n_clusters=k_val, linkage='ward').fit_predict(X_b))
        gap = compute_gap_statistic(X, lbls, lambda Xr, s: fit_w(Xr, s)[1], n_refs=GAP_REFERENCE_DRAWS, seed=RANDOM_SEED)
        boot = evaluate_bootstrap_stability(X, lbls, fit_w, n_resamples=BOOTSTRAP_RESAMPLES, seed=RANDOM_SEED)
        return {
            'k': k_val,
            'cluster_counts': {int(c): int(cnt) for c, cnt in pd.Series(lbls).value_counts().items()},
            'silhouette_score': sil,
            'davies_bouldin_index': db,
            'calinski_harabasz_index': ch,
            'gap_statistic': gap,
            'bootstrap_ari_mean': boot['mean'],
            'bootstrap_ari_p5': boot['p5']
        }

    # Build nesting cross-tab: finer cluster -> parent coarse macro-family
    nesting_map = {}
    for fine_c in sorted(np.unique(ward_fine_labels)):
        parent_counts = pd.Series(ward_coarse_labels[ward_fine_labels == fine_c]).value_counts()
        nesting_map[str(int(fine_c))] = {
            'parent_coarse_cluster': int(parent_counts.index[0]),
            'nesting_purity': float(parent_counts.iloc[0] / parent_counts.sum()),
            'country_count': int(parent_counts.sum())
        }

    return {
        'triggered': True,
        'trigger_reason': f"Winning flat Bootstrap ARI mean ({winner_run['Bootstrap_ARI_mean']:.4f}) < {HIERARCHICAL_TRIGGER_ARI:.2f}",
        'most_stable_coarse_flat_solution': {
            'algorithm': best_coarse['Algorithm'],
            'config': best_coarse['Config'],
            'k': best_coarse['k'],
            'bootstrap_ari_mean': best_coarse['Bootstrap_ARI_mean'],
            'bootstrap_ari_p5': best_coarse['Bootstrap_ARI_p5'],
            'silhouette_score': best_coarse['Silhouette'],
            'cluster_counts': best_coarse['Counts']
        },
        'nested_ward_hierarchy': {
            'coarse_macro_family_level': validate_level(ward_coarse_labels, k_coarse),
            'finer_archetype_level': validate_level(ward_fine_labels, k_fine),
            'nesting_structure': nesting_map
        }
    }


def run_model_training() -> Dict[str, Any]:
    """Executes Steps 2, 3, 4 & 7 of the frozen protocol."""
    t_start = time.time()
    print("=" * 85)
    print("STEPS 2, 3, 4 & 7: FULL BENCHMARK, PROTOCOL SELECTION, ARCHETYPES & VALIDATION")
    print("=" * 85)

    # Verify protocol hash at start
    protocol_sha256 = get_protocol_sha256()
    print(f"[0/7] Frozen protocol SHA-256: {protocol_sha256}")

    with open('feature_selection_report.json', 'r', encoding='utf-8') as f:
        feat_report = json.load(f)
    feature_cols = feat_report['final_feature_columns']

    clr_df = pd.read_csv('clr_transformed_df.csv')
    props_df = pd.read_csv('proportions_df.csv')
    raw_props_df = pd.read_csv('raw_proportions_df.csv')
    ilr_df = pd.read_csv('ilr_transformed_df.csv')
    legacy_props_df = pd.read_csv('legacy_5sector_proportions.csv')
    all_candidates_df = pd.read_csv('subsector_emissions_all_candidates_df.csv')

    X = clr_df[feature_cols].values
    N, D = X.shape
    codes = clr_df['Country_code_A3'].tolist()
    names = clr_df['Name'].tolist()
    print(f"[1/7] Loaded N={N} clean sovereign nations across D={D} sub-sector CLR features.")

    # Define candidate configurations
    configs_to_eval = []

    # 1. K-Means
    for k in K_RANGE:
        def make_km(k_val):
            return lambda X_in, s: (lambda m: (m, m.labels_))(KMeans(n_clusters=k_val, random_state=s, n_init=KMEANS_N_INIT).fit(X_in))
        configs_to_eval.append(('K-Means', 'K-Means', f'k={k}', k, make_km(k), False))

    # 2. GMM (4 covariances, reg_covar=1e-6)
    for cov in GMM_COVARIANCE_TYPES:
        for k in K_RANGE:
            def make_gmm(k_val, cov_val):
                return lambda X_in, s: (lambda m: (m, m.predict(X_in)))(
                    GaussianMixture(n_components=k_val, covariance_type=cov_val, reg_covar=GMM_REG_COVAR, random_state=s).fit(X_in)
                )
            configs_to_eval.append((f'GMM ({cov})', 'GMM', f'k={k}, cov={cov}', k, make_gmm(k, cov), True))

    # 3. Agglomerative (ward, average, complete)
    for link in AGGLOMERATIVE_LINKAGES:
        for k in K_RANGE:
            def make_agg(k_val, link_val):
                return lambda X_in, s: (lambda m: (m, m.labels_))(AgglomerativeClustering(n_clusters=k_val, linkage=link_val).fit(X_in))
            configs_to_eval.append((f'Agglomerative ({link})', 'Agglomerative', f'k={k}, linkage={link}', k, make_agg(k, link), False))

    # 4. DBSCAN grid
    for eps in DBSCAN_EPS_GRID:
        for ms in DBSCAN_MIN_SAMPLES_GRID:
            def make_db(e_val, ms_val):
                return lambda X_in, s: (lambda m: (m, m.labels_))(DBSCAN(eps=e_val, min_samples=ms_val).fit(X_in))
            configs_to_eval.append(('DBSCAN', 'DBSCAN', f'eps={eps}, min_samples={ms}', -1, make_db(eps, ms), False))

    print(f"[2/7] Evaluating validity constraints across {len(configs_to_eval)} candidate configurations...")
    raw_runs = []
    for algo, fam, cfg_str, k_val, fit_fn, is_gmm in configs_to_eval:
        model, labels = fit_fn(X, RANDOM_SEED)
        valid, rej_reason, counts, min_sz, max_share, noise_cnt = check_validity(labels, N)
        actual_k = len([c for c in counts if c != -1])
        if actual_k >= 2:
            sil = float(silhouette_score(X, labels))
            db = float(davies_bouldin_score(X, labels))
            ch = float(calinski_harabasz_score(X, labels))
        else:
            sil, db, ch = -1.0, 999.0, 0.0
        bic = float(model.bic(X)) if is_gmm else None

        raw_runs.append({
            'Algorithm': algo,
            'Family': fam,
            'Config': cfg_str,
            'k': actual_k,
            'Silhouette': sil,
            'Davies-Bouldin': db,
            'Calinski-Harabasz': ch,
            'Gap': None,
            'BIC': bic,
            'Bootstrap_ARI_mean': None,
            'Bootstrap_ARI_p5': None,
            'Bootstrap_ARI_std': None,
            'Min_Cluster_Size': min_sz,
            'Largest_Cluster_Share': max_share,
            'Noise_Count': noise_cnt,
            'Valid': valid,
            'Rejection_Reason': rej_reason or 'None',
            'Counts': counts,
            'Model': model,
            'Labels': labels,
            'Fit_Fn': fit_fn,
            'Per_Country_Stability': None,
            'Inertia': float(model.inertia_) if fam == 'K-Means' else None
        })

    valid_runs = [r for r in raw_runs if r['Valid']]
    # Identify best raw DBSCAN run (lowest noise among >= 2 clusters, tie-break highest Silhouette)
    dbscan_multi = [r for r in raw_runs if r['Family'] == 'DBSCAN' and r['k'] >= 2]
    best_raw_dbscan = max(dbscan_multi, key=lambda r: (r['Silhouette'], -r['Noise_Count'])) if dbscan_multi else [r for r in raw_runs if r['Family'] == 'DBSCAN'][0]

    print(f"      Found {len(valid_runs)} VALID configurations. Computing Gap Statistic & {BOOTSTRAP_RESAMPLES}-resample Bootstrap ARI...")
    eval_targets = valid_runs + ([] if best_raw_dbscan['Valid'] else [best_raw_dbscan])

    for idx, r in enumerate(eval_targets):
        gap_val = compute_gap_statistic(X, r['Labels'], lambda Xr, s, fn=r['Fit_Fn']: fn(Xr, s)[1], n_refs=GAP_REFERENCE_DRAWS, seed=RANDOM_SEED)
        boot_res = evaluate_bootstrap_stability(X, r['Labels'], r['Fit_Fn'], n_resamples=BOOTSTRAP_RESAMPLES, seed=RANDOM_SEED)
        r['Gap'] = gap_val
        r['Bootstrap_ARI_mean'] = boot_res['mean']
        r['Bootstrap_ARI_p5'] = boot_res['p5']
        r['Bootstrap_ARI_std'] = boot_res['std']
        r['Per_Country_Stability'] = boot_res['per_country_stability']
        if (idx + 1) % 15 == 0 or (idx + 1) == len(eval_targets):
            print(f"      Completed Gap + 100-Bootstrap on {idx + 1}/{len(eval_targets)} target configurations...")

    # Global Ranking over ALL valid configurations together
    df_valid = pd.DataFrame(valid_runs)
    df_valid['R_Sil'] = df_valid['Silhouette'].rank(ascending=False)
    df_valid['R_DB'] = df_valid['Davies-Bouldin'].rank(ascending=True)
    df_valid['R_CH'] = df_valid['Calinski-Harabasz'].rank(ascending=False)
    df_valid['R_Gap'] = df_valid['Gap'].rank(ascending=False)
    df_valid['R_ARI'] = df_valid['Bootstrap_ARI_mean'].rank(ascending=False)
    df_valid['Avg_Global_Rank'] = (df_valid['R_Sil'] + df_valid['R_DB'] + df_valid['R_CH'] + df_valid['R_Gap'] + df_valid['R_ARI']) / 5.0

    for i, idx_orig in enumerate(df_valid.index):
        valid_runs[i]['Global_Rank_Score'] = float(df_valid.loc[idx_orig, 'Avg_Global_Rank'])

    # Sort globally by lowest average Global_Rank, tie-break by Bootstrap ARI mean descending
    valid_sorted = sorted(valid_runs, key=lambda r: (r['Global_Rank_Score'], -r['Bootstrap_ARI_mean']))
    for g_rank, r in enumerate(valid_sorted, start=1):
        r['Global_Rank'] = g_rank

    # Compute Family_Rank within each family
    for fam in ['K-Means', 'GMM', 'Agglomerative', 'DBSCAN']:
        fam_valid = [r for r in valid_sorted if r['Family'] == fam]
        for f_rank, r in enumerate(fam_valid, start=1):
            r['Family_Rank'] = f_rank

    winner = valid_sorted[0]
    winner_stable_label = "stable" if winner['Bootstrap_ARI_mean'] >= STABLE_LABEL_THRESHOLD else "moderately stable"

    print("\n" + "=" * 85)
    print(f"GLOBAL PROTOCOL WINNER: {winner['Algorithm']} ({winner['Config']})")
    print("=" * 85)
    print(f"Global_Rank: {winner['Global_Rank']} (Avg Score: {winner['Global_Rank_Score']:.2f})")
    print(f"Silhouette: {winner['Silhouette']:.4f} | DB: {winner['Davies-Bouldin']:.4f} | CH: {winner['Calinski-Harabasz']:.2f}")
    print(f"Gap: {winner['Gap']:.4f} | BIC: {winner['BIC']}")
    print(f"Bootstrap ARI: mean={winner['Bootstrap_ARI_mean']:.4f} (p5={winner['Bootstrap_ARI_p5']:.4f}) -> '{winner_stable_label}'")
    print(f"Cluster Counts: {winner['Counts']} | Largest Share: {winner['Largest_Cluster_Share']*100:.2f}% | Noise: {winner['Noise_Count']}")

    # Step 2 Hierarchical check if Bootstrap ARI < 0.70
    hierarchical_info = build_hierarchical_nesting(X, valid_sorted, winner)
    if hierarchical_info:
        print("\n[!] HIERARCHICAL REPORTING TRIGGERED (Bootstrap ARI < 0.70):")
        mc = hierarchical_info['most_stable_coarse_flat_solution']
        print(f"    Most stable coarse flat solution: {mc['algorithm']} ({mc['config']}), ARI={mc['bootstrap_ari_mean']:.4f}")
        nf = hierarchical_info['nested_ward_hierarchy']['finer_archetype_level']
        print(f"    Nested Ward finer level (k={nf['k']}): Sil={nf['silhouette_score']:.4f}, ARI={nf['bootstrap_ari_mean']:.4f}")

    # Archetype Naming from centroids (NO ARGMAX, STRICT 'Dominant' RULE, <10 outlier flag)
    print("\n[3/7] Deriving centroid-based archetype names & metadata...")
    archetype_meta = derive_archetype_names(props_df, winner['Labels'], feature_cols)
    for cid, meta in archetype_meta.items():
        print(f"      Cluster {cid} (n={meta['country_count']}): '{meta['archetype_name']}' | Top Elevated: {meta['top_elevated_subsectors']} | Flag: {meta['outlier_flag']}")
    save_json_deterministic(archetype_meta, 'archetype_metadata.json')

    # Best valid config per algorithm family (+ best raw DBSCAN)
    best_per_algo = []
    for fam in ['K-Means', 'GMM', 'Agglomerative', 'DBSCAN']:
        fam_valid = [r for r in valid_sorted if r['Family'] == fam]
        if fam_valid:
            best_r = fam_valid[0]
            status = "WINNER" if best_r is winner else f"Valid ({'stable' if best_r['Bootstrap_ARI_mean'] >= STABLE_LABEL_THRESHOLD else 'moderately stable'})"
        else:
            best_r = best_raw_dbscan
            status = f"REJECTED ({best_r['Rejection_Reason']})"

        best_per_algo.append({
            'Algorithm': best_r['Algorithm'],
            'Family': best_r['Family'],
            'Config': best_r['Config'],
            'k': best_r['k'],
            'Silhouette': best_r['Silhouette'],
            'Davies-Bouldin': best_r['Davies-Bouldin'],
            'Calinski-Harabasz': best_r['Calinski-Harabasz'],
            'Gap': best_r['Gap'],
            'BIC': best_r['BIC'],
            'Bootstrap_ARI_mean': best_r['Bootstrap_ARI_mean'],
            'Bootstrap_ARI_p5': best_r['Bootstrap_ARI_p5'],
            'Cluster_Counts': best_r['Counts'],
            'Min_Cluster_Size': best_r['Min_Cluster_Size'],
            'Largest_Cluster_Share': best_r['Largest_Cluster_Share'],
            'Noise_Count': best_r['Noise_Count'],
            'Global_Rank': best_r.get('Global_Rank', 'N/A'),
            'Global_Rank_Score': best_r.get('Global_Rank_Score', 'N/A'),
            'Status': status
        })

    # Export clustering_benchmark_all_runs.csv with exact schema
    export_rows = []
    for r in raw_runs:
        export_rows.append({
            'Algorithm': r['Algorithm'],
            'Config': r['Config'],
            'k': r['k'],
            'Silhouette': r['Silhouette'],
            'Davies-Bouldin': r['Davies-Bouldin'],
            'Calinski-Harabasz': r['Calinski-Harabasz'],
            'Gap': r['Gap'],
            'BIC': r['BIC'],
            'Bootstrap_ARI_mean': r['Bootstrap_ARI_mean'],
            'Bootstrap_ARI_p5': r['Bootstrap_ARI_p5'],
            'Min_Cluster_Size': r['Min_Cluster_Size'],
            'Largest_Cluster_Share': r['Largest_Cluster_Share'],
            'Noise_Count': r['Noise_Count'],
            'Valid': r['Valid'],
            'Rejection_Reason': r['Rejection_Reason'],
            'Global_Rank': r.get('Global_Rank', None),
            'Family_Rank': r.get('Family_Rank', None)
        })
    save_csv_deterministic(pd.DataFrame(export_rows), 'clustering_benchmark_all_runs.csv', index=False)

    # Step 3 Per-Country Outputs: stability, nearest 3 CLR neighbors, top-3 GMM probabilities
    print("\n[4/7] Computing per-country stability, top-3 CLR neighbors, and GMM soft probabilities...")
    win_labels = winner['Labels']
    win_k = winner['k']

    # Fit/reuse GMM at winning k for top-3 soft membership probabilities
    if winner['Family'] == 'GMM':
        gmm_soft = winner['Model']
        probs_all = gmm_soft.predict_proba(X)
        gmm_lbls = gmm_soft.predict(X)
        # Identity mapping
        gmm_to_win = {c: c for c in range(win_k)}
    else:
        gmm_soft = GaussianMixture(n_components=win_k, covariance_type='diag', reg_covar=GMM_REG_COVAR, random_state=RANDOM_SEED).fit(X)
        gmm_lbls = gmm_soft.predict(X)
        cm_g = confusion_matrix(win_labels, gmm_lbls)
        ri, ci = linear_sum_assignment(-cm_g)
        gmm_to_win = {int(c): int(r) for r, c in zip(ri, ci)}
        probs_raw = gmm_soft.predict_proba(X)
        probs_all = np.zeros_like(probs_raw)
        for g_c, w_c in gmm_to_win.items():
            probs_all[:, w_c] = probs_raw[:, g_c]

    # Pairwise CLR Euclidean distance matrix for top-3 neighbors
    dist_mat = np.linalg.norm(X[:, None, :] - X[None, :, :], axis=2)

    per_country_stab = winner['Per_Country_Stability']
    clustered_df = props_df.copy()
    clustered_df['Cluster'] = win_labels
    clustered_df['Archetype_Name'] = [archetype_meta[str(int(c))]['archetype_name'] for c in win_labels]
    clustered_df['stability_score'] = per_country_stab
    clustered_df['stability_status'] = ['unstable' if s < STABLE_LABEL_THRESHOLD else 'stable' for s in per_country_stab]

    nn1, nn2, nn3 = [], [], []
    p1_c, p1_v, p2_c, p2_v, p3_c, p3_v = [], [], [], [], [], []

    for i in range(N):
        d_row = dist_mat[i].copy()
        d_row[i] = np.inf
        top3_n = np.argsort(d_row)[:3]
        nn1.append(f"{codes[top3_n[0]]} ({names[top3_n[0]]})")
        nn2.append(f"{codes[top3_n[1]]} ({names[top3_n[1]]})")
        nn3.append(f"{codes[top3_n[2]]} ({names[top3_n[2]]})")

        p_row = probs_all[i]
        top_p_idx = np.argsort(-p_row)[:3]
        p1_c.append(int(top_p_idx[0]))
        p1_v.append(float(p_row[top_p_idx[0]]))
        p2_c.append(int(top_p_idx[1]) if len(top_p_idx) > 1 else None)
        p2_v.append(float(p_row[top_p_idx[1]]) if len(top_p_idx) > 1 else 0.0)
        p3_c.append(int(top_p_idx[2]) if len(top_p_idx) > 2 else None)
        p3_v.append(float(p_row[top_p_idx[2]]) if len(top_p_idx) > 2 else 0.0)

    clustered_df['nearest_neighbor_1'] = nn1
    clustered_df['nearest_neighbor_2'] = nn2
    clustered_df['nearest_neighbor_3'] = nn3
    clustered_df['gmm_top1_cluster'] = p1_c
    clustered_df['gmm_top1_prob'] = p1_v
    clustered_df['gmm_top2_cluster'] = p2_c
    clustered_df['gmm_top2_prob'] = p2_v
    clustered_df['gmm_top3_cluster'] = p3_c
    clustered_df['gmm_top3_prob'] = p3_v

    save_csv_deterministic(clustered_df, 'final_clustered_proportions.csv', index=False)

    country_stab_df = clustered_df[[
        'Country_code_A3', 'Name', 'Cluster', 'Archetype_Name', 'stability_score', 'stability_status',
        'nearest_neighbor_1', 'nearest_neighbor_2', 'nearest_neighbor_3',
        'gmm_top1_cluster', 'gmm_top1_prob', 'gmm_top2_cluster', 'gmm_top2_prob', 'gmm_top3_cluster', 'gmm_top3_prob'
    ]].rename(columns={'Cluster': 'reference_cluster', 'Archetype_Name': 'archetype_name', 'stability_status': 'status'})
    save_csv_deterministic(country_stab_df, 'country_stability.csv', index=False)

    # Export model_inference_params.json for pure NumPy classification in app.py
    clr_centroids = {
        str(int(c)): X[win_labels == c].mean(axis=0).tolist()
        for c in sorted(np.unique(win_labels))
    }
    inference_params = {
        'winning_algorithm': winner['Algorithm'],
        'winning_config': winner['Config'],
        'k': win_k,
        'feature_columns': feature_cols,
        'kept_features': feat_report['kept_features'],
        'merged_into_other': feat_report['merged_into_other'],
        'zero_replacement_method': 'multiplicative_replacement',
        'default_zero_epsilon': DEFAULT_ZERO_EPSILON,
        'clr_centroids': clr_centroids,
        'gmm_soft_membership': {
            'covariance_type': gmm_soft.covariance_type,
            'weights': gmm_soft.weights_.tolist(),
            'means': gmm_soft.means_.tolist(),
            'covariances': gmm_soft.covariances_.tolist(),
            'component_to_winning_cluster_map': {str(k): v for k, v in gmm_to_win.items()}
        }
    }
    save_json_deterministic(inference_params, 'model_inference_params.json')

    # Step 4 & Step 7 Validation Suite
    print("\n[5/7] Running Step 4 validations & Step 7 simple baseline comparison...")
    # (b) Temporal stability 2023 vs 2019-2023
    clr_avg_df = pd.read_csv('clr_transformed_2019_2023_df.csv')
    X_avg = clr_avg_df[feature_cols].values
    pred_avg = predict_from_fitted_or_centroids(winner['Model'], X, win_labels, X_avg)
    temporal_ari = float(adjusted_rand_score(win_labels, pred_avg))
    aligned_avg = align_labels_hungarian(win_labels, pred_avg)
    changed_mask = (win_labels != aligned_avg)
    changed_countries = []
    for i in range(N):
        if changed_mask[i]:
            changed_countries.append({
                'Country_code_A3': codes[i],
                'Name': names[i],
                'cluster_2023': int(win_labels[i]),
                'cluster_2019_2023': int(aligned_avg[i])
            })
    save_csv_deterministic(pd.DataFrame(changed_countries), 'cluster_stability_2023_vs_2019_2023.csv', index=False)

    # (c) Zero-handling sensitivity
    zero_sens = run_zero_handling_sensitivity(
        raw_props_df, all_candidates_df, feature_cols,
        winner['Family'], winner['Algorithm'], win_k, win_labels, RANDOM_SEED
    )

    # (d) CLR vs ILR sanity check
    ilr_cols = [c for c in ilr_df.columns if c.startswith('ILR_')]
    X_ilr = ilr_df[ilr_cols].values
    _, ilr_labels = winner['Fit_Fn'](X_ilr, RANDOM_SEED)
    clr_vs_ilr_ari = float(adjusted_rand_score(win_labels, ilr_labels))

    # (e) Algorithm-agreement ARI at chosen k
    lbl_km_k = KMeans(n_clusters=win_k, random_state=RANDOM_SEED, n_init=KMEANS_N_INIT).fit_predict(X)
    gmm_best_at_k = max([r for r in valid_runs if r['Family'] == 'GMM' and r['k'] == win_k], key=lambda r: r['Silhouette'], default=None)
    lbl_gmm_k = gmm_best_at_k['Labels'] if gmm_best_at_k else GaussianMixture(n_components=win_k, covariance_type='diag', reg_covar=GMM_REG_COVAR, random_state=RANDOM_SEED).fit_predict(X)
    lbl_ward_k = AgglomerativeClustering(n_clusters=win_k, linkage='ward').fit_predict(X)

    algo_agreement = {
        'k': win_k,
        'gmm_variant_used': gmm_best_at_k['Algorithm'] if gmm_best_at_k else 'GMM (diag)',
        'kmeans_vs_gmm_ari': float(adjusted_rand_score(lbl_km_k, lbl_gmm_k)),
        'kmeans_vs_ward_ari': float(adjusted_rand_score(lbl_km_k, lbl_ward_k)),
        'gmm_vs_ward_ari': float(adjusted_rand_score(lbl_gmm_k, lbl_ward_k))
    }

    # (f) Step 7 simple 5-sector rule-based baseline
    step7_baseline = compute_step7_rule_based_baseline(legacy_props_df, X, feature_cols)

    validation_report = {
        'protocol_sha256': protocol_sha256,
        'winning_model': f"{winner['Algorithm']} ({winner['Config']})",
        'bootstrap_ari': {
            'resamples': BOOTSTRAP_RESAMPLES,
            'mean': winner['Bootstrap_ARI_mean'],
            'std': winner['Bootstrap_ARI_std'],
            'percentile_5th': winner['Bootstrap_ARI_p5'],
            'stability_label': winner_stable_label,
            'mean_country_stability': float(np.mean(per_country_stab)),
            'unstable_countries_count': int(np.sum(per_country_stab < STABLE_LABEL_THRESHOLD))
        },
        'temporal_stability_2019_2023': {
            'ari': temporal_ari,
            'stability_percentage': float((N - len(changed_countries)) / N * 100.0),
            'changed_count': len(changed_countries),
            'changed_countries': changed_countries
        },
        'zero_handling_sensitivity': zero_sens,
        'clr_vs_ilr_sanity_check': {
            'ari': clr_vs_ilr_ari,
            'note': "Sanity check only: ILR and CLR share identical pairwise Euclidean distances."
        },
        'algorithm_agreement_ari_at_chosen_k': algo_agreement,
        'step7_rule_based_baseline': step7_baseline
    }
    save_json_deterministic(validation_report, 'validation_report.json')

    # Precomputed Heavy Visualizations & Curves
    print("\n[6/7] Exporting precomputed PCA, t-SNE, Ward Dendrogram, and Curve trajectories...")
    pca_2d = PCA(n_components=2, random_state=RANDOM_SEED).fit(X)
    c2d = pca_2d.transform(X)
    pca_3d = PCA(n_components=3, random_state=RANDOM_SEED).fit(X)
    c3d = pca_3d.transform(X)
    arch_names = [archetype_meta[str(int(l))]['archetype_name'] for l in win_labels]

    pca_payload = {
        'pca_2d': {
            'explained_variance_ratio': pca_2d.explained_variance_ratio_.tolist(),
            'total_explained_variance': float(np.sum(pca_2d.explained_variance_ratio_)),
            'loadings': {feature_cols[i]: [float(pca_2d.components_[0, i]), float(pca_2d.components_[1, i])] for i in range(D)},
            'points': [{'country_code': codes[i], 'country_name': names[i], 'cluster_id': int(win_labels[i]), 'archetype_name': arch_names[i], 'x': float(c2d[i, 0]), 'y': float(c2d[i, 1])} for i in range(N)]
        },
        'pca_3d': {
            'explained_variance_ratio': pca_3d.explained_variance_ratio_.tolist(),
            'total_explained_variance': float(np.sum(pca_3d.explained_variance_ratio_)),
            'loadings': {feature_cols[i]: [float(pca_3d.components_[0, i]), float(pca_3d.components_[1, i]), float(pca_3d.components_[2, i])] for i in range(D)},
            'points': [{'country_code': codes[i], 'country_name': names[i], 'cluster_id': int(win_labels[i]), 'archetype_name': arch_names[i], 'x': float(c3d[i, 0]), 'y': float(c3d[i, 1]), 'z': float(c3d[i, 2])} for i in range(N)]
        }
    }
    save_json_deterministic(pca_payload, 'pca_coordinates.json')

    tsne_coords = TSNE(n_components=2, perplexity=30, random_state=RANDOM_SEED, init='pca', learning_rate='auto').fit_transform(X)
    save_json_deterministic({
        'perplexity': 30,
        'points': [{'country_code': codes[i], 'country_name': names[i], 'cluster_id': int(win_labels[i]), 'archetype_name': arch_names[i], 'x': float(tsne_coords[i, 0]), 'y': float(tsne_coords[i, 1])} for i in range(N)]
    }, 'tsne_coordinates.json')

    Z_ward = linkage(X, method='ward')
    dendro = dendrogram(Z_ward, no_plot=True, labels=codes)
    save_json_deterministic({
        'linkage_matrix': [[int(r[0]), int(r[1]), float(r[2]), int(r[3])] for r in Z_ward],
        'icoord': dendro['icoord'],
        'dcoord': dendro['dcoord'],
        'leaves': dendro['leaves'],
        'ivl': dendro['ivl'],
        'color_list': dendro['color_list']
    }, 'dendrogram_data.json')

    # Silhouette-vs-k and Stability-vs-k curves
    def get_curve_metric(fam_prefix, algo_exact, metric):
        vals = []
        for k_v in K_RANGE:
            match = [r for r in raw_runs if r['Algorithm'] == algo_exact and r['k'] == k_v]
            vals.append(match[0][metric] if match and match[0][metric] is not None else None)
        return vals

    curve_data = {
        'k_range': K_RANGE,
        'kmeans_silhouette': get_curve_metric('K-Means', 'K-Means', 'Silhouette'),
        'kmeans_bootstrap_ari': get_curve_metric('K-Means', 'K-Means', 'Bootstrap_ARI_mean'),
        'kmeans_gap': get_curve_metric('K-Means', 'K-Means', 'Gap'),
        'kmeans_inertia': get_curve_metric('K-Means', 'K-Means', 'Inertia'),
        'gmm_diag_silhouette': get_curve_metric('GMM', 'GMM (diag)', 'Silhouette'),
        'gmm_diag_bootstrap_ari': get_curve_metric('GMM', 'GMM (diag)', 'Bootstrap_ARI_mean'),
        'gmm_diag_bic': get_curve_metric('GMM', 'GMM (diag)', 'BIC'),
        'ward_silhouette': get_curve_metric('Agglomerative', 'Agglomerative (ward)', 'Silhouette'),
        'ward_bootstrap_ari': get_curve_metric('Agglomerative', 'Agglomerative (ward)', 'Bootstrap_ARI_mean')
    }
    save_json_deterministic(curve_data, 'curve_data.json')

    # Canonical model_evaluation_summary.json sealed with protocol SHA-256
    eval_summary = {
        'status': 'success',
        'protocol_sha256': protocol_sha256,
        'total_configs_evaluated': len(raw_runs),
        'total_valid_configs': len(valid_runs),
        'winning_model': {
            'algorithm': winner['Algorithm'],
            'family': winner['Family'],
            'config': winner['Config'],
            'k': win_k,
            'global_rank': winner['Global_Rank'],
            'global_rank_score': winner['Global_Rank_Score'],
            'stability_label': winner_stable_label,
            'silhouette_score': winner['Silhouette'],
            'davies_bouldin_index': winner['Davies-Bouldin'],
            'calinski_harabasz_index': winner['Calinski-Harabasz'],
            'gap_statistic': winner['Gap'],
            'bic': winner['BIC'],
            'bootstrap_ari_mean': winner['Bootstrap_ARI_mean'],
            'bootstrap_ari_p5': winner['Bootstrap_ARI_p5'],
            'cluster_counts': winner['Counts'],
            'largest_cluster_share': winner['Largest_Cluster_Share'],
            'noise_count': winner['Noise_Count'],
            'total_grouped': N
        },
        'hierarchical_reporting': hierarchical_info,
        'best_valid_per_algorithm': best_per_algo,
        'bootstrap_stability': validation_report['bootstrap_ari'],
        'temporal_5year_stability': validation_report['temporal_stability_2019_2023'],
        'ilr_robustness': validation_report['clr_vs_ilr_sanity_check'],
        'curve_data': curve_data
    }
    save_json_deterministic(eval_summary, 'model_evaluation_summary.json')

    print(f"\n[7/7] Pipeline completed in {time.time() - t_start:.2f}s. Exported all artifacts cleanly.")
    print("=" * 85)
    return eval_summary


if __name__ == '__main__':
    run_model_training()
