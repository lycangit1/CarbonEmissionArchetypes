# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Flask Backend Server (Step 8 Upgrade)
Module: app.py

Constraints Enforced:
- Zero heavy ML imports (NO scikit-learn, NO scipy, NO shap).
- Single source of truth: serves strictly from precomputed Step 1-7 JSON/CSV artifacts.
- Pure-NumPy inference for /api/nearest_archetype using model_inference_params.json
  (CLR centroids + diagonal GMM soft membership probabilities + surrogate leaf rule).
- Strict 3-distinct-archetype enforcement in /api/equivalence (no two countries from
  the same K-Means k=3 cluster; descriptive non-causal framing).
- Native CORS fallback preserved for seamless deployment without optional flask_cors.
"""

import os
import json
import math
from typing import Dict, Any, List, Optional
import numpy as np
import pandas as pd
from flask import Flask, request, jsonify, send_from_directory

try:
    from flask_cors import CORS
    HAS_FLASK_CORS = True
except ImportError:
    HAS_FLASK_CORS = False


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(BASE_DIR, 'frontend')

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path='')
if HAS_FLASK_CORS:
    CORS(app)


@app.after_request
def add_cors_headers(response):
    """Native CORS fallback headers ensuring API interoperability even without flask_cors."""
    response.headers.setdefault('Access-Control-Allow-Origin', '*')
    response.headers.setdefault('Access-Control-Allow-Headers', 'Content-Type,Authorization')
    response.headers.setdefault('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
    return response


def _path(filename: str) -> str:
    return os.path.join(BASE_DIR, filename)


def load_json_safe(filename: str, default: Any = None) -> Any:
    fpath = _path(filename)
    if not os.path.exists(fpath):
        return default
    with open(fpath, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_csv_safe(filename: str) -> Optional[pd.DataFrame]:
    fpath = _path(filename)
    if not os.path.exists(fpath):
        return None
    return pd.read_csv(fpath)


def df_records_clean(df: Optional[pd.DataFrame]) -> List[Dict[str, Any]]:
    if df is None or df.empty:
        return []
    clean_df = df.where(pd.notnull(df), None)
    records = clean_df.to_dict(orient='records')
    for rec in records:
        for k, v in list(rec.items()):
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                rec[k] = None
    return records


def load_all_artifacts() -> Dict[str, Any]:
    """Loads all Step 1-7 JSON and CSV artifacts into memory."""
    cache: Dict[str, Any] = {}

    cache['protocol'] = load_json_safe('protocol.json', {})
    cache['feature_selection_report'] = load_json_safe('feature_selection_report.json', {})
    cache['edgar_provenance_metadata'] = load_json_safe('edgar_provenance_metadata.json', {})
    cache['pipeline_execution_summary'] = load_json_safe('pipeline_execution_summary.json', {})
    cache['pipeline_config'] = load_json_safe('pipeline_config.json', {})
    cache['model_evaluation_summary'] = load_json_safe('model_evaluation_summary.json', {})
    cache['model_inference_params'] = load_json_safe('model_inference_params.json', {})
    cache['archetype_metadata'] = load_json_safe('archetype_metadata.json', {})
    cache['validation_report'] = load_json_safe('validation_report.json', {})
    cache['owid_crosscheck_report'] = load_json_safe('owid_crosscheck_report.json', None)
    cache['pca_coordinates'] = load_json_safe('pca_coordinates.json', {})
    cache['tsne_coordinates'] = load_json_safe('tsne_coordinates.json', {})
    cache['dendrogram_data'] = load_json_safe('dendrogram_data.json', {})
    cache['curve_data'] = load_json_safe('curve_data.json', {})
    cache['sector_feature_importance'] = load_json_safe('sector_feature_importance.json', {})
    cache['xai_equivalence_results'] = load_json_safe('xai_equivalence_results.json', {})

    catalog_path = os.path.join(FRONTEND_DIR, 'decarbonization_catalog.json')
    if os.path.exists(catalog_path):
        with open(catalog_path, 'r', encoding='utf-8') as f:
            cache['catalog'] = json.load(f)
    else:
        cache['catalog'] = load_json_safe('decarbonization_catalog.json', {})

    cache['clustered_df'] = load_csv_safe('final_clustered_proportions.csv')
    cache['emissions_df'] = load_csv_safe('subsector_emissions_all_candidates_df.csv')
    cache['reconciliation_df'] = load_csv_safe('emissions_reconciliation.csv')
    cache['country_stability_df'] = load_csv_safe('country_stability.csv')
    cache['temporal_changed_df'] = load_csv_safe('cluster_stability_2023_vs_2019_2023.csv')
    cache['excluded_entities_df'] = load_csv_safe('excluded_entities.csv')
    cache['excluded_aggregates_df'] = load_csv_safe('excluded_aggregates.csv')
    cache['benchmark_runs_df'] = load_csv_safe('clustering_benchmark_all_runs.csv')

    # Pre-index countries table for O(1) lookups
    feature_cols = cache['model_inference_params'].get(
        'feature_columns',
        cache['feature_selection_report'].get('final_feature_columns', [])
    )
    cache['feature_columns'] = feature_cols

    countries_records: List[Dict[str, Any]] = []
    countries_by_code: Dict[str, Dict[str, Any]] = {}

    clustered = cache['clustered_df']
    emiss = cache['emissions_df']
    recon = cache['reconciliation_df']

    if clustered is not None and not clustered.empty:
        emiss_lookup = {}
        if emiss is not None and not emiss.empty:
            for _, erow in emiss.iterrows():
                emiss_lookup[str(erow['Country_code_A3']).upper()] = erow

        recon_lookup = {}
        if recon is not None and not recon.empty:
            for _, rrow in recon.iterrows():
                recon_lookup[str(rrow['Country_code_A3']).upper()] = rrow

        for _, row in clustered.iterrows():
            code = str(row['Country_code_A3']).upper()
            erow = emiss_lookup.get(code)
            rrow = recon_lookup.get(code)

            shares = {col: round(float(row[col]), 10) for col in feature_cols if col in row}
            emissions_gg = {}
            if erow is not None:
                emissions_gg = {col: round(float(erow[col]), 10) for col in feature_cols if col in erow}

            total_modeled_gg = float(sum(emissions_gg.values())) if emissions_gg else 0.0
            raw_edgar_gg = float(rrow['raw_edgar_total_Gg']) if rrow is not None else total_modeled_gg
            excl_other_gg = float(rrow['excluded_sectors_other_Gg']) if rrow is not None else 0.0

            dom_sub = max(emissions_gg, key=emissions_gg.get) if emissions_gg else (
                max(shares, key=shares.get) if shares else None
            )

            rec = {
                'country_code': code,
                'name': str(row['Name']),
                'cluster_id': int(row['Cluster']),
                'archetype_name': str(row['Archetype_Name']),
                'stability_score': round(float(row['stability_score']), 10) if 'stability_score' in row else None,
                'stability_status': str(row['stability_status']) if 'stability_status' in row else None,
                'nearest_neighbors': [
                    str(row[c]) for c in ['nearest_neighbor_1', 'nearest_neighbor_2', 'nearest_neighbor_3']
                    if c in row and pd.notnull(row[c])
                ],
                'gmm_top3_probabilities': [
                    {
                        'cluster_id': int(row[f'gmm_top{i}_cluster']),
                        'probability': round(float(row[f'gmm_top{i}_prob']), 10)
                    }
                    for i in (1, 2, 3)
                    if f'gmm_top{i}_cluster' in row and pd.notnull(row[f'gmm_top{i}_cluster'])
                ],
                'sectors': shares,
                'emissions_Gg': emissions_gg,
                'total_emissions_Gg': round(total_modeled_gg, 10),
                'raw_edgar_total_Gg': round(raw_edgar_gg, 10),
                'excluded_sectors_other_Gg': round(excl_other_gg, 10),
                'dominant_subsector': dom_sub
            }
            countries_records.append(rec)
            countries_by_code[code] = rec

    cache['countries_list'] = countries_records
    cache['countries_by_code'] = countries_by_code
    return cache


DATA_CACHE = load_all_artifacts()


# ---------------------------------------------------------------------------
# Pure-NumPy Mathematical Helpers (Zero sklearn/scipy dependencies)
# ---------------------------------------------------------------------------
def multiplicative_zero_replace_vec(p: np.ndarray, eps: float = 1e-5) -> np.ndarray:
    """Applies Martìn-Fernàndez multiplicative zero replacement on a single normalized composition."""
    p = np.asarray(p, dtype=np.float64)
    out = p.copy()
    zero_mask = (out <= 0.0)
    n_zeros = int(np.sum(zero_mask))
    if n_zeros == 0:
        return out
    if n_zeros == len(out):
        return np.full_like(out, 1.0 / len(out))
    out[zero_mask] = eps
    pos_mask = ~zero_mask
    pos_sum = float(np.sum(out[pos_mask]))
    out[pos_mask] = out[pos_mask] * ((1.0 - n_zeros * eps) / pos_sum)
    return out


def clr_transform_vec(p_replaced: np.ndarray) -> np.ndarray:
    """Computes Centered Log-Ratio (CLR) coordinates for a single strictly positive composition."""
    log_p = np.log(p_replaced)
    return log_p - np.mean(log_p)


def gmm_diag_predict_proba_vec(x_clr: np.ndarray, gmm_params: Dict[str, Any]) -> Dict[int, float]:
    """
    Pure-NumPy diagonal Gaussian Mixture Model posterior probabilities mapped to
    winning cluster IDs via Hungarian component_to_winning_cluster_map.
    """
    weights = np.asarray(gmm_params['weights'], dtype=np.float64)
    means = np.asarray(gmm_params['means'], dtype=np.float64)
    covs = np.asarray(gmm_params['covariances'], dtype=np.float64)
    comp_map = {int(k): int(v) for k, v in gmm_params['component_to_winning_cluster_map'].items()}

    K, D = means.shape
    log_probs = np.zeros(K, dtype=np.float64)
    for k in range(K):
        var_k = np.maximum(covs[k], 1e-12)
        diff = x_clr - means[k]
        log_det = float(np.sum(np.log(var_k)))
        quad = float(np.sum((diff ** 2) / var_k))
        log_gauss = -0.5 * (D * math.log(2.0 * math.pi) + log_det + quad)
        log_probs[k] = math.log(max(float(weights[k]), 1e-15)) + log_gauss

    max_lp = float(np.max(log_probs))
    exp_lp = np.exp(log_probs - max_lp)
    post = exp_lp / np.sum(exp_lp)

    by_winning_cluster: Dict[int, float] = {}
    for comp_idx in range(K):
        win_cid = comp_map.get(comp_idx, comp_idx)
        by_winning_cluster[win_cid] = by_winning_cluster.get(win_cid, 0.0) + float(post[comp_idx])
    return by_winning_cluster


def match_surrogate_rule(p_norm: np.ndarray, feature_cols: List[str], rules: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Evaluates extracted surrogate tree rules cleanly without sklearn."""
    for rule in rules:
        ok = True
        for cond in rule.get('raw_conditions', []):
            fname = cond['feature']
            if fname not in feature_cols:
                ok = False
                break
            val = float(p_norm[feature_cols.index(fname)])
            thresh = float(cond['threshold'])
            if cond['op'] == '<=' and not (val <= thresh):
                ok = False
                break
            if cond['op'] == '>' and not (val > thresh):
                ok = False
                break
        if ok:
            return rule
    return None


# ---------------------------------------------------------------------------
# Static Frontend Serving Routes
# ---------------------------------------------------------------------------
@app.route('/', methods=['GET'])
def serve_index():
    return send_from_directory(FRONTEND_DIR, 'index.html')


@app.route('/style.css', methods=['GET'])
def serve_css():
    return send_from_directory(FRONTEND_DIR, 'style.css')


@app.route('/script.js', methods=['GET'])
def serve_js():
    return send_from_directory(FRONTEND_DIR, 'script.js')


@app.route('/decarbonization_catalog.json', methods=['GET'])
def serve_catalog_file():
    return send_from_directory(FRONTEND_DIR, 'decarbonization_catalog.json')


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------
@app.route('/api/health', methods=['GET'])
def get_health():
    summary = DATA_CACHE['model_evaluation_summary']
    return jsonify({
        'status': 'ok',
        'protocol_sha256': summary.get('protocol_sha256'),
        'clustered_countries_count': len(DATA_CACHE['countries_list']),
        'feature_count': len(DATA_CACHE['feature_columns']),
        'winning_model': summary.get('winning_model', {}),
        'owid_crosscheck_available': load_json_safe('owid_crosscheck_report.json') is not None
    })


@app.route('/api/data', methods=['GET'])
def get_data():
    summary = DATA_CACHE['model_evaluation_summary']
    arch_meta = DATA_CACHE['archetype_metadata']
    return jsonify({
        'status': 'success',
        'protocol_sha256': summary.get('protocol_sha256'),
        'count': len(DATA_CACHE['countries_list']),
        'feature_count': len(DATA_CACHE['feature_columns']),
        'feature_columns': DATA_CACHE['feature_columns'],
        'archetype_names': {int(k): v['archetype_name'] for k, v in arch_meta.items()},
        'countries': DATA_CACHE['countries_list']
    })


@app.route('/api/evaluate_models', methods=['GET'])
def evaluate_models():
    summary = DATA_CACHE['model_evaluation_summary']
    val_rep = DATA_CACHE['validation_report']
    all_runs = df_records_clean(DATA_CACHE['benchmark_runs_df'])
    curve_data = DATA_CACHE['curve_data'] or summary.get('curve_data', {})

    return jsonify({
        'status': 'success',
        'protocol_sha256': summary.get('protocol_sha256'),
        'total_configs_evaluated': summary.get('total_configs_evaluated'),
        'total_valid_configs': summary.get('total_valid_configs'),
        'winning_model': summary.get('winning_model', {}),
        'hierarchical_reporting': summary.get('hierarchical_reporting'),
        'best_valid_per_algorithm': summary.get('best_valid_per_algorithm', []),
        'all_benchmark_runs': all_runs,
        'curve_data': curve_data,
        'ilr_robustness': summary.get('ilr_robustness', {}),
        'step7_rule_based_baseline': val_rep.get('step7_rule_based_baseline', {})
    })


@app.route('/api/benchmark_runs', methods=['GET'])
def get_benchmark_runs():
    runs = df_records_clean(DATA_CACHE['benchmark_runs_df'])
    return jsonify({
        'status': 'success',
        'total_runs': len(runs),
        'runs': runs
    })


@app.route('/api/curves', methods=['GET'])
def get_curves():
    curve_data = DATA_CACHE['curve_data'] or DATA_CACHE['model_evaluation_summary'].get('curve_data', {})
    return jsonify({
        'status': 'success',
        'curve_data': curve_data
    })


@app.route('/api/archetypes', methods=['GET'])
def get_archetypes():
    arch_meta = DATA_CACHE['archetype_metadata']
    xai_res = DATA_CACHE['xai_equivalence_results']
    return jsonify({
        'status': 'success',
        'num_archetypes': len(arch_meta),
        'archetypes': arch_meta,
        'archetype_catalog_diagnostics': xai_res.get('archetype_catalog_diagnostics', {})
    })


@app.route('/api/nearest_archetype', methods=['POST'])
def nearest_archetype():
    """
    Pure-NumPy inference over the 18 EDGAR sub-sectors using model_inference_params.json:
    - Normalizes inputs to composition
    - Multiplicative zero replacement (eps = 1e-5) + CLR transform
    - Euclidean distance to K-Means (k=3) CLR centroids
    - Diagonal GMM posterior soft probabilities
    - Matching pruned surrogate leaf rule + archetype catalog diagnostic
    """
    payload = request.get_json(silent=True) or {}
    inf_params = DATA_CACHE['model_inference_params']
    feature_cols: List[str] = inf_params.get('feature_columns', DATA_CACHE['feature_columns'])
    D = len(feature_cols)

    raw_input = payload.get('subsectors') or payload.get('sectors') or payload.get('values')
    if raw_input is None:
        return jsonify({
            'error': 'Missing "subsectors" or "sectors" payload.',
            'expected_feature_count': D,
            'expected_features': feature_cols
        }), 400

    vec = np.zeros(D, dtype=np.float64)
    if isinstance(raw_input, dict):
        matched_keys = [k for k in raw_input.keys() if k in feature_cols]
        if not matched_keys:
            return jsonify({
                'error': 'Dictionary input contained none of the 18 protocol sub-sector keys.',
                'expected_features': feature_cols
            }), 400
        for i, col in enumerate(feature_cols):
            val = float(raw_input.get(col, 0.0))
            if val < 0:
                return jsonify({'error': f'Negative value not permitted for "{col}".'}), 400
            vec[i] = val
    elif isinstance(raw_input, list):
        if len(raw_input) != D:
            return jsonify({
                'error': f'Expected {D} sub-sector values matching feature_columns, received {len(raw_input)}.',
                'expected_feature_count': D,
                'expected_features': feature_cols
            }), 400
        try:
            vec = np.asarray([float(v) for v in raw_input], dtype=np.float64)
        except (TypeError, ValueError):
            return jsonify({'error': 'All sub-sector values must be numeric.'}), 400
        if np.any(vec < 0):
            return jsonify({'error': 'Sub-sector values must be non-negative.'}), 400
    else:
        return jsonify({'error': 'Invalid format for "sectors"/"subsectors": provide dict or list.'}), 400

    total = float(np.sum(vec))
    if total <= 0.0:
        return jsonify({'error': 'Sum of sub-sector values must be strictly positive.'}), 400

    p_norm = vec / total
    eps = float(inf_params.get('default_zero_epsilon', 1e-5))
    p_rep = multiplicative_zero_replace_vec(p_norm, eps=eps)
    x_clr = clr_transform_vec(p_rep)

    clr_centroids = inf_params.get('clr_centroids', {})
    distances: Dict[int, float] = {}
    for cid_str, centroid_vec in clr_centroids.items():
        c_arr = np.asarray(centroid_vec, dtype=np.float64)
        distances[int(cid_str)] = float(np.linalg.norm(x_clr - c_arr))

    pred_cluster = min(distances, key=distances.get)
    min_dist = distances[pred_cluster]

    arch_meta = DATA_CACHE['archetype_metadata']
    pred_name = arch_meta[str(pred_cluster)]['archetype_name']

    # Pure-NumPy GMM soft probabilities
    gmm_params = inf_params.get('gmm_soft_membership', {})
    gmm_probs = gmm_diag_predict_proba_vec(x_clr, gmm_params) if gmm_params else {pred_cluster: 1.0}
    sorted_gmm = sorted(
        [
            {
                'cluster_id': cid,
                'archetype_name': arch_meta[str(cid)]['archetype_name'],
                'probability': round(prob, 10)
            }
            for cid, prob in gmm_probs.items()
        ],
        key=lambda x: -x['probability']
    )

    xai_rules = DATA_CACHE['xai_equivalence_results'].get('xai_rules', [])
    matched_rule = match_surrogate_rule(p_norm, feature_cols, xai_rules)
    arch_diag = DATA_CACHE['xai_equivalence_results'].get('archetype_catalog_diagnostics', {}).get(str(pred_cluster))

    return jsonify({
        'status': 'success',
        'winning_model': f"{inf_params.get('winning_algorithm', 'K-Means')} ({inf_params.get('winning_config', 'k=3')})",
        'cluster_id': pred_cluster,
        'predicted_archetype': pred_name,
        'minimum_distance': round(min_dist, 10),
        'clr_distances': {str(k): round(v, 10) for k, v in sorted(distances.items())},
        'top3_gmm_probabilities': sorted_gmm[:3],
        'gmm_probabilities_by_cluster': {str(k): round(v, 10) for k, v in sorted(gmm_probs.items())},
        'normalized_subsector_shares': {col: round(float(p_norm[i]), 10) for i, col in enumerate(feature_cols)},
        'clr_vector': [round(float(v), 10) for v in x_clr],
        'xai_decision_rule': matched_rule,
        'archetype_diagnostic': arch_diag
    })


@app.route('/api/equivalence', methods=['POST'])
@app.route('/api/compare', methods=['POST'])
def compare_equivalence():
    """
    Descriptive Equivalence Engine for K-Means (k=3):
    Strictly enforces 3 countries spanning all 3 distinct structural archetypes
    (returns HTTP 400 if fewer than 3 countries or if any two share a cluster).
    """
    payload = request.get_json(silent=True) or {}
    country_codes = payload.get('countries', [])
    reduction_pct = float(payload.get('reduction_pct', 5.0))

    if reduction_pct <= 0 or reduction_pct > 100:
        return jsonify({'error': 'reduction_pct must be strictly between 0 and 100.'}), 400

    num_archetypes = len(DATA_CACHE['archetype_metadata'])
    if not isinstance(country_codes, list) or len(country_codes) != num_archetypes:
        return jsonify({
            'error': f'Please select exactly {num_archetypes} countries, one from each of the {num_archetypes} structural archetypes.',
            'required_count': num_archetypes
        }), 400

    clean_codes = [str(c).strip().upper() for c in country_codes]
    if len(set(clean_codes)) != len(clean_codes):
        return jsonify({'error': 'Duplicate countries selected; please choose 3 distinct sovereign nations.'}), 400

    by_code = DATA_CACHE['countries_by_code']
    selected_records = []
    missing_codes = []
    for code in clean_codes:
        rec = by_code.get(code)
        if rec is None:
            missing_codes.append(code)
        else:
            selected_records.append(rec)

    if missing_codes:
        return jsonify({
            'error': f'Country code(s) not found in the clean {len(by_code)}-country cohort: {", ".join(missing_codes)}'
        }), 400

    distinct_clusters = set(r['cluster_id'] for r in selected_records)
    if len(distinct_clusters) < num_archetypes:
        cluster_groups: Dict[int, List[str]] = {}
        for r in selected_records:
            cluster_groups.setdefault(r['cluster_id'], []).append(f"{r['name']} ({r['country_code']})")
        collisions = [
            f"Cluster {cid} ({DATA_CACHE['archetype_metadata'][str(cid)]['archetype_name']}): {', '.join(members)}"
            for cid, members in cluster_groups.items() if len(members) > 1
        ]
        return jsonify({
            'error': (
                f'Cross-archetype diversity violation: all {num_archetypes} selected countries must belong to '
                f'{num_archetypes} different archetypes. Duplicate cluster assignment(s): {"; ".join(collisions)}.'
            ),
            'required_distinct_archetypes': num_archetypes,
            'observed_distinct_archetypes': len(distinct_clusters),
            'selected_clusters': {r['country_code']: r['cluster_id'] for r in selected_records}
        }), 400

    comparison_results = []
    cuts = []
    for rec in selected_records:
        emissions_gg = rec['emissions_Gg']
        shares = rec['sectors']
        total_gg = float(rec['total_emissions_Gg'])
        dom_sub = rec['dominant_subsector'] or max(emissions_gg, key=emissions_gg.get)
        dom_gg = float(emissions_gg.get(dom_sub, 0.0))
        dom_share_pct = float(shares.get(dom_sub, 0.0) * 100.0)

        delta_e = (reduction_pct / 100.0) * total_gg
        activity_cut_pct = ((delta_e / dom_gg) * 100.0) if dom_gg > 0 else 0.0
        cuts.append((rec['name'], rec['country_code'], activity_cut_pct))

        comparison_results.append({
            'country_code': rec['country_code'],
            'country_name': rec['name'],
            'cluster_id': rec['cluster_id'],
            'archetype_name': rec['archetype_name'],
            'benchmark_reduction_pct': round(reduction_pct, 10),
            'country_total_emissions_Gg': round(total_gg, 10),
            'dominant_sector': dom_sub,
            'dominant_subsector': dom_sub,
            'dominant_sector_share_pct': round(dom_share_pct, 10),
            'dominant_sector_baseline_emissions_Gg': round(dom_gg, 10),
            'delta_e_target_Gg': round(delta_e, 10),
            'sector_activity_cut_pct': round(activity_cut_pct, 10),
            'sectors': shares
        })

    min_entry = min(cuts, key=lambda t: t[2])
    max_entry = max(cuts, key=lambda t: t[2])
    min_cut = min_entry[2]
    max_cut = max_entry[2]

    effort_ratio = (min_cut / max_cut) if max_cut > 0 else 1.0
    equity_disparity = (max_cut / min_cut) if min_cut > 0 else 1.0

    if effort_ratio >= 0.85:
        align_status = 'High Structural Symmetry'
    elif effort_ratio >= 0.60:
        align_status = 'Moderate Effort Asymmetry'
    else:
        align_status = 'Marked Structural Asymmetry'

    align_desc = (
        f"Descriptive baseline accounting shows a {round(equity_disparity, 2)}x spread in single-subsector "
        f"reduction concentration across the 3 selected archetypes (not a causal policy prescription)."
    )

    return jsonify({
        'status': 'success',
        'reduction_target_pct': round(reduction_pct, 10),
        'descriptive_not_causal_note': (
            'Equivalence calculations reflect arithmetic baseline proportions in EDGAR 2023 CO2e inventory '
            'and are strictly descriptive, not causal abatement cost estimates.'
        ),
        'benchmark_summary': {
            'distinct_archetypes_represented': len(distinct_clusters),
            'required_distinct_archetypes': num_archetypes,
            'best_performer': f"{min_entry[0]} ({min_entry[1]})",
            'lowest_sector_cut_pct': round(min_cut, 4),
            'highest_sector_cut_pct': round(max_cut, 4),
            'effort_ratio': round(effort_ratio, 4),
            'equity_disparity_index': round(equity_disparity, 4),
            'structural_alignment_status': align_status,
            'structural_alignment_description': align_desc
        },
        'comparison_results': comparison_results
    })


@app.route('/api/excluded_entities', methods=['GET'])
def get_excluded_entities():
    excl_df = DATA_CACHE['excluded_entities_df']
    agg_df = DATA_CACHE['excluded_aggregates_df']
    pipe = DATA_CACHE['pipeline_execution_summary']

    excl_records = df_records_clean(excl_df)
    agg_records = df_records_clean(agg_df)
    micro_only = [r for r in excl_records if r.get('Country_code_A3') not in ('AIR', 'SEA')]

    return jsonify({
        'status': 'success',
        'excluded_total_count': len(excl_records),
        'excluded_entities_count': len(micro_only),
        'excluded_aggregates_count': len(agg_records),
        'excluded_entities': excl_records,
        'excluded_micro_entities': micro_only,
        'excluded_aggregates': agg_records,
        'rule': DATA_CACHE['protocol'].get('entity_filtering_rule', {}),
        'pipeline_target_year': pipe.get('target_year', 2023)
    })


@app.route('/api/pca', methods=['GET'])
def get_pca():
    return jsonify({
        'status': 'success',
        'pca': DATA_CACHE['pca_coordinates']
    })


@app.route('/api/tsne', methods=['GET'])
def get_tsne():
    return jsonify({
        'status': 'success',
        'tsne': DATA_CACHE['tsne_coordinates']
    })


@app.route('/api/dendrogram', methods=['GET'])
def get_dendrogram():
    return jsonify({
        'status': 'success',
        'dendrogram': DATA_CACHE['dendrogram_data']
    })


@app.route('/api/xai', methods=['GET'])
def get_xai():
    xai_res = DATA_CACHE['xai_equivalence_results']
    feat_imp = DATA_CACHE['sector_feature_importance']
    return jsonify({
        'status': 'success',
        'protocol_sha256': xai_res.get('protocol_sha256'),
        'feature_count': xai_res.get('feature_count'),
        'selected_surrogate_max_depth': xai_res.get('selected_surrogate_max_depth'),
        'depth_selection_rule': xai_res.get('depth_selection_rule'),
        'depth_selection_cv_results': xai_res.get('depth_selection_cv_results', []),
        'min_leaf_samples_enforced': xai_res.get('min_leaf_samples_enforced'),
        'pruned_small_leaf_splits_count': xai_res.get('pruned_small_leaf_splits_count'),
        'tree_train_accuracy': xai_res.get('tree_train_accuracy'),
        'tree_cv_accuracy_5fold': xai_res.get('tree_cv_accuracy_5fold'),
        'tree_heldout_fidelity': xai_res.get('tree_heldout_fidelity'),
        'temporal_stability_2019_2023': xai_res.get('temporal_stability_2019_2023'),
        'leaf_rules_count': xai_res.get('leaf_rules_count'),
        'leaf_rules_verification': xai_res.get('leaf_rules_verification'),
        'xai_rules': xai_res.get('xai_rules', []),
        'archetype_catalog_diagnostics': xai_res.get('archetype_catalog_diagnostics', {}),
        'policy_framing_disclaimer': xai_res.get('policy_framing_disclaimer'),
        'feature_importance': feat_imp,
        'representative_equivalence_results': xai_res.get('representative_equivalence_results', [])
    })


@app.route('/api/stability', methods=['GET'])
def get_stability():
    summary = DATA_CACHE['model_evaluation_summary']
    val_rep = DATA_CACHE['validation_report']
    switched = df_records_clean(DATA_CACHE['temporal_changed_df'])
    country_stab = df_records_clean(DATA_CACHE['country_stability_df'])

    return jsonify({
        'status': 'success',
        'protocol_sha256': val_rep.get('protocol_sha256', summary.get('protocol_sha256')),
        'bootstrap_stability': val_rep.get('bootstrap_ari', summary.get('bootstrap_stability', {})),
        'temporal_5year_stability': val_rep.get('temporal_stability_2019_2023', summary.get('temporal_5year_stability', {})),
        'ilr_robustness': {
            'clr_vs_ilr_ari': val_rep.get('clr_vs_ilr_ari'),
            'note': summary.get('ilr_robustness', {}).get('note')
        },
        'algorithm_agreement_at_k': val_rep.get('algorithm_agreement_at_k', {}),
        'cluster_switched_countries': switched,
        'country_stability': country_stab,
        'sensitivity_zero_handling': val_rep.get('zero_handling_sensitivity', {}),
        'pipeline_config': DATA_CACHE['pipeline_config']
    })


@app.route('/api/provenance', methods=['GET'])
def get_provenance():
    val_rep = DATA_CACHE['validation_report']
    return jsonify({
        'status': 'success',
        'protocol': DATA_CACHE['protocol'],
        'protocol_sha256': val_rep.get('protocol_sha256'),
        'feature_selection': DATA_CACHE['feature_selection_report'],
        'edgar_provenance': DATA_CACHE['edgar_provenance_metadata'],
        'pipeline_execution': DATA_CACHE['pipeline_execution_summary'],
        'sensitivity_zero_handling': val_rep.get('zero_handling_sensitivity', {}),
        'emissions_reconciliation': df_records_clean(DATA_CACHE['reconciliation_df']),
        'pipeline_config': DATA_CACHE['pipeline_config']
    })


@app.route('/api/protocol', methods=['GET'])
def get_protocol():
    return jsonify({
        'status': 'success',
        'protocol_sha256': DATA_CACHE['model_evaluation_summary'].get('protocol_sha256'),
        'protocol': DATA_CACHE['protocol']
    })


@app.route('/api/feature_selection', methods=['GET'])
def get_feature_selection():
    return jsonify({
        'status': 'success',
        'feature_selection': DATA_CACHE['feature_selection_report']
    })


@app.route('/api/validation', methods=['GET'])
def get_validation():
    return jsonify({
        'status': 'success',
        'validation_report': DATA_CACHE['validation_report']
    })


@app.route('/api/reconciliation', methods=['GET'])
def get_reconciliation():
    rows = df_records_clean(DATA_CACHE['reconciliation_df'])
    return jsonify({
        'status': 'success',
        'count': len(rows),
        'reconciliation': rows
    })


@app.route('/api/owid_crosscheck', methods=['GET'])
def get_owid_crosscheck():
    rep = DATA_CACHE.get('owid_crosscheck_report') or load_json_safe('owid_crosscheck_report.json')
    if rep is None:
        return jsonify({
            'status': 'unavailable',
            'error': 'owid_crosscheck_report.json has not been generated yet.'
        }), 404
    DATA_CACHE['owid_crosscheck_report'] = rep
    return jsonify({
        'status': 'success',
        'owid_crosscheck': rep
    })


@app.route('/api/catalog', methods=['GET'])
def get_catalog():
    return jsonify(DATA_CACHE['catalog'])


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print(f"[*] Starting Global Carbon Emission Archetypes Backend on http://localhost:{port}")
    app.run(host='0.0.0.0', port=port, debug=False)
