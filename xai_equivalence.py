# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Explainable AI (XAI) & Equivalence Analysis
Module: xai_equivalence.py

This module implements:
1. Loading final clustered proportions (final_clustered_proportions.csv) and absolute sector emissions
   (macro_sector_emissions_df.csv).
2. Dynamically loading structural archetype names from 'archetype_metadata.json' (no hardcoded dicts).
3. Retraining an interpretable surrogate DecisionTreeClassifier (max_depth=3) on the 5 sector proportions.
4. Extracting rules from ALL leaves of the tree so every single country matches exactly one rule with zero gaps.
5. Programmatic verification that every country matches exactly 1 rule and that the rule prediction
   strictly equals the tree prediction.
6. Computing under distinct JSON keys:
   - tree_train_accuracy
   - tree_cv_accuracy_5fold
   - tree_heldout_fidelity
   - temporal_stability_2019_2023
7. Computing permutation feature importance per sector per archetype for BOTH:
   - the depth-3 Decision Tree
   - a Random Forest surrogate comparison (RandomForestClassifier).
   Explicitly logging any sector with zero importance due to tree depth constraints.
8. Calculating the PRD Equivalence Measure for diverse representative countries.
9. Exporting comprehensive results to 'xai_equivalence_results.json' and 'sector_feature_importance.json'
   with deterministic 10-decimal precision.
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
    FLOAT_PRECISION,
    MACRO_SECTORS,
    save_json_deterministic,
    save_csv_deterministic,
    round_floats
)


def load_archetype_metadata(meta_path: str = 'archetype_metadata.json') -> Dict[int, str]:
    """Dynamically loads archetype names from Phase B metadata (NO HARDCODING)."""
    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"Missing {meta_path}. Run model_training.py first.")
        
    with open(meta_path, 'r', encoding='utf-8') as f:
        meta = json.load(f)
        
    archetype_names = {int(k): v['archetype_name'] for k, v in meta.items()}
    return archetype_names


def load_datasets(
    clustered_path: str = 'final_clustered_proportions.csv',
    emissions_path: str = 'macro_sector_emissions_df.csv'
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Loads proportions and absolute emissions, merging on country identifiers."""
    if not os.path.exists(clustered_path):
        raise FileNotFoundError(f"Missing {clustered_path}. Run model_training.py first.")
    if not os.path.exists(emissions_path):
        raise FileNotFoundError(f"Missing {emissions_path}. Run data_pipeline.py first.")
        
    prop_df = pd.read_csv(clustered_path)
    emiss_df = pd.read_csv(emissions_path)
    
    # Merge datasets
    merged_df = pd.merge(
        prop_df,
        emiss_df,
        on=['Country_code_A3', 'Name'],
        suffixes=('_share', '_emissions')
    )
    return prop_df, emiss_df, merged_df


def train_and_validate_surrogate_tree(
    prop_df: pd.DataFrame,
    max_depth: int = 3,
    seed: int = RANDOM_SEED
) -> Tuple[DecisionTreeClassifier, float, float, float, float]:
    """
    Trains a surrogate DecisionTreeClassifier to approximate winning cluster boundaries.
    Computes:
    - tree_train_accuracy
    - tree_cv_accuracy_5fold (mean and std)
    - tree_heldout_fidelity (mean agreement with cluster labels across held-out folds)
    """
    X = prop_df[MACRO_SECTORS].values
    y = prop_df['Cluster'].values
    
    dt = DecisionTreeClassifier(max_depth=max_depth, random_state=seed)
    dt.fit(X, y)
    
    train_acc = float(dt.score(X, y))
    
    # 5-fold cross-validation for out-of-fold generalization and held-out fidelity
    kf = KFold(n_splits=5, shuffle=True, random_state=seed)
    heldout_scores = []
    
    for train_idx, val_idx in kf.split(X):
        dt_fold = DecisionTreeClassifier(max_depth=max_depth, random_state=seed)
        dt_fold.fit(X[train_idx], y[train_idx])
        score = dt_fold.score(X[val_idx], y[val_idx])
        heldout_scores.append(score)
        
    cv_mean = float(np.mean(heldout_scores))
    cv_std = float(np.std(heldout_scores))
    heldout_fidelity = cv_mean
    
    return dt, train_acc, cv_mean, cv_std, heldout_fidelity


def extract_all_leaf_rules(
    tree_model: DecisionTreeClassifier,
    feature_names: List[str],
    archetype_names: Dict[int, str]
) -> List[Dict[str, Any]]:
    """
    Traverses the DecisionTree to dynamically extract rules from ALL leaves of the tree.
    Guarantees that leaves form a complete partition of the feature space without gaps.
    """
    tree_ = tree_model.tree_
    feature_name = [
        feature_names[i] if i != _tree.TREE_UNDEFINED else "undefined!"
        for i in tree_.feature
    ]
    
    rules = []
    
    def recurse(node: int, conditions: List[str], raw_conditions: List[Dict[str, Any]]):
        if tree_.feature[node] != _tree.TREE_UNDEFINED:
            name = feature_name[node]
            threshold = tree_.threshold[node]
            # Left branch: feature <= threshold
            recurse(
                tree_.children_left[node],
                conditions + [f"{name} <= {threshold*100:.2f}%"],
                raw_conditions + [{'feature': name, 'op': '<=', 'threshold': float(threshold)}]
            )
            # Right branch: feature > threshold
            recurse(
                tree_.children_right[node],
                conditions + [f"{name} > {threshold*100:.2f}%"],
                raw_conditions + [{'feature': name, 'op': '>', 'threshold': float(threshold)}]
            )
        else:
            # Leaf node
            val = tree_.value[node][0]
            pred_class_idx = int(np.argmax(val))
            cluster_id = int(tree_model.classes_[pred_class_idx])
            n_samples = int(tree_.n_node_samples[node])
            archetype_name = archetype_names.get(cluster_id, f"Cluster {cluster_id}")
            purity = float((np.max(val) / np.sum(val)) * 100.0)
            
            rule_text = "IF " + " AND ".join(conditions) + f" THEN Classify as '{archetype_name}' (Cluster {cluster_id}, purity={purity:.1f}%)"
            rules.append({
                'leaf_id': len(rules),
                'node_id': int(node),
                'cluster_id': cluster_id,
                'archetype_name': archetype_name,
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
    feature_names: List[str]
) -> Dict[str, Any]:
    """
    Programmatically verifies that:
    1. Every country matches exactly 1 rule (zero gaps and zero overlaps).
    2. The rule's predicted label strictly equals the tree's predicted label.
    """
    N = len(X_props)
    tree_preds = tree_model.predict(X_props)
    
    matched_counts = []
    rule_predictions = []
    
    for i in range(N):
        x = X_props[i]
        matched_rules_for_country = []
        for r_idx, r in enumerate(rules):
            match = True
            for cond in r['raw_conditions']:
                f_idx = feature_names.index(cond['feature'])
                f_val = x[f_idx]
                if cond['op'] == '<=' and not (f_val <= cond['threshold']):
                    match = False
                    break
                elif cond['op'] == '>' and not (f_val > cond['threshold']):
                    match = False
                    break
            if match:
                matched_rules_for_country.append(r_idx)
                
        matched_counts.append(len(matched_rules_for_country))
        if len(matched_rules_for_country) == 1:
            rule_predictions.append(rules[matched_rules_for_country[0]]['cluster_id'])
        else:
            rule_predictions.append(-999)
            
    matches_arr = np.array(matched_counts)
    zero_gaps = bool(np.all(matches_arr == 1))
    predictions_match = bool(np.array_equal(rule_predictions, tree_preds))
    
    verification_summary = {
        'total_evaluated_countries': N,
        'min_rules_matched_per_country': int(np.min(matches_arr)),
        'max_rules_matched_per_country': int(np.max(matches_arr)),
        'zero_unmatched_gaps': zero_gaps,
        'strictly_single_leaf_match': zero_gaps,
        'rule_prediction_fidelity_to_tree': float(np.mean(np.array(rule_predictions) == tree_preds)),
        'verification_passed': zero_gaps and predictions_match
    }
    return verification_summary


def compute_permutation_importances(
    dt_model: DecisionTreeClassifier,
    prop_df: pd.DataFrame,
    archetype_names: Dict[int, str],
    seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Computes permutation feature importance per sector per archetype for:
    1. Depth-3 surrogate Decision Tree
    2. Random Forest surrogate (RandomForestClassifier, n_estimators=100, max_depth=5)
    Identifies and documents any sector with zero importance in the depth-3 tree.
    """
    X = prop_df[MACRO_SECTORS].values
    y = prop_df['Cluster'].values
    
    # 1. Depth-3 Decision Tree Permutation Importance
    perm_dt_global = permutation_importance(dt_model, X, y, n_repeats=30, random_state=seed)
    dt_global_importance = {
        sec: {
            'mean_importance': float(perm_dt_global.importances_mean[i]),
            'std_importance': float(perm_dt_global.importances_std[i])
        }
        for i, sec in enumerate(MACRO_SECTORS)
    }
    
    # Identify zero importance sectors in depth-3 tree
    zero_imp_sectors = [
        sec for sec, data in dt_global_importance.items()
        if data['mean_importance'] == 0.0
    ]
    
    # Per-archetype One-vs-Rest for Decision Tree
    unique_clusters = sorted(np.unique(y))
    dt_archetype_importance = {}
    for c in unique_clusters:
        y_binary = (y == c).astype(int)
        dt_bin = DecisionTreeClassifier(max_depth=3, random_state=seed).fit(X, y_binary)
        perm_c = permutation_importance(dt_bin, X, y_binary, n_repeats=30, random_state=seed)
        c_name = archetype_names.get(int(c), f"Cluster {c}")
        dt_archetype_importance[str(int(c))] = {
            'cluster_id': int(c),
            'archetype_name': c_name,
            'sector_importances': {
                sec: {
                    'mean_importance': float(perm_c.importances_mean[i]),
                    'std_importance': float(perm_c.importances_std[i])
                }
                for i, sec in enumerate(MACRO_SECTORS)
            }
        }
        
    # 2. Random Forest Surrogate Model Comparison
    rf = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=seed)
    rf.fit(X, y)
    rf_train_acc = float(rf.score(X, y))
    rf_cv_scores = cross_val_score(rf, X, y, cv=5)
    rf_cv_acc = float(rf_cv_scores.mean())
    
    perm_rf_global = permutation_importance(rf, X, y, n_repeats=30, random_state=seed)
    rf_global_importance = {
        sec: {
            'mean_importance': float(perm_rf_global.importances_mean[i]),
            'std_importance': float(perm_rf_global.importances_std[i])
        }
        for i, sec in enumerate(MACRO_SECTORS)
    }
    
    rf_archetype_importance = {}
    for c in unique_clusters:
        y_binary = (y == c).astype(int)
        rf_bin = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=seed).fit(X, y_binary)
        perm_rf_c = permutation_importance(rf_bin, X, y_binary, n_repeats=30, random_state=seed)
        c_name = archetype_names.get(int(c), f"Cluster {c}")
        rf_archetype_importance[str(int(c))] = {
            'cluster_id': int(c),
            'archetype_name': c_name,
            'sector_importances': {
                sec: {
                    'mean_importance': float(perm_rf_c.importances_mean[i]),
                    'std_importance': float(perm_rf_c.importances_std[i])
                }
                for i, sec in enumerate(MACRO_SECTORS)
            }
        }
        
    payload = {
        'surrogate_decision_tree_max_depth_3': {
            'global_feature_importance': dt_global_importance,
            'per_archetype_feature_importance': dt_archetype_importance,
            'zero_importance_sectors': zero_imp_sectors,
            'zero_importance_note': (
                f"Sectors with zero permutation importance ({zero_imp_sectors}) were not selected for orthogonal splits "
                f"under the max_depth=3 tree capacity constraint. Their non-linear structural variance is captured "
                f"by the unconstrained Random Forest ensemble comparison."
                if zero_imp_sectors else "All 5 macro-sectors participate in decision tree partition boundaries."
            )
        },
        'random_forest_surrogate_comparison': {
            'model': 'RandomForestClassifier(n_estimators=100, max_depth=5)',
            'rf_train_accuracy': rf_train_acc,
            'rf_cv_accuracy_5fold': rf_cv_acc,
            'global_feature_importance': rf_global_importance,
            'per_archetype_feature_importance': rf_archetype_importance
        }
    }
    
    save_json_deterministic(payload, 'sector_feature_importance.json')
    return payload


def calculate_equivalence_measures(
    merged_df: pd.DataFrame,
    representative_codes: List[str],
    archetype_names: Dict[int, str],
    benchmark_pct: float = 0.05
) -> List[Dict[str, Any]]:
    """
    Calculates the exact PRD Equivalence Measure for diverse representative countries:
        Delta E_target = Benchmark % Reduction * Country Total Emissions
        Sector Activity Cut = Delta E_target / Dominant Sector Baseline Emissions
    """
    results = []
    
    for code in representative_codes:
        rows = merged_df[merged_df['Country_code_A3'] == code]
        if rows.empty:
            continue
            
        row = rows.iloc[0]
        emissions = {sec: float(row[f"{sec}_emissions"]) for sec in MACRO_SECTORS}
        shares = {sec: float(row[f"{sec}_share"]) for sec in MACRO_SECTORS}
        
        total_emissions = float(sum(emissions.values()))
        dominant_sec = max(emissions, key=emissions.get)
        dominant_baseline = emissions[dominant_sec]
        dominant_share = shares[dominant_sec]
        
        delta_e = benchmark_pct * total_emissions
        activity_cut = (delta_e / dominant_baseline) if dominant_baseline > 0 else 0.0
        
        cluster_id = int(row['Cluster'])
        arch_name = archetype_names.get(cluster_id, f"Cluster {cluster_id}")
        
        results.append({
            'country_code': code,
            'country_name': str(row['Name']),
            'cluster_id': cluster_id,
            'archetype_name': arch_name,
            'benchmark_reduction_pct': float(benchmark_pct * 100),
            'country_total_emissions_Gg': float(total_emissions),
            'dominant_sector': dominant_sec,
            'dominant_sector_share_pct': float(dominant_share * 100),
            'dominant_sector_baseline_emissions_Gg': float(dominant_baseline),
            'delta_e_target_Gg': float(delta_e),
            'sector_activity_cut_pct': float(activity_cut * 100)
        })
    return results


def run_xai_pipeline():
    """Main execution function for Phase C: XAI & Equivalence."""
    print("="*85)
    print("PHASE C: EXPLAINABLE AI (XAI) & EQUIVALENCE PIPELINE (COMPLETE-LEAF EDITION)")
    print("="*85)
    
    # 1. Load data & dynamic metadata
    print("[1/5] Loading clustered proportions and dynamic archetype metadata...")
    archetype_names = load_archetype_metadata('archetype_metadata.json')
    prop_df, emiss_df, merged_df = load_datasets()
    X_props = prop_df[MACRO_SECTORS].values
    print(f"      Loaded {len(prop_df)} sovereign nations with {len(archetype_names)} structural archetypes.")
    
    # 2. Train surrogate DecisionTree
    print("\n[2/5] Training depth <= 3 surrogate Decision Tree and calculating fidelity...")
    dt, train_acc, cv_mean, cv_std, heldout_fidelity = train_and_validate_surrogate_tree(prop_df, max_depth=3, seed=RANDOM_SEED)
    print(f"      Tree Training Accuracy: {train_acc*100:.2f}%")
    print(f"      Tree 5-Fold Cross-Validated Accuracy: {cv_mean*100:.2f}% (+/- {cv_std*100:.2f}%)")
    print(f"      Tree Held-out Fidelity: {heldout_fidelity*100:.2f}%")
    
    # 3. Extract rules from ALL leaves of the tree
    print("\n[3/5] Extracting classification rules from ALL leaves of the surrogate tree...")
    rules = extract_all_leaf_rules(dt, MACRO_SECTORS, archetype_names)
    print(f"      Extracted {len(rules)} complete leaf rules.")
    for r in rules:
        print(f"      - Leaf {r['leaf_id']}: {r['rule_text']}")
        
    # Programmatic coverage verification
    verification = verify_leaf_rules_coverage(rules, X_props, dt, MACRO_SECTORS)
    print(f"\n      Verification: Zero gaps: {verification['zero_unmatched_gaps']}, Single match: {verification['strictly_single_leaf_match']}, Rule Fidelity: {verification['rule_prediction_fidelity_to_tree']*100:.1f}%")
    if not verification['verification_passed']:
        raise ValueError("Leaf rule coverage verification failed!")
        
    # 4. Permutation Feature Importance & Random Forest comparison
    print("\n[4/5] Computing permutation feature importances (Decision Tree & Random Forest)...")
    importance_payload = compute_permutation_importances(dt, prop_df, archetype_names, seed=RANDOM_SEED)
    zero_imp = importance_payload['surrogate_decision_tree_max_depth_3']['zero_importance_sectors']
    if zero_imp:
        print(f"      Zero importance sectors in depth-3 tree: {zero_imp}")
    print(f"      Random Forest Train Accuracy: {importance_payload['random_forest_surrogate_comparison']['rf_train_accuracy']*100:.2f}%, CV: {importance_payload['random_forest_surrogate_comparison']['rf_cv_accuracy_5fold']*100:.2f}%")
    
    # 5. Equivalence Measures for diverse representative countries
    print("\n[5/5] Calculating PRD Equivalence Measure for representative sovereign nations...")
    rep_codes = ['USA', 'CHN', 'IND', 'DEU', 'BRA', 'ARE', 'CRI', 'NPL', 'ISL', 'SGP']
    available_codes = [c for c in rep_codes if c in merged_df['Country_code_A3'].values]
    equiv_results = calculate_equivalence_measures(merged_df, available_codes, archetype_names, benchmark_pct=0.05)
    for res in equiv_results[:5]:
        print(f"      - {res['country_name']} ({res['country_code']}): Total={res['country_total_emissions_Gg']:.1f} Gg, Dominant={res['dominant_sector']} ({res['dominant_sector_share_pct']:.1f}%), Required Sector Cut={res['sector_activity_cut_pct']:.2f}%")
        
    # Read 5-year temporal stability from model_evaluation_summary.json
    temporal_5yr_summary = {}
    if os.path.exists('model_evaluation_summary.json'):
        with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
            m_sum = json.load(f)
            temporal_5yr_summary = m_sum.get('temporal_5year_stability', {})
            
    # Compile comprehensive XAI equivalence results artifact
    xai_payload = {
        'status': 'success',
        'tree_train_accuracy': train_acc,
        'tree_cv_accuracy_5fold': {
            'mean': cv_mean,
            'std': cv_std
        },
        'tree_heldout_fidelity': heldout_fidelity,
        'temporal_stability_2019_2023': temporal_5yr_summary,
        'leaf_rules_count': len(rules),
        'leaf_rules_verification': verification,
        'xai_rules': rules,
        'feature_importance_summary': importance_payload,
        'representative_equivalence_results': equiv_results
    }
    
    save_json_deterministic(xai_payload, 'xai_equivalence_results.json')
    print("\n[+] XAI and Equivalence execution complete. Exported artifacts with 10-decimal precision:")
    print("    - xai_equivalence_results.json")
    print("    - sector_feature_importance.json")
    print("="*85)
    return xai_payload


if __name__ == '__main__':
    run_xai_pipeline()
