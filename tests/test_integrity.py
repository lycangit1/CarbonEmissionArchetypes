# -*- coding: utf-8 -*-
"""
Automated Integrity Tests for CarbonEmissionArchetypes
Verifies:
1. Strict alignment between /api/evaluate_models metrics and pipeline artifacts.
2. Exact match of 211 country cluster assignments against final_clustered_proportions.csv.
3. Strict backend rejection (HTTP 400) when duplicate archetypes are sent to /api/equivalence.
4. Success (HTTP 200) when 3 distinct archetypes are sent to /api/equivalence.
5. DBSCAN grouped (199) + noise (12) sum to exactly 211 with REJECTED status.
6. Zero runtime imports of heavy ML libraries (scikit-learn, scipy, shap) in app.py.
7. Clean serving of static frontend assets with zero 404s.
"""

import os
import sys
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
    """Verify that app.py does not import scikit-learn, scipy, or shap at runtime."""
    prohibited = ['sklearn', 'scipy', 'shap']
    for module_name in prohibited:
        assert module_name not in sys.modules, f"Forbidden heavy ML library '{module_name}' is loaded in runtime memory!"


def test_evaluate_models_metrics(client):
    """Verify all metrics returned by /api/evaluate_models match model_evaluation_summary.json exactly."""
    res = client.get('/api/evaluate_models')
    assert res.status_code == 200
    data = res.get_json()

    with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
        ground_truth = json.load(f)

    # 1. Winning Model (GMM)
    winner_truth = ground_truth['winning_model']
    winner_resp = data['winning_config']
    assert winner_resp['algorithm'] == winner_truth['algorithm']
    assert winner_resp['k'] == winner_truth['k']
    assert winner_resp['noise_count'] == winner_truth['noise_count']
    assert abs(winner_resp['silhouette_score'] - winner_truth['silhouette_score']) < 1e-4
    assert abs(winner_resp['davies_bouldin_index'] - winner_truth['davies_bouldin_index']) < 1e-4
    assert abs(winner_resp['calinski_harabasz_index'] - winner_truth['calinski_harabasz_index']) < 1e-2

    # 2. Best configurations per algorithm
    configs_by_algo = {c['Algorithm']: c for c in data['best_configurations']}
    assert 'GMM' in configs_by_algo
    assert 'K-Means' in configs_by_algo
    assert 'Agglomerative (Ward)' in configs_by_algo
    assert 'DBSCAN' in configs_by_algo

    # GMM
    gmm = configs_by_algo['GMM']
    assert gmm['Status'] == 'Valid'
    assert gmm['k'] == 3
    assert abs(gmm['Silhouette'] - 0.5739) < 1e-4
    assert abs(gmm['Davies-Bouldin'] - 0.8784) < 1e-4
    assert abs(gmm['Calinski-Harabasz'] - 81.13) < 1e-2

    # K-Means
    kmeans = configs_by_algo['K-Means']
    assert kmeans['k'] == 2
    assert kmeans['Status'] == 'Valid'
    assert abs(kmeans['Silhouette'] - 0.4530) < 1e-4
    assert abs(kmeans['Davies-Bouldin'] - 1.0247) < 1e-4
    assert abs(kmeans['Calinski-Harabasz'] - 90.51) < 1e-2

    # Agglomerative (Ward)
    ward = configs_by_algo['Agglomerative (Ward)']
    assert ward['k'] == 2
    assert ward['Status'] == 'Valid'
    assert abs(ward['Silhouette'] - 0.2954) < 1e-4
    assert abs(ward['Davies-Bouldin'] - 1.1883) < 1e-4
    assert abs(ward['Calinski-Harabasz'] - 84.57) < 1e-2


def test_dbscan_counts_sum_to_211(client):
    """Verify DBSCAN configuration has grouped 199 + noise 12 = 211 and is marked REJECTED."""
    res = client.get('/api/evaluate_models')
    assert res.status_code == 200
    data = res.get_json()

    configs_by_algo = {c['Algorithm']: c for c in data['best_configurations']}
    dbscan = configs_by_algo['DBSCAN']

    assert 'REJECTED' in dbscan['Status']
    grouped = sum(dbscan['Cluster_Counts'].values())
    noise = dbscan['Noise_Count']
    assert grouped == 199, f"Expected 199 grouped nations, got {grouped}"
    assert noise == 12, f"Expected 12 noise nations, got {noise}"
    assert grouped + noise == 211, f"Expected sum of grouped and noise to equal 211, got {grouped + noise}"
    assert dbscan['Cluster_Counts'] == {'0': 196, '1': 3}


def test_country_cluster_assignments(client):
    """Verify all 211 countries returned by /api/data match final_clustered_proportions.csv."""
    res = client.get('/api/data')
    assert res.status_code == 200
    data = res.get_json()
    countries = data['countries']

    assert len(countries) == 211, f"Expected 211 countries, got {len(countries)}"

    df_truth = pd.read_csv('final_clustered_proportions.csv')
    assert len(df_truth) == 211
    truth_map = {row['Country_code_A3']: row for _, row in df_truth.iterrows()}

    for c in countries:
        code = c['country_code']
        assert code in truth_map, f"Country code '{code}' not in final_clustered_proportions.csv"
        truth_row = truth_map[code]
        assert c['cluster_id'] == int(truth_row['Cluster']), (
            f"Cluster mismatch for {code}: API={c['cluster_id']} vs CSV={truth_row['Cluster']}"
        )
        assert c['archetype_name'] == truth_row['Archetype_Name'], (
            f"Archetype name mismatch for {code}: API={c['archetype_name']} vs CSV={truth_row['Archetype_Name']}"
        )


def test_equivalence_duplicate_archetype_rejected(client):
    """Verify /api/equivalence rejects requests where any two countries share an archetype (HTTP 400)."""
    # USA (Cluster 2) and CHN (Cluster 2) share an archetype
    payload_two_same = {
        "countries": ["USA", "CHN", "CRI"],
        "target_reduction_pct": 5
    }
    res = client.post('/api/equivalence', json=payload_two_same)
    assert res.status_code == 400
    data = res.get_json()
    assert 'error' in data
    assert 'distinct archetypes' in data['error'].lower() or 'diversity violation' in data['error'].lower()

    # Three countries from the same archetype
    payload_three_same = {
        "countries": ["USA", "CHN", "IND"],
        "target_reduction_pct": 5
    }
    res2 = client.post('/api/equivalence', json=payload_three_same)
    assert res2.status_code == 400
    data2 = res2.get_json()
    assert 'error' in data2


def test_equivalence_distinct_archetypes_accepted(client):
    """Verify /api/equivalence accepts 3 countries from strictly distinct archetypes (HTTP 200)."""
    # CRI: Cluster 0 (Agriculture-Dominant)
    # ARE: Cluster 1 (Energy & Transport-Intensive)
    # USA: Cluster 2 (Diversified Balanced)
    payload_valid = {
        "countries": ["CRI", "ARE", "USA"],
        "reduction_pct": 5.0
    }
    res = client.post('/api/equivalence', json=payload_valid)
    assert res.status_code == 200
    data = res.get_json()
    assert data['status'] == 'success'
    assert 'comparison_results' in data
    assert len(data['comparison_results']) == 3
    assert 'benchmark_summary' in data
    meta = data['benchmark_summary']
    assert meta['best_performer'] == 'United Arab Emirates'
    assert 'equity_disparity_index' in meta
    assert 'effort_ratio' in meta


def test_static_routes(client):
    """Verify static routes serve HTML, CSS, and JS without 404s."""
    res_index = client.get('/')
    assert res_index.status_code == 200
    assert b'Global Carbon Archetypes' in res_index.data

    res_css = client.get('/style.css')
    assert res_css.status_code == 200
    assert len(res_css.data) > 1000

    res_js = client.get('/script.js')
    assert res_js.status_code == 200
    assert len(res_js.data) > 1000
