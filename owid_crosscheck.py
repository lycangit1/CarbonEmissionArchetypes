# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Step 5: OWID / Climate Watch Cross-Check
Module: owid_crosscheck.py

Note on Epistemic Independence:
    Our World in Data (OWID) sectoral GHG emissions data is a second compilation
    derived from Climate Watch, not fully independent of EDGAR. This cross-check
    tests whether independent clustering on OWID's own sector taxonomy at the latest
    common year reproduces structural archetypes compatible with the primary
    EDGAR sub-sector K-Means (k=3) partition.
"""

import json
from typing import Dict, List, Any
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
from scipy.optimize import linear_sum_assignment

from config import (
    RANDOM_SEED,
    DEFAULT_ZERO_EPSILON,
    OWID_COMMON_YEAR,
    OWID_SOURCE_CSV,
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
    STABLE_LABEL_THRESHOLD,
    get_protocol_sha256,
    save_json_deterministic
)
from data_pipeline import (
    multiplicative_zero_replacement,
    compute_clr_and_ilr
)
from model_training import (
    check_validity,
    compute_gap_statistic,
    evaluate_bootstrap_stability,
    derive_archetype_names
)


def run_owid_crosscheck() -> Dict[str, Any]:
    """Runs the Step 5 OWID/Climate Watch clustering cross-check against EDGAR K-Means (k=3)."""
    print("=" * 85)
    print("STEP 5: OWID / CLIMATE WATCH CROSS-CHECK")
    print("=" * 85)

    protocol_sha256 = get_protocol_sha256()

    # Load EDGAR primary clustering & provenance
    edgar_df = pd.read_csv('final_clustered_proportions.csv')
    with open('edgar_provenance_metadata.json', 'r', encoding='utf-8') as f:
        edgar_prov = json.load(f)
    with open('archetype_metadata.json', 'r', encoding='utf-8') as f:
        edgar_arch_meta = json.load(f)

    edgar_years = set(range(int(edgar_prov['start_year']), int(edgar_prov['end_year']) + 1))

    # Load OWID dataset
    owid_raw = pd.read_csv(OWID_SOURCE_CSV)
    owid_years = set(int(y) for y in owid_raw['Year'].dropna().unique())
    common_years = sorted(edgar_years & owid_years)
    latest_common_year = int(max(common_years))

    if latest_common_year != OWID_COMMON_YEAR:
        raise ValueError(f"Expected OWID_COMMON_YEAR={OWID_COMMON_YEAR}, computed latest_common_year={latest_common_year}")

    print(f"[1/4] Latest common year in EDGAR & OWID: {latest_common_year}")

    sub = owid_raw[owid_raw['Year'] == latest_common_year].copy()

    # Drop Land-use change and forestry (can be negative)
    dropped_lucf_col = 'Land-use change and forestry'
    owid_sector_cols = [
        c for c in owid_raw.columns
        if c not in ['Entity', 'Code', 'Year', dropped_lucf_col]
    ]

    # Separate non-country aggregates (missing Code or OWID_* prefix)
    agg_mask = sub['Code'].isna() | sub['Code'].astype(str).str.startswith('OWID')
    excluded_aggregates = [
        {'Code': str(r['Code']), 'Entity': str(r['Entity']), 'Reason': 'Non-country OWID regional/income aggregate'}
        for _, r in sub[agg_mask].iterrows()
    ]

    iso_df = sub[~agg_mask].copy().reset_index(drop=True)

    # Check NaNs / negatives / zero-sum / micro-sparse entities strictly within OWID
    nan_cells_filled = int(iso_df[owid_sector_cols].isna().sum().sum())
    vals_df = iso_df[owid_sector_cols].fillna(0.0).copy()
    if (vals_df.values < 0).any():
        raise ValueError("Unexpected negative sector emission value in OWID after dropping LUCF.")

    vals_df['total_emissions'] = vals_df.sum(axis=1)
    vals_df['nonzero_sectors'] = (vals_df[owid_sector_cols] > 0).sum(axis=1)

    excluded_entities = []
    keep_indices = []
    # Exclude zero-total or severely sparse micro-entities (< 4 non-zero out of 10 sectors, matching ~33% sparsity guard)
    min_owid_nonzero = 4
    for idx, row in iso_df.iterrows():
        tot = float(vals_df.loc[idx, 'total_emissions'])
        nz = int(vals_df.loc[idx, 'nonzero_sectors'])
        if tot <= 0.0:
            excluded_entities.append({
                'Code': str(row['Code']),
                'Entity': str(row['Entity']),
                'Reason': 'Zero total emissions across modeled OWID sectors'
            })
        elif nz < min_owid_nonzero:
            excluded_entities.append({
                'Code': str(row['Code']),
                'Entity': str(row['Entity']),
                'Reason': f'Fewer than {min_owid_nonzero} non-zero OWID sectors ({nz}/10 non-zero)'
            })
        else:
            keep_indices.append(idx)

    clean_iso_df = iso_df.loc[keep_indices].copy().reset_index(drop=True)
    clean_vals_df = vals_df.loc[keep_indices, owid_sector_cols].copy().reset_index(drop=True)

    # Build compositional proportions strictly from OWID's own sector columns
    raw_props_owid = clean_vals_df.div(clean_vals_df.sum(axis=1), axis=0)
    rep_props_owid, rep_count = multiplicative_zero_replacement(raw_props_owid, eps=DEFAULT_ZERO_EPSILON)
    clr_owid, _ = compute_clr_and_ilr(rep_props_owid)

    X_owid = clr_owid.values
    N_owid, D_owid = X_owid.shape
    print(f"[2/4] OWID clean cohort: N={N_owid} countries, D={D_owid} sectors (dropped LUCF, {rep_count} structural zeros replaced at eps={DEFAULT_ZERO_EPSILON})")

    # Run the SAME protocol algorithm benchmark & validity/ranking rules
    print("[3/4] Running protocol clustering benchmark on OWID CLR matrix...")
    candidates = []
    for k in K_RANGE:
        candidates.append((
            f"K-Means (k={k})", "K-Means", f"k={k}", k, False,
            lambda X_in, s, k=k: (lambda m: (m, m.labels_))(
                KMeans(n_clusters=k, random_state=s, n_init=KMEANS_N_INIT).fit(X_in)
            )
        ))
    for cov in GMM_COVARIANCE_TYPES:
        for k in K_RANGE:
            candidates.append((
                f"GMM ({cov})", "GMM", f"k={k}, cov={cov}", k, True,
                lambda X_in, s, k=k, cov=cov: (lambda m: (m, m.predict(X_in)))(
                    GaussianMixture(n_components=k, covariance_type=cov, reg_covar=GMM_REG_COVAR, random_state=s).fit(X_in)
                )
            ))
    for link in AGGLOMERATIVE_LINKAGES:
        for k in K_RANGE:
            candidates.append((
                f"Agglomerative ({link})", "Agglomerative", f"k={k}, linkage={link}", k, False,
                lambda X_in, s, k=k, link=link: (lambda m: (m, m.labels_))(
                    AgglomerativeClustering(n_clusters=k, linkage=link).fit(X_in)
                )
            ))
    for eps in DBSCAN_EPS_GRID:
        for ms in DBSCAN_MIN_SAMPLES_GRID:
            candidates.append((
                "DBSCAN", "DBSCAN", f"eps={eps}, min_samples={ms}", None, False,
                lambda X_in, s, eps=eps, ms=ms: (lambda m: (m, m.labels_))(
                    DBSCAN(eps=eps, min_samples=ms).fit(X_in)
                )
            ))

    raw_runs = []
    for algo, fam, cfg_str, k_val, is_gmm, fit_fn in candidates:
        model, labels = fit_fn(X_owid, RANDOM_SEED)
        valid, rej_reason, counts, min_sz, max_share, noise_cnt = check_validity(labels, N_owid)
        non_noise_cnt = N_owid - noise_cnt
        actual_k = len([c for c in counts.keys() if c != -1])
        if actual_k >= 2 and non_noise_cnt > actual_k:
            if noise_cnt > 0:
                mask = labels != -1
                sil = float(silhouette_score(X_owid[mask], labels[mask]))
                db = float(davies_bouldin_score(X_owid[mask], labels[mask]))
                ch = float(calinski_harabasz_score(X_owid[mask], labels[mask]))
            else:
                sil = float(silhouette_score(X_owid, labels))
                db = float(davies_bouldin_score(X_owid, labels))
                ch = float(calinski_harabasz_score(X_owid, labels))
        else:
            sil, db, ch = -1.0, 999.0, 0.0

        raw_runs.append({
            'Algorithm': algo,
            'Family': fam,
            'Config': cfg_str,
            'k': actual_k,
            'Silhouette': sil,
            'Davies-Bouldin': db,
            'Calinski-Harabasz': ch,
            'Gap': None,
            'BIC': float(model.bic(X_owid)) if is_gmm else None,
            'Bootstrap_ARI_mean': None,
            'Bootstrap_ARI_p5': None,
            'Bootstrap_ARI_std': None,
            'Min_Cluster_Size': min_sz,
            'Largest_Cluster_Share': max_share,
            'Noise_Count': noise_cnt,
            'Valid': valid,
            'Rejection_Reason': rej_reason or 'None',
            'Counts': counts,
            'Labels': labels,
            'Fit_Fn': fit_fn
        })

    valid_runs = [r for r in raw_runs if r['Valid']]
    if not valid_runs:
        raise RuntimeError("No valid clustering configuration found on OWID dataset.")

    for r in valid_runs:
        r['Gap'] = compute_gap_statistic(
            X_owid, r['Labels'],
            lambda Xr, s, fn=r['Fit_Fn']: fn(Xr, s)[1],
            n_refs=GAP_REFERENCE_DRAWS, seed=RANDOM_SEED
        )
        boot_res = evaluate_bootstrap_stability(
            X_owid, r['Labels'], r['Fit_Fn'],
            n_resamples=BOOTSTRAP_RESAMPLES, seed=RANDOM_SEED
        )
        r['Bootstrap_ARI_mean'] = boot_res['mean']
        r['Bootstrap_ARI_p5'] = boot_res['p5']
        r['Bootstrap_ARI_std'] = boot_res['std']

    df_valid = pd.DataFrame(valid_runs)
    df_valid['R_Sil'] = df_valid['Silhouette'].rank(ascending=False)
    df_valid['R_DB'] = df_valid['Davies-Bouldin'].rank(ascending=True)
    df_valid['R_CH'] = df_valid['Calinski-Harabasz'].rank(ascending=False)
    df_valid['R_Gap'] = df_valid['Gap'].rank(ascending=False)
    df_valid['R_ARI'] = df_valid['Bootstrap_ARI_mean'].rank(ascending=False)
    df_valid['Avg_Global_Rank'] = (
        df_valid['R_Sil'] + df_valid['R_DB'] + df_valid['R_CH'] + df_valid['R_Gap'] + df_valid['R_ARI']
    ) / 5.0

    for i, idx_orig in enumerate(df_valid.index):
        valid_runs[i]['Global_Rank_Score'] = float(df_valid.loc[idx_orig, 'Avg_Global_Rank'])

    valid_sorted = sorted(valid_runs, key=lambda r: (r['Global_Rank_Score'], -r['Bootstrap_ARI_mean']))
    owid_winner = valid_sorted[0]
    owid_labels = owid_winner['Labels']

    # Derive OWID centroid-based archetype names
    owid_props_for_names = clean_iso_df[['Code', 'Entity']].rename(columns={'Code': 'Country_code_A3', 'Entity': 'Name'})
    owid_props_for_names = pd.concat([owid_props_for_names, rep_props_owid], axis=1)
    owid_arch_meta = derive_archetype_names(owid_props_for_names, owid_labels, owid_sector_cols)

    # Top 5 OWID valid runs summary
    top_owid_configs = [
        {
            'global_rank': idx + 1,
            'algorithm': r['Algorithm'],
            'config': r['Config'],
            'k': r['k'],
            'silhouette': r['Silhouette'],
            'davies_bouldin': r['Davies-Bouldin'],
            'calinski_harabasz': r['Calinski-Harabasz'],
            'gap': r['Gap'],
            'bootstrap_ari_mean': r['Bootstrap_ARI_mean'],
            'bootstrap_ari_p5': r['Bootstrap_ARI_p5'],
            'avg_global_rank_score': r['Global_Rank_Score'],
            'cluster_counts': r['Counts']
        }
        for idx, r in enumerate(valid_sorted[:5])
    ]

    # Map countries between EDGAR (N=213) and OWID clean cohort (N_owid)
    print("[4/4] Mapping countries & computing EDGAR vs OWID ARI & confusion matrix...")
    clean_iso_df['owid_cluster'] = owid_labels
    edgar_sub = edgar_df[['Country_code_A3', 'Name', 'Cluster', 'Archetype_Name']].rename(columns={
        'Cluster': 'edgar_cluster',
        'Archetype_Name': 'edgar_archetype_name'
    })
    owid_sub = clean_iso_df[['Code', 'Entity', 'owid_cluster']].rename(columns={
        'Code': 'Country_code_A3',
        'Entity': 'owid_entity_name'
    })

    matched_df = pd.merge(edgar_sub, owid_sub, on='Country_code_A3', how='inner')
    edgar_codes = set(edgar_sub['Country_code_A3'])
    owid_codes = set(owid_sub['Country_code_A3'])

    unmatched_edgar_only = [
        {'Country_code_A3': r['Country_code_A3'], 'Name': r['Name'], 'edgar_cluster': int(r['edgar_cluster'])}
        for _, r in edgar_sub[~edgar_sub['Country_code_A3'].isin(owid_codes)].sort_values('Country_code_A3').iterrows()
    ]
    unmatched_owid_only = [
        {'Country_code_A3': r['Country_code_A3'], 'Entity': r['owid_entity_name'], 'owid_cluster': int(r['owid_cluster'])}
        for _, r in owid_sub[~owid_sub['Country_code_A3'].isin(edgar_codes)].sort_values('Country_code_A3').iterrows()
    ]

    y_edgar = matched_df['edgar_cluster'].values.astype(int)
    y_owid = matched_df['owid_cluster'].values.astype(int)

    edgar_ids = sorted(np.unique(y_edgar).tolist())
    owid_ids = sorted(np.unique(y_owid).tolist())

    # Full rectangular contingency matrix (rows = EDGAR clusters, cols = OWID clusters)
    ctab = pd.crosstab(
        pd.Series(y_edgar, name='EDGAR'),
        pd.Series(y_owid, name='OWID')
    ).reindex(index=edgar_ids, columns=owid_ids, fill_value=0)

    cm_values = ctab.values.tolist()
    ri, ci = linear_sum_assignment(-ctab.values)
    best_overlap_count = int(ctab.values[ri, ci].sum())
    best_overlap_pct = float(best_overlap_count / len(matched_df) * 100.0)
    hungarian_mapping = [
        {
            'edgar_cluster': int(edgar_ids[r]),
            'edgar_archetype': edgar_arch_meta[str(edgar_ids[r])]['archetype_name'],
            'owid_cluster': int(owid_ids[c]),
            'owid_archetype': owid_arch_meta[str(owid_ids[c])]['archetype_name'],
            'shared_countries': int(ctab.values[r, c])
        }
        for r, c in zip(ri, ci)
    ]

    ari_edgar_vs_owid = float(adjusted_rand_score(y_edgar, y_owid))

    # Also compute same-k=3 K-Means on OWID for an apples-to-apples k=3 diagnostic (strictly secondary to protocol winner)
    km3_owid = KMeans(n_clusters=len(edgar_ids), random_state=RANDOM_SEED, n_init=KMEANS_N_INIT).fit_predict(X_owid)
    clean_iso_df['owid_km3_cluster'] = km3_owid
    matched_km3 = pd.merge(
        edgar_sub,
        clean_iso_df[['Code', 'owid_km3_cluster']].rename(columns={'Code': 'Country_code_A3'}),
        on='Country_code_A3', how='inner'
    )
    y_edgar_km3 = matched_km3['edgar_cluster'].values.astype(int)
    y_owid_km3 = matched_km3['owid_km3_cluster'].values.astype(int)
    ctab_km3 = pd.crosstab(
        pd.Series(y_edgar_km3, name='EDGAR'),
        pd.Series(y_owid_km3, name='OWID_KM3')
    ).reindex(index=edgar_ids, columns=sorted(np.unique(y_owid_km3).tolist()), fill_value=0)
    ari_km3_diagnostic = float(adjusted_rand_score(y_edgar_km3, y_owid_km3))

    report = {
        'protocol_sha256': protocol_sha256,
        'epistemic_independence_note': (
            "OWID sectoral GHG data is a second compilation derived from Climate Watch, "
            "not fully independent of EDGAR. Agreement demonstrates cross-compilation robustness "
            "across different sector taxonomies rather than independent primary-inventory validation."
        ),
        'source_dataset': {
            'filename': OWID_SOURCE_CSV,
            'common_year': latest_common_year,
            'dropped_column': dropped_lucf_col,
            'dropped_column_reason': 'Land-use change and forestry can take negative net sink values, incompatible with compositional shares.',
            'owid_sector_columns': owid_sector_cols,
            'num_owid_sectors': D_owid,
            'missing_cells_filled_zero': nan_cells_filled,
            'structural_zeros_replaced': rep_count,
            'zero_replacement_epsilon': DEFAULT_ZERO_EPSILON
        },
        'entity_filtering': {
            'total_rows_at_common_year': len(sub),
            'excluded_aggregates_count': len(excluded_aggregates),
            'excluded_aggregates': excluded_aggregates,
            'excluded_entities_count': len(excluded_entities),
            'excluded_entities': excluded_entities,
            'owid_clean_cohort_count': N_owid
        },
        'owid_protocol_benchmark': {
            'total_valid_configs': len(valid_runs),
            'winning_model': f"{owid_winner['Algorithm']} ({owid_winner['Config']})",
            'winning_algorithm': owid_winner['Algorithm'],
            'winning_config': owid_winner['Config'],
            'winning_k': int(owid_winner['k']),
            'silhouette_score': owid_winner['Silhouette'],
            'davies_bouldin_index': owid_winner['Davies-Bouldin'],
            'calinski_harabasz_index': owid_winner['Calinski-Harabasz'],
            'gap_statistic': owid_winner['Gap'],
            'bootstrap_ari_mean': owid_winner['Bootstrap_ARI_mean'],
            'bootstrap_ari_p5': owid_winner['Bootstrap_ARI_p5'],
            'stability_label': 'stable' if owid_winner['Bootstrap_ARI_mean'] >= STABLE_LABEL_THRESHOLD else 'moderately stable',
            'cluster_counts': owid_winner['Counts'],
            'owid_archetypes': owid_arch_meta,
            'top_5_valid_configs': top_owid_configs
        },
        'cross_compilation_comparison': {
            'edgar_reference_model': 'K-Means (k=3)',
            'edgar_cohort_count': len(edgar_sub),
            'matched_countries_count': len(matched_df),
            'unmatched_edgar_only_count': len(unmatched_edgar_only),
            'unmatched_edgar_only': unmatched_edgar_only,
            'unmatched_owid_only_count': len(unmatched_owid_only),
            'unmatched_owid_only': unmatched_owid_only,
            'ari_edgar_vs_owid_protocol_winner': ari_edgar_vs_owid,
            'best_hungarian_aligned_count': best_overlap_count,
            'best_hungarian_aligned_percentage': best_overlap_pct,
            'hungarian_cluster_alignment': hungarian_mapping,
            'confusion_matrix': {
                'row_axis': 'EDGAR K-Means (k=3)',
                'row_labels': [
                    {'cluster_id': int(cid), 'archetype_name': edgar_arch_meta[str(cid)]['archetype_name']}
                    for cid in edgar_ids
                ],
                'column_axis': f"OWID {owid_winner['Algorithm']} ({owid_winner['Config']})",
                'column_labels': [
                    {'cluster_id': int(cid), 'archetype_name': owid_arch_meta[str(cid)]['archetype_name']}
                    for cid in owid_ids
                ],
                'matrix': cm_values
            },
            'secondary_fixed_k3_kmeans_diagnostic': {
                'note': 'Fixed K-Means (k=3) on OWID shown solely for 3x3 comparison alongside the protocol winner.',
                'ari_edgar_vs_owid_km3': ari_km3_diagnostic,
                'confusion_matrix_3x3': ctab_km3.values.tolist()
            }
        }
    }

    save_json_deterministic(report, 'owid_crosscheck_report.json')

    print("\n--- OWID CROSS-CHECK SUMMARY ---")
    print(f"OWID Protocol Winner : {owid_winner['Algorithm']} ({owid_winner['Config']})")
    print(f"OWID Metrics         : Sil={owid_winner['Silhouette']:.4f}, DB={owid_winner['Davies-Bouldin']:.4f}, CH={owid_winner['Calinski-Harabasz']:.2f}, ARI={owid_winner['Bootstrap_ARI_mean']:.4f}")
    print(f"Matched Countries    : {len(matched_df)} (Unmatched EDGAR={len(unmatched_edgar_only)}, OWID={len(unmatched_owid_only)})")
    print(f"ARI (EDGAR k=3 vs OWID winner k={owid_winner['k']}): {ari_edgar_vs_owid:.4f}")
    print(f"ARI (EDGAR k=3 vs OWID fixed k=3 K-Means)       : {ari_km3_diagnostic:.4f}")
    print("Confusion Matrix (EDGAR rows x OWID winner cols):")
    print(ctab)
    print("Saved -> owid_crosscheck_report.json")
    return report


if __name__ == '__main__':
    run_owid_crosscheck()
