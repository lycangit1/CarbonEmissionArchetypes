"""
Global Carbon Emission Archetypes - Explainable AI (XAI) & Equivalence Analysis
Module: xai_equivalence.py

This module implements:
1. Loading final clustered proportions (final_clustered_proportions.csv) and absolute sector emissions
   (macro_sector_emissions_df.csv).
2. Dynamically loading structural archetype names from 'archetype_metadata.json' (no hardcoded dicts).
3. Retraining an interpretable surrogate DecisionTreeClassifier (max_depth=3) on the 5 sector proportions.
4. Computing and logging both training accuracy and 5-fold cross-validated accuracy.
5. Computing permutation feature importance per sector globally and per archetype.
   Saved to 'sector_feature_importance.json'.
6. Dynamically extracting plain-English bounding-box classification rules with exact data-driven thresholds
   (no hand-typed percentages).
7. Calculating the PRD Equivalence Measure for diverse representative countries:
   - Delta E_target = Benchmark % Reduction * Country Total Emissions
   - Sector Activity Cut = Delta E_target / Dominant Sector Baseline Emissions
8. Exporting comprehensive results to 'xai_equivalence_results.json' for dashboard consumption.
"""

import os
import json
from typing import Dict, List, Tuple, Any
import numpy as np
import pandas as pd

from sklearn.tree import DecisionTreeClassifier, _tree
from sklearn.model_selection import cross_val_score
from sklearn.inspection import permutation_importance


MACRO_SECTORS = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings']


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
    max_depth: int = 3
) -> Tuple[DecisionTreeClassifier, float, float, float]:
    """
    Trains a surrogate DecisionTreeClassifier to approximate winning cluster boundaries.
    Computes both training accuracy and 5-fold cross-validated accuracy.
    """
    X = prop_df[MACRO_SECTORS].values
    y = prop_df['Cluster'].values
    
    dt = DecisionTreeClassifier(max_depth=max_depth, random_state=42)
    dt.fit(X, y)
    
    train_acc = float(dt.score(X, y))
    
    # 5-fold cross-validation
    cv_scores = cross_val_score(DecisionTreeClassifier(max_depth=max_depth, random_state=42), X, y, cv=5)
    cv_mean = float(cv_scores.mean())
    cv_std = float(cv_scores.std())
    
    return dt, train_acc, cv_mean, cv_std


def compute_permutation_importances(
    dt_model: DecisionTreeClassifier,
    prop_df: pd.DataFrame,
    archetype_names: Dict[int, str]
) -> Dict[str, Any]:
    """
    Computes permutation feature importance globally across the multi-class surrogate tree
    as well as per archetype using one-vs-rest binary surrogate trees.
    """
    X = prop_df[MACRO_SECTORS].values
    y = prop_df['Cluster'].values
    
    # Global multi-class permutation importance
    perm_global = permutation_importance(dt_model, X, y, n_repeats=30, random_state=42)
    global_importance = {
        sec: {
            'mean_importance': float(round(perm_global.importances_mean[i], 4)),
            'std_importance': float(round(perm_global.importances_std[i], 4))
        }
        for i, sec in enumerate(MACRO_SECTORS)
    }
    
    # Per-archetype One-vs-Rest permutation importance
    archetype_importance = {}
    unique_clusters = sorted(np.unique(y))
    
    for c in unique_clusters:
        y_binary = (y == c).astype(int)
        dt_bin = DecisionTreeClassifier(max_depth=3, random_state=42).fit(X, y_binary)
        perm_c = permutation_importance(dt_bin, X, y_binary, n_repeats=30, random_state=42)
        c_name = archetype_names.get(int(c), f"Cluster {c}")
        archetype_importance[str(int(c))] = {
            'cluster_id': int(c),
            'archetype_name': c_name,
            'sector_importances': {
                sec: {
                    'mean_importance': float(round(perm_c.importances_mean[i], 4)),
                    'std_importance': float(round(perm_c.importances_std[i], 4))
                }
                for i, sec in enumerate(MACRO_SECTORS)
            }
        }
        
    payload = {
        'global_feature_importance': global_importance,
        'per_archetype_feature_importance': archetype_importance
    }
    
    with open('sector_feature_importance.json', 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=4)
        
    return payload


def extract_dynamic_english_rules(
    tree_model: DecisionTreeClassifier,
    feature_names: List[str],
    archetype_names: Dict[int, str]
) -> List[Dict[str, Any]]:
    """
    Traverses the DecisionTree to dynamically extract human-readable bounding-box rules.
    Derives all thresholds directly from the tree structure (no hand-typed percentages).
    """
    tree_ = tree_model.tree_
    feature_name = [
        feature_names[i] if i != _tree.TREE_UNDEFINED else "undefined!"
        for i in tree_.feature
    ]
    
    rules = []
    
    def recurse(node: int, conditions: List[str]):
        if tree_.feature[node] != _tree.TREE_UNDEFINED:
            name = feature_name[node]
            threshold = tree_.threshold[node]
            # Left branch: feature <= threshold
            recurse(tree_.children_left[node], conditions + [f"{name} <= {threshold*100:.2f}%"])
            # Right branch: feature > threshold
            recurse(tree_.children_right[node], conditions + [f"{name} > {threshold*100:.2f}%"])
        else:
            # Leaf node
            val = tree_.value[node][0]
            pred_class_idx = int(np.argmax(val))
            cluster_id = int(tree_model.classes_[pred_class_idx])
            n_samples = int(tree_.n_node_samples[node])
            archetype_name = archetype_names.get(cluster_id, f"Cluster {cluster_id}")
            purity = float(round((np.max(val) / np.sum(val)) * 100.0, 2))
            
            rule_text = "IF " + " AND ".join(conditions) + f" THEN Classify as '{archetype_name}' (Cluster {cluster_id}, purity={purity}%)"
            rules.append({
                'cluster_id': cluster_id,
                'archetype_name': archetype_name,
                'sample_count': n_samples,
                'purity_percentage': purity,
                'conditions': conditions,
                'rule_text': rule_text
            })
            
    recurse(0, [])
    return rules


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
            'country_total_emissions_Gg': float(round(total_emissions, 2)),
            'dominant_sector': dominant_sec,
            'dominant_sector_share_pct': float(round(dominant_share * 100, 2)),
            'dominant_sector_baseline_emissions_Gg': float(round(dominant_baseline, 2)),
            'delta_e_target_Gg': float(round(delta_e, 2)),
            'sector_activity_cut_pct': float(round(activity_cut * 100, 2))
        })
        
    return results


def run_xai_pipeline(output_json_path: str = 'xai_equivalence_results.json') -> Dict[str, Any]:
    """Executes the full Phase C XAI alignment and rule extraction pipeline."""
    print("="*90)
    print("PHASE C: EXPLAINABLE AI (XAI) ALIGNMENT & EQUIVALENCE ANALYSIS")
    print("="*90)
    
    # 1. Load dynamic archetype names
    print("[1/5] Loading dynamic archetype metadata from Phase B...")
    archetype_names = load_archetype_metadata('archetype_metadata.json')
    print("      Loaded archetypes:")
    for cid, name in archetype_names.items():
        print(f"        - Cluster {cid}: '{name}'")
        
    # 2. Load clustered dataset
    print("\n[2/5] Loading clustered proportions and absolute emissions...")
    prop_df, emiss_df, merged_df = load_datasets()
    print(f"      Total countries loaded: {len(prop_df)}")
    
    # 3. Train and validate surrogate Decision Tree (depth <= 3)
    print("\n[3/5] Retraining surrogate DecisionTreeClassifier (max_depth=3)...")
    tree_model, train_acc, cv_mean, cv_std = train_and_validate_surrogate_tree(prop_df, max_depth=3)
    print(f"      Surrogate Tree Training Accuracy: {train_acc*100:.2f}%")
    print(f"      5-Fold Cross-Validated Accuracy: {cv_mean*100:.2f}% (+/- {cv_std*100:.2f}%)")
    
    # 4. Feature importance (Permutation)
    print("\n[4/5] Computing permutation feature importances (global and per archetype)...")
    importance_payload = compute_permutation_importances(tree_model, prop_df, archetype_names)
    print("      Global Permutation Feature Importance:")
    for sec, val in importance_payload['global_feature_importance'].items():
        print(f"        - {sec}: {val['mean_importance']:.4f} (+/- {val['std_importance']:.4f})")
    print("      Exported feature importances to 'sector_feature_importance.json'.")
    
    # 5. Extract plain-English rules with dynamic thresholds
    print("\n[5/5] Extracting dynamic rule thresholds from surrogate tree...")
    rules = extract_dynamic_english_rules(tree_model, MACRO_SECTORS, archetype_names)
    print(f"      Extracted {len(rules)} distinct classification rules:")
    for i, r in enumerate(rules, 1):
        print(f"        Rule {i:02d} (n={r['sample_count']:3d}, purity={r['purity_percentage']:.1f}%):")
        print(f"          {r['rule_text']}")
        
    # 6. Equivalence calculations for diverse representative economies
    # Pick diverse countries representing different clusters and geographic profiles
    representative_codes = ['USA', 'ARE', 'CRI', 'NPL', 'BHR', 'IND', 'DEU', 'ISL']
    equivalence_calcs = calculate_equivalence_measures(merged_df, representative_codes, archetype_names, benchmark_pct=0.05)
    
    # Export full payload
    full_payload = {
        'surrogate_tree_metrics': {
            'max_depth': 3,
            'train_accuracy': float(round(train_acc * 100, 2)),
            'cv_5fold_mean_accuracy': float(round(cv_mean * 100, 2)),
            'cv_5fold_std': float(round(cv_std * 100, 2))
        },
        'archetype_names': {str(k): v for k, v in archetype_names.items()},
        'features': MACRO_SECTORS,
        'global_feature_importance': importance_payload['global_feature_importance'],
        'per_archetype_feature_importance': importance_payload['per_archetype_feature_importance'],
        'xai_rules': rules,
        'equivalence_calculations': equivalence_calcs
    }
    
    with open(output_json_path, 'w', encoding='utf-8') as f:
        json.dump(full_payload, f, indent=4)
    print(f"\n[+] Full XAI and Equivalence results successfully saved to '{output_json_path}'.")
    
    return full_payload


if __name__ == '__main__':
    xai_results = run_xai_pipeline()
    print("\n" + "="*95)
    print("PHASE C EQUIVALENCE MEASURE OUTPUT (5.0% BENCHMARK REDUCTION)")
    print("="*95)
    eq_df = pd.DataFrame(xai_results['equivalence_calculations'])
    display_cols = [
        'country_code', 'country_name', 'archetype_name',
        'dominant_sector', 'dominant_sector_share_pct',
        'country_total_emissions_Gg', 'delta_e_target_Gg',
        'sector_activity_cut_pct'
    ]
    print(eq_df[display_cols].to_string(index=False))
    print("="*95)
