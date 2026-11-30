# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Step 6: Post-Hoc Explainable AI (XAI) & Policy Diagnostics
Module: xai_equivalence.py

Implements Step 6 of the Frozen Sub-Sector Protocol:
1. Loads the final K-Means (k=3) clustered proportions (final_clustered_proportions.csv),
   unimputed 18 sub-sector emissions (subsector_emissions_all_candidates_df.csv),
   selected feature columns (feature_selection_report.json), and centroid-derived
   archetype names (archetype_metadata.json).
2. Evaluates surrogate DecisionTreeClassifier models across max_depth in [2, 3, 4] via
   5-fold cross-validation; selects the simplest depth within 1 standard error (1-SE rule)
   of the best CV accuracy.
3. Prunes/merges any leaf containing < 3 countries into its parent node to prevent
   small-leaf overfitting, and extracts complete orthogonal rules from ALL remaining
   leaves. Programmatically verifies zero gaps, strictly single-leaf match for all N=213
   countries, and 100% agreement with the pruned tree predictions.
4. Exports strictly separate accuracy/fidelity metrics:
   - tree_train_accuracy
   - tree_cv_accuracy_5fold
   - tree_heldout_fidelity
5. Computes permutation feature importance across all 18 sub-sectors (global + per-archetype
   One-vs-Rest) for BOTH the pruned surrogate Decision Tree and a Random Forest surrogate
   comparison (highlighting sub-sectors with zero tree importance), saving to
   sector_feature_importance.json.
6. Ties each archetype's top elevated sub-sectors to real entries in
   frontend/decarbonization_catalog.json with plain-language descriptive diagnostics
   (explicitly non-causal), and calculates representative 5% equivalence cuts.
7. Exports xai_equivalence_results.json and sector_feature_importance.json at 10-decimal precision.
"""

import os
import json
from typing import Dict, List, Tuple, Any
import numpy as np
import pandas as pd

from sklearn.tree import DecisionTreeClassifier, _tree
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import KFold, cross_val_score
from sklearn.inspection import permutation_importance

from config import (
    RANDOM_SEED,
    MIN_CLUSTER_SIZE,
    get_protocol_sha256,
    save_json_deterministic
)

SUBSECTOR_TO_CATALOG_KEY = {
    'Aviation (domestic)': 'Transport-Heavy',
    'Other transport': 'Transport-Heavy',
    'Road transport': 'Transport-Heavy',
    'Power & heat': 'Energy-Heavy',
    'Other energy industries': 'Energy-Heavy',
    'Coal mining': 'Energy-Heavy',
    'Oil & gas fugitive': 'Energy-Heavy',
    'Chemicals': 'Industry-Heavy',
    'Industry fuel use': 'Industry-Heavy',
    'Minerals': 'Industry-Heavy',
    'Other industrial processes/products': 'Industry-Heavy',
    'Other': 'Industry-Heavy',
    'Livestock': 'Agriculture-Heavy',
    'Rice': 'Agriculture-Heavy',
    'Soils': 'Agriculture-Heavy',
    'Other agriculture': 'Agriculture-Heavy',
    'Buildings & other': 'Buildings-Heavy',
    'Waste': 'Buildings-Heavy',
}


def load_archetype_metadata(meta_path: str = 'archetype_metadata.json') -> Dict[int, Dict[str, Any]]:
    """Loads centroid-derived archetype metadata dynamically."""
    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"Missing {meta_path}. Run model_training.py first.")
    with open(meta_path, 'r', encoding='utf-8') as f:
        meta = json.load(f)
    return {int(k): v for k, v in meta.items()}


def load_datasets(
    clustered_path: str = 'final_clustered_proportions.csv',
    emissions_path: str = 'subsector_emissions_all_candidates_df.csv',
    feat_report_path: str = 'feature_selection_report.json'
) -> Tuple[pd.DataFrame, pd.DataFrame, List[str]]:
    """Loads clustered sub-sector proportions, raw Gg emissions, and final feature list."""
    with open(feat_report_path, 'r', encoding='utf-8') as f:
        feat_rep = json.load(f)
    feature_cols = feat_rep['final_feature_columns']

    prop_df = pd.read_csv(clustered_path)
    emiss_df = pd.read_csv(emissions_path)

    merged_df = pd.merge(
        prop_df,
        emiss_df[['Country_code_A3', 'Name'] + feature_cols],
        on=['Country_code_A3', 'Name'],
        suffixes=('_share', '_emissions'),
        how='inner'
    )
    if len(merged_df) != len(prop_df):
        raise ValueError(f"Merge count mismatch: expected {len(prop_df)}, got {len(merged_df)}")
    return prop_df, merged_df, feature_cols


def prune_small_leaves(dt_model: DecisionTreeClassifier, min_leaf_samples: int = 3) -> int:
    """
    Post-prunes a fitted DecisionTreeClassifier bottom-up by collapsing any split
    whose left or right leaf contains fewer than `min_leaf_samples` countries into
    its parent node. Returns the number of splits collapsed.
    """
    tree_ = dt_model.tree_
    collapsed_count = 0

    while True:
        changed = False
        for node in range(tree_.node_count):
            left = tree_.children_left[node]
            right = tree_.children_right[node]
            if left == _tree.TREE_LEAF or right == _tree.TREE_LEAF:
                continue
            left_is_leaf = (tree_.children_left[left] == _tree.TREE_LEAF)
            right_is_leaf = (tree_.children_left[right] == _tree.TREE_LEAF)
            if left_is_leaf and right_is_leaf:
                if (int(tree_.n_node_samples[left]) < min_leaf_samples or
                        int(tree_.n_node_samples[right]) < min_leaf_samples):
                    tree_.children_left[node] = _tree.TREE_LEAF
                    tree_.children_right[node] = _tree.TREE_LEAF
                    tree_.feature[node] = _tree.TREE_UNDEFINED
                    tree_.threshold[node] = _tree.TREE_UNDEFINED
                    collapsed_count += 1
                    changed = True
        if not changed:
            break
    return collapsed_count


def select_and_validate_surrogate_tree(
    prop_df: pd.DataFrame,
    feature_cols: List[str],
    candidate_depths: List[int] = None,
    min_leaf_samples: int = MIN_CLUSTER_SIZE,
    seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Evaluates DecisionTreeClassifier across max_depth in [2, 3, 4] via 5-fold CV
    (with <3-sample leaf pruning inside each fold), selects the simplest depth within
    1 standard error (1-SE rule) of the best CV score, fits and prunes on full cohort,
    and returns strictly separate accuracy/fidelity metrics.
    """
    if candidate_depths is None:
        candidate_depths = [2, 3, 4]

    X = prop_df[feature_cols].values
    y = prop_df['Cluster'].values.astype(int)
    kf = KFold(n_splits=5, shuffle=True, random_state=seed)

    depth_results = []
    for d in candidate_depths:
        fold_scores = []
        for train_idx, val_idx in kf.split(X):
            dt_fold = DecisionTreeClassifier(max_depth=d, random_state=seed)
            dt_fold.fit(X[train_idx], y[train_idx])
            prune_small_leaves(dt_fold, min_leaf_samples=min_leaf_samples)
            fold_scores.append(float(dt_fold.score(X[val_idx], y[val_idx])))

        cv_mean = float(np.mean(fold_scores))
        cv_std = float(np.std(fold_scores))
        cv_se = float(cv_std / np.sqrt(len(fold_scores)))

        dt_full_d = DecisionTreeClassifier(max_depth=d, random_state=seed)
        dt_full_d.fit(X, y)
        pruned_splits_d = prune_small_leaves(dt_full_d, min_leaf_samples=min_leaf_samples)
        train_acc_d = float(dt_full_d.score(X, y))

        depth_results.append({
            'max_depth': d,
            'cv_accuracy_mean': cv_mean,
            'cv_accuracy_std': cv_std,
            'cv_accuracy_se': cv_se,
            'train_accuracy': train_acc_d,
            'pruned_splits_on_full': pruned_splits_d
        })

    # 1-SE selection rule: pick simplest depth with cv_mean >= best_cv_mean - best_cv_se
    best_entry = max(depth_results, key=lambda r: r['cv_accuracy_mean'])
    one_se_cutoff = best_entry['cv_accuracy_mean'] - best_entry['cv_accuracy_se']
    within_1se = [r for r in depth_results if r['cv_accuracy_mean'] >= one_se_cutoff]
    selected_entry = min(within_1se, key=lambda r: r['max_depth'])
    selected_depth = int(selected_entry['max_depth'])

    # Fit final selected model & prune small leaves (< 3 countries)
    dt_final = DecisionTreeClassifier(max_depth=selected_depth, random_state=seed)
    dt_final.fit(X, y)
    pruned_splits = prune_small_leaves(dt_final, min_leaf_samples=min_leaf_samples)

    # Separate held-out fidelity computation on same 5 folds against cluster labels
    heldout_fidelity_folds = []
    for train_idx, val_idx in kf.split(X):
        dt_fold = DecisionTreeClassifier(max_depth=selected_depth, random_state=seed)
        dt_fold.fit(X[train_idx], y[train_idx])
        prune_small_leaves(dt_fold, min_leaf_samples=min_leaf_samples)
        preds_val = dt_fold.predict(X[val_idx])
        heldout_fidelity_folds.append(float(np.mean(preds_val == y[val_idx])))

    return {
        'model': dt_final,
        'selected_max_depth': selected_depth,
        'selection_rule': 'Simplest depth in [2, 3, 4] within 1 SE of highest 5-fold CV accuracy',
        'one_se_cutoff': float(one_se_cutoff),
        'min_leaf_samples_enforced': int(min_leaf_samples),
        'pruned_splits_count': int(pruned_splits),
        'depth_selection_cv_results': depth_results,
        'tree_train_accuracy': float(dt_final.score(X, y)),
        'tree_cv_accuracy_5fold': {
            'mean': selected_entry['cv_accuracy_mean'],
            'std': selected_entry['cv_accuracy_std'],
            'se': selected_entry['cv_accuracy_se']
        },
        'tree_heldout_fidelity': float(np.mean(heldout_fidelity_folds))
    }


def extract_all_leaf_rules(
    tree_model: DecisionTreeClassifier,
    feature_names: List[str],
    archetype_meta: Dict[int, Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """
    Traverses the pruned DecisionTree to extract rules from ALL remaining leaves.
    """
    tree_ = tree_model.tree_
    feature_name = [
        feature_names[i] if i != _tree.TREE_UNDEFINED else "undefined!"
        for i in tree_.feature
    ]

    rules = []

    def recurse(node: int, conditions: List[str], raw_conditions: List[Dict[str, Any]]):
        if tree_.children_left[node] != _tree.TREE_LEAF:
            name = feature_name[node]
            threshold = float(tree_.threshold[node])
            recurse(
                tree_.children_left[node],
                conditions + [f"{name} <= {threshold * 100:.2f}%"],
                raw_conditions + [{'feature': name, 'op': '<=', 'threshold': threshold}]
            )
            recurse(
                tree_.children_right[node],
                conditions + [f"{name} > {threshold * 100:.2f}%"],
                raw_conditions + [{'feature': name, 'op': '>', 'threshold': threshold}]
            )
        else:
            val = tree_.value[node][0]
            pred_class_idx = int(np.argmax(val))
            cluster_id = int(tree_model.classes_[pred_class_idx])
            n_samples = int(tree_.n_node_samples[node])
            arch_name = archetype_meta[cluster_id]['archetype_name']
            purity = float((np.max(val) / np.sum(val)) * 100.0)
            cond_str = " AND ".join(conditions) if conditions else "ALL"
            rule_text = (
                f"IF {cond_str} THEN Classify as '{arch_name}' "
                f"(Cluster {cluster_id}, n={n_samples}, purity={purity:.1f}%)"
            )
            rules.append({
                'leaf_id': len(rules),
                'node_id': int(node),
                'cluster_id': cluster_id,
                'archetype_name': arch_name,
                'sample_count': n_samples,
                'purity_percentage': purity,
                'conditions': conditions,
                'raw_conditions': raw_conditions,
                'rule_text': rule_text
            })

    recurse(0, [], [])
    return rules


def verify_leaf_rules_coverage(
    rules: List[Dict[str, Any]],
    X_props: np.ndarray,
    tree_model: DecisionTreeClassifier,
    feature_names: List[str],
    min_leaf_samples: int = MIN_CLUSTER_SIZE
) -> Dict[str, Any]:
    """
    Verifies programmatically that:
    1. Every leaf contains >= min_leaf_samples countries.
    2. Every single country matches strictly 1 leaf rule (zero gaps, zero overlaps).
    3. Every rule prediction equals the pruned tree prediction.
    """
    N = len(X_props)
    tree_preds = tree_model.predict(X_props)

    matched_counts = []
    rule_predictions = []
    min_observed_leaf = min(r['sample_count'] for r in rules) if rules else 0

    for i in range(N):
        x = X_props[i]
        matched_idx = []
        for r_idx, r in enumerate(rules):
            match = True
            for cond in r['raw_conditions']:
                f_idx = feature_names.index(cond['feature'])
                f_val = x[f_idx]
                if cond['op'] == '<=' and not (f_val <= cond['threshold']):
                    match = False
                    break
                if cond['op'] == '>' and not (f_val > cond['threshold']):
                    match = False
                    break
            if match:
                matched_idx.append(r_idx)
        matched_counts.append(len(matched_idx))
        if len(matched_idx) == 1:
            rule_predictions.append(rules[matched_idx[0]]['cluster_id'])
        else:
            rule_predictions.append(-999)

    matches_arr = np.array(matched_counts)
    zero_gaps = bool(np.all(matches_arr == 1))
    predictions_match = bool(np.array_equal(rule_predictions, tree_preds))
    leaf_size_ok = bool(min_observed_leaf >= min_leaf_samples)

    return {
        'total_evaluated_countries': N,
        'min_rules_matched_per_country': int(np.min(matches_arr)),
        'max_rules_matched_per_country': int(np.max(matches_arr)),
        'min_leaf_sample_count': int(min_observed_leaf),
        'all_leaves_meet_min_size': leaf_size_ok,
        'zero_unmatched_gaps': zero_gaps,
        'strictly_single_leaf_match': zero_gaps,
        'rule_prediction_fidelity_to_tree': float(np.mean(np.array(rule_predictions) == tree_preds)),
        'verification_passed': bool(zero_gaps and predictions_match and leaf_size_ok)
    }


def compute_permutation_importances(
    dt_model: DecisionTreeClassifier,
    selected_depth: int,
    prop_df: pd.DataFrame,
    feature_cols: List[str],
    archetype_meta: Dict[int, Dict[str, Any]],
    seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Computes permutation feature importance across all 18 sub-sectors for BOTH:
    - the pruned surrogate Decision Tree (max_depth=selected_depth)
    - a Random Forest surrogate comparison (n_estimators=100, max_depth=5)
    """
    X = prop_df[feature_cols].values
    y = prop_df['Cluster'].values.astype(int)

    perm_dt_global = permutation_importance(dt_model, X, y, n_repeats=30, random_state=seed)
    dt_global = {
        sec: {
            'mean_importance': float(perm_dt_global.importances_mean[i]),
            'std_importance': float(perm_dt_global.importances_std[i])
        }
        for i, sec in enumerate(feature_cols)
    }
    zero_imp_subsectors = [sec for sec, d in dt_global.items() if d['mean_importance'] == 0.0]

    unique_clusters = sorted(np.unique(y))
    dt_per_arch = {}
    for c in unique_clusters:
        y_bin = (y == c).astype(int)
        dt_bin = DecisionTreeClassifier(max_depth=selected_depth, random_state=seed).fit(X, y_bin)
        prune_small_leaves(dt_bin, min_leaf_samples=MIN_CLUSTER_SIZE)
        perm_c = permutation_importance(dt_bin, X, y_bin, n_repeats=30, random_state=seed)
        dt_per_arch[str(int(c))] = {
            'cluster_id': int(c),
            'archetype_name': archetype_meta[int(c)]['archetype_name'],
            'subsector_importances': {
                sec: {
                    'mean_importance': float(perm_c.importances_mean[i]),
                    'std_importance': float(perm_c.importances_std[i])
                }
                for i, sec in enumerate(feature_cols)
            }
        }

    # Random Forest surrogate comparison
    rf = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=seed)
    rf.fit(X, y)
    rf_train_acc = float(rf.score(X, y))
    rf_cv_acc = float(cross_val_score(rf, X, y, cv=5).mean())

    perm_rf_global = permutation_importance(rf, X, y, n_repeats=30, random_state=seed)
    rf_global = {
        sec: {
            'mean_importance': float(perm_rf_global.importances_mean[i]),
            'std_importance': float(perm_rf_global.importances_std[i])
        }
        for i, sec in enumerate(feature_cols)
    }

    rf_per_arch = {}
    for c in unique_clusters:
        y_bin = (y == c).astype(int)
        rf_bin = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=seed).fit(X, y_bin)
        perm_rf_c = permutation_importance(rf_bin, X, y_bin, n_repeats=30, random_state=seed)
        rf_per_arch[str(int(c))] = {
            'cluster_id': int(c),
            'archetype_name': archetype_meta[int(c)]['archetype_name'],
            'subsector_importances': {
                sec: {
                    'mean_importance': float(perm_rf_c.importances_mean[i]),
                    'std_importance': float(perm_rf_c.importances_std[i])
                }
                for i, sec in enumerate(feature_cols)
            }
        }

    payload = {
        'feature_count': len(feature_cols),
        'feature_columns': feature_cols,
        'surrogate_decision_tree': {
            'max_depth': int(selected_depth),
            'min_leaf_samples': int(MIN_CLUSTER_SIZE),
            'global_feature_importance': dt_global,
            'per_archetype_feature_importance': dt_per_arch,
            'zero_importance_subsectors': zero_imp_subsectors,
            'zero_importance_note': (
                f"{len(zero_imp_subsectors)} of {len(feature_cols)} kept sub-sectors received zero permutation "
                f"importance in the pruned max_depth={selected_depth} surrogate tree because a compact orthogonal tree "
                f"separates the 3 archetypes using top discriminating splits only. The Random Forest surrogate comparison "
                f"captures importance across the broader sub-sector feature set."
                if zero_imp_subsectors else
                "All kept sub-sectors participate in the pruned decision tree splits."
            )
        },
        'random_forest_surrogate_comparison': {
            'model': 'RandomForestClassifier(n_estimators=100, max_depth=5)',
            'rf_train_accuracy': rf_train_acc,
            'rf_cv_accuracy_5fold': rf_cv_acc,
            'global_feature_importance': rf_global,
            'per_archetype_feature_importance': rf_per_arch
        }
    }

    save_json_deterministic(payload, 'sector_feature_importance.json')
    return payload


def build_archetype_catalog_diagnostics(
    archetype_meta: Dict[int, Dict[str, Any]],
    catalog_path: str = os.path.join('frontend', 'decarbonization_catalog.json')
) -> Dict[str, Any]:
    """
    Ties each archetype's top elevated sub-sectors (and largest absolute share sub-sector)
    to real verbatim entries in frontend/decarbonization_catalog.json, providing
    plain-language structural diagnostics with explicit non-causal framing.
    """
    with open(catalog_path, 'r', encoding='utf-8') as f:
        catalog = json.load(f)

    diagnostics = {}
    for cid in sorted(archetype_meta.keys()):
        meta = archetype_meta[cid]
        top_elevated = meta['top_elevated_subsectors']
        elev_ratios = meta['elevation_ratios']
        centroid_props = meta['centroid_proportions']
        largest_sec = meta['largest_absolute_share_sector']
        largest_val = float(meta['largest_absolute_share_value'])

        # Collect distinct catalog categories triggered by top elevated sub-sectors + largest share
        linked_entries = []
        seen_keys = set()
        candidate_subsectors = list(top_elevated)
        if largest_sec not in candidate_subsectors:
            candidate_subsectors.append(largest_sec)

        for subsec in candidate_subsectors:
            cat_key = SUBSECTOR_TO_CATALOG_KEY.get(subsec)
            if cat_key and cat_key in catalog and cat_key not in seen_keys:
                seen_keys.add(cat_key)
                entry = catalog[cat_key]
                linked_entries.append({
                    'triggered_by_subsector': subsec,
                    'subsector_centroid_share_pct': float(centroid_props.get(subsec, 0.0) * 100.0),
                    'subsector_elevation_vs_global': float(elev_ratios.get(subsec, 0.0)),
                    'catalog_key': cat_key,
                    'catalog_profile_name': entry['profile_name'],
                    'simple_summary': entry['simple_summary'],
                    'primary_challenge': entry['primary_challenge'],
                    'pathways': entry['pathways']
                })

        elev_desc = ", ".join([
            f"{s} ({centroid_props[s]*100:.2f}% share, {elev_ratios[s]:.2f}x global mean)"
            for s in top_elevated
        ])
        plain_diag = (
            f"Countries in Cluster {cid} ('{meta['archetype_name']}', n={meta['country_count']}) "
            f"show their strongest relative elevation above the 213-country mean in {elev_desc}. "
            f"In absolute tonnage share terms, their largest single emission source averages "
            f"{largest_sec} ({largest_val*100:.2f}% of national emissions). "
            f"Descriptive catalog links highlight relevant decarbonization domains without implying "
            f"that clustering causes emissions outcomes."
        )

        diagnostics[str(cid)] = {
            'cluster_id': int(cid),
            'archetype_name': meta['archetype_name'],
            'country_count': int(meta['country_count']),
            'top_elevated_subsectors': top_elevated,
            'largest_absolute_share_sector': largest_sec,
            'largest_absolute_share_pct': float(largest_val * 100.0),
            'plain_language_diagnostic': plain_diag,
            'policy_framing_note': 'Descriptive structural association derived from EDGAR 2023 centroid composition; not causal policy impact.',
            'linked_catalog_entries': linked_entries
        }

    return diagnostics


def calculate_equivalence_measures(
    merged_df: pd.DataFrame,
    feature_cols: List[str],
    representative_codes: List[str],
    archetype_meta: Dict[int, Dict[str, Any]],
    benchmark_pct: float = 0.05
) -> List[Dict[str, Any]]:
    """Calculates descriptive 5% equivalence cut metrics using 18 sub-sector Gg totals."""
    results = []
    for code in representative_codes:
        rows = merged_df[merged_df['Country_code_A3'] == code]
        if rows.empty:
            continue
        row = rows.iloc[0]
        emissions = {sec: float(row[f"{sec}_emissions"]) for sec in feature_cols}
        shares = {sec: float(row[f"{sec}_share"]) for sec in feature_cols}

        total_emissions = float(sum(emissions.values()))
        dominant_sec = max(emissions, key=emissions.get)
        dominant_baseline = emissions[dominant_sec]
        dominant_share = shares[dominant_sec]

        delta_e = benchmark_pct * total_emissions
        activity_cut = (delta_e / dominant_baseline) if dominant_baseline > 0 else 0.0

        cid = int(row['Cluster'])
        results.append({
            'country_code': code,
            'country_name': str(row['Name']),
            'cluster_id': cid,
            'archetype_name': archetype_meta[cid]['archetype_name'],
            'benchmark_reduction_pct': float(benchmark_pct * 100),
            'country_total_emissions_Gg': total_emissions,
            'dominant_subsector': dominant_sec,
            'dominant_subsector_share_pct': float(dominant_share * 100),
            'dominant_subsector_baseline_emissions_Gg': dominant_baseline,
            'delta_e_target_Gg': float(delta_e),
            'subsector_activity_cut_pct': float(activity_cut * 100)
        })
    return results


def run_xai_pipeline() -> Dict[str, Any]:
    """Executes Step 6 XAI surrogate analysis & catalog diagnostics."""
    print("=" * 85)
    print("STEP 6: POST-HOC XAI, SURROGATE TREE PRUNING & CATALOG DIAGNOSTICS")
    print("=" * 85)

    protocol_sha256 = get_protocol_sha256()
    archetype_meta = load_archetype_metadata('archetype_metadata.json')
    prop_df, merged_df, feature_cols = load_datasets()
    X_props = prop_df[feature_cols].values
    print(f"[1/5] Loaded N={len(prop_df)} countries across {len(feature_cols)} sub-sectors and k={len(archetype_meta)} archetypes.")

    print("\n[2/5] Evaluating depth in [2, 3, 4] via 5-fold CV (1-SE rule) + pruning leaves < 3...")
    tree_res = select_and_validate_surrogate_tree(
        prop_df, feature_cols, candidate_depths=[2, 3, 4],
        min_leaf_samples=MIN_CLUSTER_SIZE, seed=RANDOM_SEED
    )
    dt = tree_res['model']
    for r in tree_res['depth_selection_cv_results']:
        print(f"      depth={r['max_depth']}: CV={r['cv_accuracy_mean']*100:.2f}% +/- {r['cv_accuracy_se']*100:.2f}% (SE), Train={r['train_accuracy']*100:.2f}%, PrunedSplits={r['pruned_splits_on_full']}")
    print(f"      -> Selected max_depth={tree_res['selected_max_depth']} (pruned {tree_res['pruned_splits_count']} small-leaf splits)")
    print(f"      -> tree_train_accuracy  : {tree_res['tree_train_accuracy']*100:.2f}%")
    print(f"      -> tree_cv_accuracy_5fold: {tree_res['tree_cv_accuracy_5fold']['mean']*100:.2f}%")
    print(f"      -> tree_heldout_fidelity : {tree_res['tree_heldout_fidelity']*100:.2f}%")

    print("\n[3/5] Extracting complete leaf rules and verifying 100% single-match coverage...")
    rules = extract_all_leaf_rules(dt, feature_cols, archetype_meta)
    verification = verify_leaf_rules_coverage(rules, X_props, dt, feature_cols, min_leaf_samples=MIN_CLUSTER_SIZE)
    print(f"      Extracted {len(rules)} leaf rules (min leaf size={verification['min_leaf_sample_count']}).")
    for r in rules:
        print(f"      - Leaf {r['leaf_id']}: {r['rule_text']}")
    print(f"      Verification passed: {verification['verification_passed']} (gaps={not verification['zero_unmatched_gaps']}, fidelity={verification['rule_prediction_fidelity_to_tree']*100:.1f}%)")
    if not verification['verification_passed']:
        raise RuntimeError(f"Surrogate tree rule verification failed: {verification}")

    print("\n[4/5] Computing permutation feature importances (Decision Tree & Random Forest comparison)...")
    importance_payload = compute_permutation_importances(
        dt, tree_res['selected_max_depth'], prop_df, feature_cols, archetype_meta, seed=RANDOM_SEED
    )
    print(f"      DT zero-importance sub-sectors: {len(importance_payload['surrogate_decision_tree']['zero_importance_subsectors'])}/{len(feature_cols)}")
    print(f"      RF surrogate Train={importance_payload['random_forest_surrogate_comparison']['rf_train_accuracy']*100:.2f}%, 5-fold CV={importance_payload['random_forest_surrogate_comparison']['rf_cv_accuracy_5fold']*100:.2f}%")

    print("\n[5/5] Linking archetype diagnostics to decarbonization_catalog.json & computing equivalence sample...")
    arch_diagnostics = build_archetype_catalog_diagnostics(archetype_meta)

    # Representative sample spanning all 3 archetypes (Cluster 0, 1, 2)
    rep_codes = ['USA', 'SGP', 'ARE', 'DEU', 'CHN', 'IND', 'BRA', 'ISL', 'AUS', 'KEN']
    available_codes = [c for c in rep_codes if c in merged_df['Country_code_A3'].values]
    equiv_results = calculate_equivalence_measures(merged_df, feature_cols, available_codes, archetype_meta, benchmark_pct=0.05)

    temporal_5yr_summary = {}
    if os.path.exists('validation_report.json'):
        with open('validation_report.json', 'r', encoding='utf-8') as f:
            vrep = json.load(f)
            temporal_5yr_summary = vrep.get('temporal_stability_2019_2023', {})

    xai_payload = {
        'status': 'success',
        'protocol_sha256': protocol_sha256,
        'feature_count': len(feature_cols),
        'selected_surrogate_max_depth': tree_res['selected_max_depth'],
        'depth_selection_rule': tree_res['selection_rule'],
        'depth_selection_cv_results': tree_res['depth_selection_cv_results'],
        'min_leaf_samples_enforced': tree_res['min_leaf_samples_enforced'],
        'pruned_small_leaf_splits_count': tree_res['pruned_splits_count'],
        'tree_train_accuracy': tree_res['tree_train_accuracy'],
        'tree_cv_accuracy_5fold': tree_res['tree_cv_accuracy_5fold'],
        'tree_heldout_fidelity': tree_res['tree_heldout_fidelity'],
        'temporal_stability_2019_2023': temporal_5yr_summary,
        'leaf_rules_count': len(rules),
        'leaf_rules_verification': verification,
        'xai_rules': rules,
        'archetype_catalog_diagnostics': arch_diagnostics,
        'policy_framing_disclaimer': (
            'All surrogate rules, elevated sub-sector diagnostics, catalog links, and equivalence metrics '
            'are strictly descriptive mathematical associations on compositional shares, not causal policy advice.'
        ),
        'feature_importance_summary': importance_payload,
        'representative_equivalence_results': equiv_results
    }

    save_json_deterministic(xai_payload, 'xai_equivalence_results.json')
    print("Saved -> sector_feature_importance.json, xai_equivalence_results.json")
    return xai_payload


if __name__ == '__main__':
    run_xai_pipeline()
