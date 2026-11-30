# -*- coding: utf-8 -*-
"""
Automated Integrity Tests for CarbonEmissionArchetypes (18 Sub-Sectors, K-Means k=3)
Module: tests/test_integrity.py

Fails if:
1. Any metric from /api/evaluate_models or /api/validation differs from
   model_evaluation_summary.json / validation_report.json.
2. Any country label from /api/data differs from final_clustered_proportions.csv
   (or reconciliation has unexplained gaps).
3. Extracted XAI rules fail to cover all 213 countries exactly once, or
   rule prediction != pruned tree prediction.
4. tree_train_accuracy, tree_cv_accuracy_5fold, tree_heldout_fidelity, and
   temporal_stability_2019_2023 share a source key.
5. Current SHA-256 hash of protocol.json differs from the recorded hash
   (527f4428e2dc97be3a40e57254de1cd96c5712d7392dde27908879308754c778)
   in model_evaluation_summary.json.
6. POST /api/equivalence accepts two countries from the same archetype.
7. POST /api/nearest_archetype fails on a valid 18-subsector payload.
8. app.py imports sklearn, scipy, or shap.
"""

import os
import sys
import ast
import json
import hashlib
import pytest
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import app as flask_app


RECORDED_PROTOCOL_SHA256 = '527f4428e2dc97be3a40e57254de1cd96c5712d7392dde27908879308754c778'


@pytest.fixture
def client():
    flask_app.app.config['TESTING'] = True
    with flask_app.app.test_client() as test_client:
        yield test_client


def test_no_heavy_ml_imports_in_app():
    """Verify app.py never imports sklearn, scipy, or shap at runtime or in AST."""
    prohibited = {'sklearn', 'scikit-learn', 'scipy', 'shap'}
    for mod in list(sys.modules.keys()):
        root = mod.split('.')[0]
        assert root not in prohibited, f"Forbidden library '{mod}' loaded when importing app.py!"

    with open('app.py', 'r', encoding='utf-8') as f:
        tree = ast.parse(f.read(), filename='app.py')

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split('.')[0] not in prohibited, f"Forbidden import '{alias.name}' in app.py!"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split('.')[0] not in prohibited, f"Forbidden from-import '{node.module}' in app.py!"


def test_protocol_sha256_integrity():
    """Verify live protocol.json SHA-256 matches model_evaluation_summary.json and frozen hash."""
    with open('protocol.json', 'rb') as f:
        live_hash = hashlib.sha256(f.read()).hexdigest()

    with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
        summary = json.load(f)
    with open('validation_report.json', 'r', encoding='utf-8') as f:
        val_rep = json.load(f)

    assert live_hash == RECORDED_PROTOCOL_SHA256
    assert summary['protocol_sha256'] == live_hash
    assert val_rep['protocol_sha256'] == live_hash


def test_evaluate_models_and_validation_match_artifacts(client):
    """
    Verify /api/evaluate_models and /api/validation strictly match
    model_evaluation_summary.json and validation_report.json across every field.
    """
    with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
        truth_eval = json.load(f)
    with open('validation_report.json', 'r', encoding='utf-8') as f:
        truth_val = json.load(f)

    res_eval = client.get('/api/evaluate_models')
    assert res_eval.status_code == 200
    eval_data = res_eval.get_json()

    # Winning model checks
    w_resp = eval_data['winning_model']
    w_truth = truth_eval['winning_model']
    assert w_resp['algorithm'] == w_truth['algorithm'] == 'K-Means'
    assert w_resp['k'] == w_truth['k'] == 3
    assert w_resp['total_grouped'] == w_truth['total_grouped'] == 213
    assert abs(w_resp['silhouette_score'] - w_truth['silhouette_score']) < 1e-8
    assert abs(w_resp['davies_bouldin_index'] - w_truth['davies_bouldin_index']) < 1e-8
    assert abs(w_resp['calinski_harabasz_index'] - w_truth['calinski_harabasz_index']) < 1e-6
    assert abs(w_resp['gap_statistic'] - w_truth['gap_statistic']) < 1e-8
    assert abs(w_resp['bootstrap_ari_mean'] - w_truth['bootstrap_ari_mean']) < 1e-8
    assert abs(w_resp['bootstrap_ari_p5'] - w_truth['bootstrap_ari_p5']) < 1e-8

    # Best valid per algorithm + DBSCAN rejected checks
    resp_rows = {r['Family']: r for r in eval_data['best_valid_per_algorithm']}
    truth_rows = {r['Family']: r for r in truth_eval['best_valid_per_algorithm']}
    assert set(resp_rows.keys()) == set(truth_rows.keys()) == {'K-Means', 'GMM', 'Agglomerative', 'DBSCAN'}

    for fam, t_row in truth_rows.items():
        r_row = resp_rows[fam]
        assert r_row['Algorithm'] == t_row['Algorithm']
        assert r_row['Config'] == t_row['Config']
        assert r_row['k'] == t_row['k']
        assert abs(r_row['Silhouette'] - t_row['Silhouette']) < 1e-8
        assert abs(r_row['Davies-Bouldin'] - t_row['Davies-Bouldin']) < 1e-8
        assert abs(r_row['Calinski-Harabasz'] - t_row['Calinski-Harabasz']) < 1e-6
        assert abs(r_row['Gap'] - t_row['Gap']) < 1e-8
        assert abs(r_row['Bootstrap_ARI_mean'] - t_row['Bootstrap_ARI_mean']) < 1e-8
        assert r_row['Cluster_Counts'] == t_row['Cluster_Counts']
        assert r_row['Noise_Count'] == t_row['Noise_Count']
        assert r_row['Global_Rank'] == t_row['Global_Rank']
        assert r_row['Status'] == t_row['Status']

    db = resp_rows['DBSCAN']
    assert 'REJECTED' in db['Status']
    grouped = sum(v for k, v in db['Cluster_Counts'].items() if str(k) != '-1')
    assert grouped + db['Noise_Count'] == 213

    # /api/validation strict equality with validation_report.json
    res_val = client.get('/api/validation')
    assert res_val.status_code == 200
    val_api = res_val.get_json()['validation_report']
    assert val_api == truth_val


def test_data_labels_and_reconciliation_match_csv(client):
    """Verify every country cluster label in /api/data matches final_clustered_proportions.csv and reconciles."""
    res = client.get('/api/data')
    assert res.status_code == 200
    payload = res.get_json()
    countries = payload['countries']
    assert payload['count'] == len(countries) == 213
    assert payload['feature_count'] == 18

    df_truth = pd.read_csv('final_clustered_proportions.csv')
    assert len(df_truth) == 213
    truth_map = {r['Country_code_A3']: r for _, r in df_truth.iterrows()}

    for c in countries:
        code = c['country_code']
        assert code in truth_map
        assert c['cluster_id'] == int(truth_map[code]['Cluster'])
        assert c['archetype_name'] == truth_map[code]['Archetype_Name']

        diff = abs((c['total_emissions_Gg'] + c['excluded_sectors_other_Gg']) - c['raw_edgar_total_Gg'])
        assert diff < 1e-2, f"Unexplained reconciliation gap for {code}: {diff}"


def test_xai_complete_coverage_and_pruned_tree_fidelity(client):
    """
    Verify extracted XAI leaf rules cover all 213 countries strictly once,
    every leaf has >= 3 samples, and every rule prediction equals the pruned Decision Tree prediction.
    """
    from xai_equivalence import select_and_validate_surrogate_tree, load_datasets
    from config import RANDOM_SEED, MIN_CLUSTER_SIZE

    res_data = client.get('/api/data')
    assert res_data.status_code == 200
    countries = res_data.get_json()['countries']
    assert len(countries) == 213

    res_xai = client.get('/api/xai')
    assert res_xai.status_code == 200
    xai_json = res_xai.get_json()
    rules = xai_json['xai_rules']
    assert len(rules) == xai_json['leaf_rules_count'] == 5

    for r in rules:
        assert r['sample_count'] >= MIN_CLUSTER_SIZE

    prop_df, _, feature_cols = load_datasets()
    tree_res = select_and_validate_surrogate_tree(
        prop_df, feature_cols, candidate_depths=[2, 3, 4],
        min_leaf_samples=MIN_CLUSTER_SIZE, seed=RANDOM_SEED
    )
    pruned_dt = tree_res['model']
    X = prop_df[feature_cols].values
    tree_preds_by_code = {
        row['Country_code_A3']: int(pred)
        for (_, row), pred in zip(prop_df.iterrows(), pruned_dt.predict(X))
    }

    for c in countries:
        code = c['country_code']
        shares = c['sectors']
        matched = []
        for r in rules:
            ok = True
            for cond in r['raw_conditions']:
                val = shares[cond['feature']]
                if cond['op'] == '<=' and not (val <= cond['threshold']):
                    ok = False
                    break
                if cond['op'] == '>' and not (val > cond['threshold']):
                    ok = False
                    break
            if ok:
                matched.append(r)

        assert len(matched) == 1, f"Country {code} matched {len(matched)} XAI rules instead of strictly 1!"
        assert matched[0]['cluster_id'] == tree_preds_by_code[code], (
            f"Rule prediction ({matched[0]['cluster_id']}) != pruned tree prediction ({tree_preds_by_code[code]}) for {code}!"
        )


def test_xai_distinct_keys_no_shared_source(client):
    """
    Verify tree_train_accuracy, tree_cv_accuracy_5fold, tree_heldout_fidelity,
    and temporal_stability_2019_2023 occupy distinct keys in xai_equivalence_results.json and /api/xai.
    """
    res = client.get('/api/xai')
    assert res.status_code == 200
    data = res.get_json()

    required_keys = [
        'tree_train_accuracy',
        'tree_cv_accuracy_5fold',
        'tree_heldout_fidelity',
        'temporal_stability_2019_2023'
    ]
    for k in required_keys:
        assert k in data

    # Check app.py AST get_xai reads from 4 separate key lookups
    with open('app.py', 'r', encoding='utf-8') as f:
        app_src = f.read()
    tree = ast.parse(app_src)
    get_xai_fn = next(
        n for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == 'get_xai'
    )
    get_xai_src = ast.get_source_segment(app_src, get_xai_fn)
    for k in required_keys:
        assert f"xai_res.get('{k}')" in get_xai_src, f"Key '{k}' must be read distinctly in get_xai()"

    assert abs(data['tree_train_accuracy'] - data['tree_cv_accuracy_5fold']['mean']) > 0.05
    assert abs(data['tree_train_accuracy'] * 100.0 - data['temporal_stability_2019_2023']['stability_percentage']) > 5.0


def test_equivalence_strict_3_archetype_enforcement(client):
    """
    Verify /api/equivalence:
    - REJECTS any triad containing two countries from the same cluster (HTTP 400).
    - REJECTS fewer than 3 countries (HTTP 400).
    - ACCEPTS valid 3-archetype triads spanning Clusters 0, 1, 2 (HTTP 200).
    """
    # Collision inside Cluster 1 (USA & CHN both Cluster 1)
    r_dup_c1 = client.post('/api/equivalence', json={'countries': ['USA', 'CHN', 'AFG'], 'reduction_pct': 5.0})
    assert r_dup_c1.status_code == 400
    assert 'error' in r_dup_c1.get_json()

    # Collision inside Cluster 0 (ABW & BHS both Cluster 0)
    r_dup_c0 = client.post('/api/equivalence', json={'countries': ['ABW', 'BHS', 'KEN'], 'reduction_pct': 5.0})
    assert r_dup_c0.status_code == 400

    # Collision inside Cluster 2 (AFG & KEN both Cluster 2)
    r_dup_c2 = client.post('/api/equivalence', json={'countries': ['AFG', 'KEN', 'USA'], 'reduction_pct': 5.0})
    assert r_dup_c2.status_code == 400

    # Too few countries
    r_two = client.post('/api/equivalence', json={'countries': ['ABW', 'USA'], 'reduction_pct': 5.0})
    assert r_two.status_code == 400

    # Valid triads spanning Cluster 0, 1, 2
    for triad in [['ABW', 'USA', 'AFG'], ['CYP', 'CHN', 'VNM']]:
        r_ok = client.post('/api/equivalence', json={'countries': triad, 'reduction_pct': 5.0})
        assert r_ok.status_code == 200
        body = r_ok.get_json()
        assert body['status'] == 'success'
        assert body['benchmark_summary']['distinct_archetypes_represented'] == 3
        assert len(body['comparison_results']) == 3


def test_nearest_archetype_18_subsector_inference(client):
    """
    Verify POST /api/nearest_archetype succeeds on valid 18-subsector dict & list payloads,
    matches K-Means (k=3) assignments across all 213 countries, and rejects legacy 5-sector inputs.
    """
    with open('feature_selection_report.json', 'r', encoding='utf-8') as f:
        feat_cols = json.load(f)['final_feature_columns']
    assert len(feat_cols) == 18

    raw_df = pd.read_csv('raw_proportions_df.csv')
    clustered_df = pd.read_csv('final_clustered_proportions.csv')

    for idx, row in raw_df.iterrows():
        payload_dict = {c: float(row[c]) for c in feat_cols}
        res = client.post('/api/nearest_archetype', json={'subsectors': payload_dict})
        assert res.status_code == 200
        body = res.get_json()
        assert body['cluster_id'] == int(clustered_df.loc[idx, 'Cluster'])
        prob_sum = sum(p['probability'] for p in body['top3_gmm_probabilities'])
        assert abs(prob_sum - 1.0) < 1e-4

    # 18-element list payload check
    first_vec = [float(raw_df.iloc[0][c]) for c in feat_cols]
    res_list = client.post('/api/nearest_archetype', json={'sectors': first_vec})
    assert res_list.status_code == 200
    assert res_list.get_json()['cluster_id'] == int(clustered_df.iloc[0]['Cluster'])

    # Reject legacy 5-sector list cleanly
    res_bad = client.post('/api/nearest_archetype', json={'sectors': [0.2, 0.2, 0.2, 0.2, 0.2]})
    assert res_bad.status_code == 400


def test_static_and_new_routes(client):
    """Verify static frontend assets and new Step 1-7 API endpoints return HTTP 200."""
    for route in [
        '/', '/style.css', '/script.js', '/decarbonization_catalog.json',
        '/api/health', '/api/protocol', '/api/feature_selection',
        '/api/curves', '/api/benchmark_runs', '/api/reconciliation',
        '/api/owid_crosscheck', '/api/excluded_entities',
        '/api/pca', '/api/tsne', '/api/dendrogram', '/api/stability', '/api/provenance'
    ]:
        assert client.get(route).status_code == 200, f"Route {route} failed!"
