# -*- coding: utf-8 -*-
"""
Lightweight Artifact Synchronization Script: Macro-Domain Archetype Naming
Module: sync_archetype_names.py

Loads the existing final_clustered_proportions.csv (leaving every country's
Cluster ID, protocol SHA-256, and numeric benchmark/validation metrics completely
untouched), computes human-readable macro-domain archetype names strictly from
the K-Means (k=3) centroids via model_training.derive_archetype_names, and
syncs the new names across all JSON and CSV artifacts.
"""

import json
import os
import pandas as pd
import numpy as np

from config import save_json_deterministic, save_csv_deterministic
from model_training import derive_archetype_names


def main():
    print("=" * 85)
    print("SYNCING MACRO-DOMAIN ARCHETYPE NAMES ACROSS ARTIFACTS (NO RE-CLUSTERING)")
    print("=" * 85)

    with open('feature_selection_report.json', 'r', encoding='utf-8') as f:
        feature_cols = json.load(f)['final_feature_columns']

    clustered_df = pd.read_csv('final_clustered_proportions.csv')
    labels = clustered_df['Cluster'].values.astype(int)

    # 1. Compute new human-readable macro-domain names & metadata
    new_meta = derive_archetype_names(clustered_df, labels, feature_cols)
    id_to_name = {int(k): v['name'] for k, v in new_meta.items()}

    # Print summary per cluster
    for cid_str in sorted(new_meta.keys(), key=lambda x: int(x)):
        m = new_meta[cid_str]
        print(f"\nCluster {cid_str} (n={m['country_count']}): {m['name']}")
        print(f"  Distinguishing sub-sectors: {m['distinguishing_subsectors']['summary']}")
        for dom, sh in m['macro_domain_shares'].items():
            rat = m['macro_elevation_ratios'][dom]
            print(f"    - {dom:18s}: share={sh*100:6.2f}% | ratio={rat:.4f}x")

    # 2. Save archetype_metadata.json
    save_json_deterministic(new_meta, 'archetype_metadata.json')
    print("\n[OK] Updated archetype_metadata.json")

    # 3. Update final_clustered_proportions.csv
    clustered_df['Archetype_Name'] = [id_to_name[int(c)] for c in labels]
    save_csv_deterministic(clustered_df, 'final_clustered_proportions.csv', index=False)
    print("[OK] Updated final_clustered_proportions.csv")

    # 4. Update country_stability.csv
    if os.path.exists('country_stability.csv'):
        stab_df = pd.read_csv('country_stability.csv')
        if 'archetype_name' in stab_df.columns and 'reference_cluster' in stab_df.columns:
            stab_df['archetype_name'] = [id_to_name[int(c)] for c in stab_df['reference_cluster'].values]
            save_csv_deterministic(stab_df, 'country_stability.csv', index=False)
            print("[OK] Updated country_stability.csv")

    # 5. Update pca_coordinates.json
    if os.path.exists('pca_coordinates.json'):
        with open('pca_coordinates.json', 'r', encoding='utf-8') as f:
            pca_data = json.load(f)
        for key in ['pca_2d', 'pca_3d']:
            for pt in pca_data.get(key, {}).get('points', []):
                pt['archetype_name'] = id_to_name[int(pt['cluster_id'])]
        save_json_deterministic(pca_data, 'pca_coordinates.json')
        print("[OK] Updated pca_coordinates.json")

    # 6. Update tsne_coordinates.json
    if os.path.exists('tsne_coordinates.json'):
        with open('tsne_coordinates.json', 'r', encoding='utf-8') as f:
            tsne_data = json.load(f)
        for pt in tsne_data.get('points', []):
            pt['archetype_name'] = id_to_name[int(pt['cluster_id'])]
        save_json_deterministic(tsne_data, 'tsne_coordinates.json')
        print("[OK] Updated tsne_coordinates.json")

    # 7. Update dendrogram_data.json (if cluster labels/names present)
    if os.path.exists('dendrogram_data.json'):
        with open('dendrogram_data.json', 'r', encoding='utf-8') as f:
            dendro = json.load(f)
        changed = False
        if 'archetype_names' in dendro:
            dendro['archetype_names'] = {str(k): v for k, v in id_to_name.items()}
            changed = True
        if changed:
            save_json_deterministic(dendro, 'dendrogram_data.json')
        print("[OK] Checked dendrogram_data.json")

    # 8. Update model_inference_params.json (add archetype_names lookup if helpful, zero numeric changes)
    if os.path.exists('model_inference_params.json'):
        with open('model_inference_params.json', 'r', encoding='utf-8') as f:
            inf_params = json.load(f)
        inf_params['archetype_names'] = {str(k): v for k, v in id_to_name.items()}
        save_json_deterministic(inf_params, 'model_inference_params.json')
        print("[OK] Updated model_inference_params.json")

    # 9. Update model_evaluation_summary.json (sync winning_model archetype_names lookup without touching metrics or protocol_sha256)
    if os.path.exists('model_evaluation_summary.json'):
        with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
            eval_sum = json.load(f)
        if 'winning_model' in eval_sum and isinstance(eval_sum['winning_model'], dict):
            eval_sum['winning_model']['archetype_names'] = {str(k): v for k, v in id_to_name.items()}
        save_json_deterministic(eval_sum, 'model_evaluation_summary.json')
        print("[OK] Updated model_evaluation_summary.json")

    # 10. Update owid_crosscheck_report.json EDGAR row/alignment labels
    if os.path.exists('owid_crosscheck_report.json'):
        with open('owid_crosscheck_report.json', 'r', encoding='utf-8') as f:
            owid = json.load(f)
        cmp = owid.get('cross_compilation_comparison', {})
        for row in cmp.get('hungarian_cluster_alignment', []):
            ec = int(row['edgar_cluster'])
            row['edgar_archetype'] = id_to_name[ec]
        cm = cmp.get('confusion_matrix', {})
        for rlbl in cm.get('row_labels', []):
            ec = int(rlbl['cluster_id'])
            rlbl['archetype_name'] = id_to_name[ec]
        save_json_deterministic(owid, 'owid_crosscheck_report.json')
        print("[OK] Updated owid_crosscheck_report.json")


if __name__ == '__main__':
    main()
