# -*- coding: utf-8 -*-
"""
Automated Integrity Tests for CarbonEmissionArchetypes (K-Means k=2 Clean Edition)
Fails if:
1. Any heavy ML library (sklearn, scipy, shap) is imported by app.py.
2. Any cell of the /api/evaluate_models table differs from model_evaluation_summary.json
   (including DBSCAN grouped 192 + noise 12 = 204).
3. Any of the 204 clustered countries matches 0 or > 1 extracted XAI rules, or rule
   predicted label differs from tree predicted label.
4. Tree training accuracy and 5-year temporal stability are read from the same JSON key.
5. /api/equivalence accepts an all-same-archetype selection (must return HTTP 400) or
   rejects a valid cross-archetype selection spanning both Cluster 0 & Cluster 1 (HTTP 200).
6. Any country's cluster assignment or emissions reconciliation differs from CSV artifacts.
"""

import os
import sys
import ast
import json
import pytest
import pandas as pd

# Add parent directory to path so app can be imported
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import app as flask_app


@pytest.fixture
def client():
    flask_app.app.config['TESTING'] = True
    with flask_app.app.test_client() as client:
        yield client


def test_no_heavy_ml_runtime_imports():
    """Verify app.py does not import scikit-learn, scipy, or shap at runtime or in source AST."""
    prohibited = {'sklearn', 'scipy', 'shap', 'scikit-learn'}
    for mod in prohibited:
        assert mod not in sys.modules, f"Forbidden heavy ML library '{mod}' loaded in runtime memory!"

    with open('app.py', 'r', encoding='utf-8') as f:
        tree = ast.parse(f.read(), filename='app.py')

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_pkg = alias.name.split('.')[0]
                assert root_pkg not in prohibited, f"Forbidden import '{alias.name}' found in app.py!"
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_pkg = node.module.split('.')[0]
                assert root_pkg not in prohibited, f"Forbidden from-import '{node.module}' found in app.py!"


def test_evaluate_models_table_matches_summary_and_dbscan(client):
    """
    Verify EVERY cell of /api/evaluate_models table matches model_evaluation_summary.json,
    and verify DBSCAN grouped (192) + noise (12) = 204.
    """
    res = client.get('/api/evaluate_models')
    assert res.status_code == 200
    data = res.get_json()

    with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
        truth = json.load(f)

    # 1. Winning model
    w_resp = data['winning_config']
    w_truth = truth['winning_model']
    assert w_resp['algorithm'] == w_truth['algorithm']
    assert w_resp['k'] == w_truth['k'] == 2
    assert w_resp['total_grouped'] == w_truth['total_grouped'] == 204
    assert abs(w_resp['silhouette_score'] - w_truth['silhouette_score']) < 1e-6
    assert abs(w_resp['davies_bouldin_index'] - w_truth['davies_bouldin_index']) < 1e-6
    assert abs(w_resp['calinski_harabasz_index'] - w_truth['calinski_harabasz_index']) < 1e-4

    # 2. Every cell of best_configurations table
    resp_rows = {r['Family']: r for r in data['best_configurations']}
    truth_rows = {r['Family']: r for r in truth['best_valid_per_algorithm']}
    assert set(resp_rows.keys()) == set(truth_rows.keys()) == {'K-Means', 'GMM', 'Agglomerative', 'DBSCAN'}

    for fam, t_row in truth_rows.items():
        r_row = resp_rows[fam]
        assert r_row['Algorithm'] == t_row['Algorithm']
        assert r_row['Optimal_Configuration'] == t_row['Optimal_Configuration']
        assert r_row['k'] == t_row['k']
        assert abs(r_row['Silhouette'] - t_row['Silhouette']) < 1e-6
        assert abs(r_row['Davies-Bouldin'] - t_row['Davies-Bouldin']) < 1e-6
        assert abs(r_row['Calinski-Harabasz'] - t_row['Calinski-Harabasz']) < 1e-4
        assert r_row['Cluster_Counts'] == t_row['Cluster_Counts']
        assert abs(r_row['Largest_Cluster_Share'] - t_row['Largest_Cluster_Share']) < 1e-6
        assert r_row['Noise_Count'] == t_row['Noise_Count']
        assert r_row['Average_Rank'] == t_row['Average_Rank']
        assert r_row['Status'] == t_row['Status']

    # 3. DBSCAN sum invariant: 192 grouped + 12 noise = 204
    db = resp_rows['DBSCAN']
    assert 'REJECTED' in db['Status']
    grouped = sum(v for k, v in db['Cluster_Counts'].items() if str(k) != '-1')
    noise = db['Noise_Count']
    assert grouped == 192, f"Expected 192 grouped nations for DBSCAN, got {grouped}"
    assert noise == 12, f"Expected 12 noise nations for DBSCAN, got {noise}"
    assert grouped + noise == 204, f"Expected grouped + noise = 204, got {grouped + noise}"


def test_xai_complete_leaf_coverage_and_fidelity(client):
    """
    Verify that EVERY one of the 204 clustered countries matches strictly 1 XAI leaf rule (no 0 or >1),
    and that rule prediction matches the Decision Tree predicted label.
    """
    from sklearn.tree import DecisionTreeClassifier

    res_data = client.get('/api/data')
    assert res_data.status_code == 200
    countries = res_data.get_json()['countries']
    assert len(countries) == 204

    res_xai = client.get('/api/xai')
    assert res_xai.status_code == 200
    xai_json = res_xai.get_json()
    rules = xai_json['xai_rules']
    assert len(rules) == 6

    # Reconstruct tree predictions directly from proportions & clusters in CSV to compare independently
    prop_df = pd.read_csv('final_clustered_proportions.csv')
    sectors = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings']
    X = prop_df[sectors].values
    y = prop_df['Cluster'].values
    dt = DecisionTreeClassifier(max_depth=3, random_state=42).fit(X, y)
    tree_preds_by_code = {
        row['Country_code_A3']: int(pred)
        for (_, row), pred in zip(prop_df.iterrows(), dt.predict(X))
    }

    for c in countries:
        code = c['country_code']
        props = c['proportions']
        matched_rules = []
        for r in rules:
            raw_conds = r['raw_conditions']
            ok = True
            for cond in raw_conds:
                val = props[cond['feature']]
                if cond['op'] == '<=' and not (val <= cond['threshold']):
                    ok = False
                    break
                elif cond['op'] == '>' and not (val > cond['threshold']):
                    ok = False
                    break
            if ok:
                matched_rules.append(r)

        assert len(matched_rules) == 1, f"Country {code} matched {len(matched_rules)} rules instead of strictly 1!"
        rule_pred = matched_rules[0]['cluster_id']
        tree_pred = tree_preds_by_code[code]
        assert rule_pred == tree_pred, f"Rule pred ({rule_pred}) != Tree pred ({tree_pred}) for {code}!"


def test_xai_distinct_keys_for_accuracy_and_temporal_stability(client):
    """
    Verify tree training accuracy, CV accuracy, held-out fidelity, and 5-year temporal stability
    are served from distinct JSON keys and are NOT conflated.
    """
    res = client.get('/api/xai')
    assert res.status_code == 200
    data = res.get_json()

    assert 'tree_train_accuracy' in data
    assert 'tree_cv_accuracy_5fold' in data
    assert 'tree_heldout_fidelity' in data
    assert 'temporal_stability_2019_2023' in data

    train_acc = data['tree_train_accuracy']
    cv_acc = data['tree_cv_accuracy_5fold']['mean']
    fidelity = data['tree_heldout_fidelity']
    temp_stab = data['temporal_stability_2019_2023']['stability_percentage']

    assert isinstance(train_acc, float)
    assert isinstance(cv_acc, float)
    assert isinstance(fidelity, float)
    assert isinstance(temp_stab, float)

    # Verify they are genuinely distinct numbers (train 1.0 vs temporal 98.53% vs CV 0.961)
    assert abs(train_acc - 1.0) < 1e-4
    assert abs(cv_acc - 0.9609756) < 1e-3
    assert abs(temp_stab - 98.5294) < 1e-2
    assert abs(train_acc * 100.0 - temp_stab) > 1.0


def test_equivalence_diversity_enforcement(client):
    """
    Verify /api/equivalence:
    - REJECTS all-same-archetype selections with HTTP 400 (Cluster 0 only OR Cluster 1 only).
    - ACCEPTS cross-archetype selections spanning BOTH Cluster 0 & Cluster 1 with HTTP 200.
    """
    # 1. All Cluster 0 -> MUST reject with 400
    res_c0_only = client.post('/api/equivalence', json={
        "countries": ["USA", "CHN", "DEU"],
        "reduction_pct": 5.0
    })
    assert res_c0_only.status_code == 400
    assert 'error' in res_c0_only.get_json()

    # 2. All Cluster 1 -> MUST reject with 400
    res_c1_only = client.post('/api/equivalence', json={
        "countries": ["IND", "BRA", "NZL"],
        "reduction_pct": 5.0
    })
    assert res_c1_only.status_code == 400
    assert 'error' in res_c1_only.get_json()

    # 3. Cross-archetype spanning Cluster 0 & Cluster 1 -> MUST accept with 200
    res_valid_1 = client.post('/api/equivalence', json={
        "countries": ["USA", "CHN", "IND"],
        "reduction_pct": 5.0
    })
    assert res_valid_1.status_code == 200
    d1 = res_valid_1.get_json()
    assert d1['status'] == 'success'
    assert d1['distinct_archetypes_represented'] == 2
    assert len(d1['comparison_results']) == 3

    res_valid_2 = client.post('/api/equivalence', json={
        "countries": ["DEU", "ARE", "BRA"],
        "reduction_pct": 5.0
    })
    assert res_valid_2.status_code == 200
    assert res_valid_2.get_json()['status'] == 'success'


def test_country_clusters_and_reconciliation(client):
    """Verify all 204 countries match CSV assignments and reconciled Gg totals have zero unexplained gaps."""
    res = client.get('/api/data')
    assert res.status_code == 200
    countries = res.get_json()['countries']
    assert len(countries) == 204

    df_truth = pd.read_csv('final_clustered_proportions.csv')
    truth_map = {r['Country_code_A3']: r for _, r in df_truth.iterrows()}

    for c in countries:
        code = c['country_code']
        assert code in truth_map
        assert c['cluster_id'] == int(truth_map[code]['Cluster'])
        assert c['archetype_name'] == truth_map[code]['Archetype_Name']

        # Reconciliation invariant: five_sector_total_Gg + excluded_sectors_other_Gg == raw_edgar_total_Gg
        diff = abs((c['five_sector_total_Gg'] + c['excluded_sectors_other_Gg']) - c['raw_edgar_total_Gg'])
        assert diff < 1e-2, f"Reconciliation gap for {code}: {diff}"


def test_static_routes(client):
    """Verify static frontend routes serve cleanly with zero 404s."""
    assert client.get('/').status_code == 200
    assert client.get('/style.css').status_code == 200
    assert client.get('/script.js').status_code == 200
