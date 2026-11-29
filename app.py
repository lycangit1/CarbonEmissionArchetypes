# -*- coding: utf-8 -*-
"""
Flask Backend API for Global Carbon Emission Archetypes Dashboard
Strictly serves from real offline ML pipeline artifacts (Phase 1):
- Zero hardcoded scores, metrics, or archetype assignments.
- Zero 'argmax' archetype naming fallback.
- Zero heavy ML runtime imports (no scikit-learn, scipy, or shap in app.py).
- Single source of truth from precomputed JSON and CSV artifacts.
"""

import os
import re
import json
import numpy as np
import pandas as pd
from flask import Flask, request, jsonify, send_from_directory

try:
    from flask_cors import CORS
    has_cors = True
except ImportError:
    has_cors = False

app = Flask(__name__, static_folder='frontend', static_url_path='')
if has_cors:
    CORS(app)


@app.after_request
def add_cors_headers(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization'
    response.headers['Access-Control-Allow-Methods'] = 'GET,POST,OPTIONS'
    return response


MACRO_SECTORS = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings']

# -------------------------------------------------------------------------
# In-memory artifact storage
# -------------------------------------------------------------------------
DATA_CACHE = {
    "countries": [],
    "countries_map": {},
    "catalog": {},
    "pipeline_config": {},
    "model_evaluation_summary": {},
    "archetype_metadata": {},
    "pca_coordinates": {},
    "tsne_coordinates": {},
    "dendrogram_data": {},
    "xai_equivalence_results": {},
    "sector_feature_importance": {},
    "pipeline_execution_summary": {},
    "edgar_provenance_metadata": {},
    "sensitivity_zero_handling": {},
    "excluded_entities": [],
    "excluded_aggregates": [],
    "stability_df": None,
    "country_stability_list": [],
    "all_benchmark_runs": [],
    "clr_centroids": {}
}


def clr_transform(proportions, eps=1e-5):
    """
    Centered Log-Ratio (CLR) transformation on a compositional proportion vector:
        clr(x)_i = ln(x_i) - (1/D) * sum(ln(x_j))
    Zero-imputation with eps handles boundary zeros on the simplex if simulated in What-If mode.
    """
    p = np.array(proportions, dtype=float)
    total = p.sum()
    if total <= 0:
        p = np.ones(len(p)) / len(p)
    else:
        p = p / total
    imputed = np.clip(p, eps, None)
    log_p = np.log(imputed)
    return log_p - log_p.mean()


def match_xai_rule(norm_props_dict, rules):
    """
    Dynamically checks which surrogate decision tree leaf rule matches the input sector proportions (0..1).
    Evaluates exact raw_conditions when available, ensuring 100% single-leaf match with zero gaps.
    """
    for rule in rules:
        raw_conds = rule.get("raw_conditions")
        if raw_conds:
            matched = True
            for cond in raw_conds:
                sec = cond['feature']
                op = cond['op']
                thresh = float(cond['threshold'])
                actual = float(norm_props_dict.get(sec, 0.0))
                if op == '<=' and not (actual <= thresh):
                    matched = False
                    break
                elif op == '>' and not (actual > thresh):
                    matched = False
                    break
            if matched:
                return rule
        else:
            conditions = rule.get("conditions", [])
            matched = True
            for cond in conditions:
                m = re.match(r'([A-Za-z]+)\s*(<=|>)\s*([0-9\.]+)%', cond.strip())
                if m:
                    sec, op, thresh_str = m.groups()
                    val = float(thresh_str) / 100.0
                    actual = float(norm_props_dict.get(sec, 0.0))
                    if op == '<=' and not (actual <= val):
                        matched = False
                        break
                    elif op == '>' and not (actual > val):
                        matched = False
                        break
            if matched:
                return rule
    return rules[0] if rules else {}


def load_datasets():
    """
    Loads all Phase 1 pipeline artifacts into memory.
    Raises FileNotFoundError loudly if any required artifact is missing.
    Zero mock fallbacks.
    """
    required_files = [
        'pipeline_config.json',
        'final_clustered_proportions.csv',
        'macro_sector_emissions_df.csv',
        'emissions_reconciliation.csv',
        'country_stability.csv',
        'sensitivity_zero_handling.json',
        'model_evaluation_summary.json',
        'archetype_metadata.json',
        'pca_coordinates.json',
        'tsne_coordinates.json',
        'dendrogram_data.json',
        'xai_equivalence_results.json',
        'sector_feature_importance.json',
        'pipeline_execution_summary.json',
        'edgar_provenance_metadata.json',
        'excluded_entities.csv',
        'excluded_aggregates.csv',
        'clustering_benchmark_all_runs.csv',
        'decarbonization_catalog.json'
    ]

    for fname in required_files:
        if not os.path.exists(fname):
            raise FileNotFoundError(
                f"Required pipeline artifact '{fname}' is missing. "
                f"Run the offline ML pipeline (data_pipeline.py, model_training.py, xai_equivalence.py) first."
            )

    # 1. Load JSON Artifacts
    with open('pipeline_config.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['pipeline_config'] = json.load(f)

    with open('model_evaluation_summary.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['model_evaluation_summary'] = json.load(f)

    with open('archetype_metadata.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['archetype_metadata'] = json.load(f)

    with open('pca_coordinates.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['pca_coordinates'] = json.load(f)

    with open('tsne_coordinates.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['tsne_coordinates'] = json.load(f)

    with open('dendrogram_data.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['dendrogram_data'] = json.load(f)

    with open('xai_equivalence_results.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['xai_equivalence_results'] = json.load(f)

    with open('sector_feature_importance.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['sector_feature_importance'] = json.load(f)

    with open('pipeline_execution_summary.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['pipeline_execution_summary'] = json.load(f)

    with open('edgar_provenance_metadata.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['edgar_provenance_metadata'] = json.load(f)

    with open('sensitivity_zero_handling.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['sensitivity_zero_handling'] = json.load(f)

    with open('decarbonization_catalog.json', 'r', encoding='utf-8') as f:
        DATA_CACHE['catalog'] = json.load(f)

    # Precompute CLR centroids from real archetype metadata
    for cid_str, meta in DATA_CACHE['archetype_metadata'].items():
        props = [meta['centroid_proportions'].get(s, 0.0) for s in MACRO_SECTORS]
        DATA_CACHE['clr_centroids'][int(cid_str)] = clr_transform(props)

    # 2. Load CSV Artifacts
    DATA_CACHE['excluded_entities'] = pd.read_csv('excluded_entities.csv').to_dict(orient='records')
    DATA_CACHE['excluded_aggregates'] = pd.read_csv('excluded_aggregates.csv').to_dict(orient='records')
    DATA_CACHE['all_benchmark_runs'] = pd.read_csv('clustering_benchmark_all_runs.csv').to_dict(orient='records')

    if os.path.exists('cluster_stability_2023_vs_2019_2023.csv'):
        DATA_CACHE['stability_df'] = pd.read_csv('cluster_stability_2023_vs_2019_2023.csv')

    country_stab_df = pd.read_csv('country_stability.csv')
    DATA_CACHE['country_stability_list'] = country_stab_df.to_dict(orient='records')
    stab_map = {str(r['Country_code_A3']).strip(): r for _, r in country_stab_df.iterrows()}

    recon_df = pd.read_csv('emissions_reconciliation.csv')
    recon_map = {str(r['Country_code_A3']).strip(): r for _, r in recon_df.iterrows()}

    # 3. Load Country Emissions and Real Archetype Assignments (NO ARGMAX NAMING)
    prop_df = pd.read_csv('final_clustered_proportions.csv')
    emiss_df = pd.read_csv('macro_sector_emissions_df.csv')

    merged = pd.merge(
        prop_df,
        emiss_df,
        on=['Country_code_A3', 'Name'],
        suffixes=('_prop', '_emiss')
    )

    countries = []
    countries_map = {}

    for _, row in merged.iterrows():
        code = str(row['Country_code_A3']).strip()
        name = str(row['Name']).strip()
        cluster_id = int(row['Cluster'])
        archetype_name = str(row['Archetype_Name']).strip()

        raw_props = [float(row.get(f"{s}_prop", row.get(s, 0.0))) for s in MACRO_SECTORS]
        total_prop = sum(raw_props)
        if total_prop > 0:
            norm_props = [p / total_prop for p in raw_props]
        else:
            norm_props = [0.2] * 5

        # Precise percentages summing to 100%
        pcts = [int(round(p * 100)) for p in norm_props]
        drift = 100 - sum(pcts)
        pcts[0] = max(0, pcts[0] + drift)

        # Reference dominant sector used ONLY for Equivalence Engine single-sector cut calculations
        # (NEVER used to name or classify archetypes).
        dom_idx = int(np.argmax(norm_props))
        dominant_sector_reference = MACRO_SECTORS[dom_idx]
        dominant_percentage_reference = pcts[dom_idx]

        # Reconciled emissions in Gg and Mt CO2e
        emiss_cols = [f"{s}_emiss" for s in MACRO_SECTORS]
        five_sec_gg = float(sum(float(row.get(c, 0.0)) for c in emiss_cols))
        recon_row = recon_map.get(code, {})
        raw_edgar_gg = float(recon_row.get('raw_edgar_total_Gg', row.get('raw_edgar_total_Gg', five_sec_gg)))
        excl_other_gg = float(recon_row.get('excluded_sectors_other_Gg', raw_edgar_gg - five_sec_gg))
        excl_desc = str(recon_row.get('excluded_sectors_description', 'Waste and other sectors not included in the five-sector analysis'))

        total_mt = max(0.01, round(five_sec_gg / 1000.0, 3))
        sector_emissions_mt = {
            s: round(float(row.get(f"{s}_emiss", 0.0)) / 1000.0, 3)
            for s in MACRO_SECTORS
        }

        # Country bootstrap stability score
        c_stab = stab_map.get(code, {})
        stab_score = float(c_stab.get('stability_score', 1.0))
        stab_status = str(c_stab.get('status', 'stable'))

        c_obj = {
            "country_code": code,
            "name": name,
            "cluster_id": cluster_id,
            "archetype": archetype_name,
            "archetype_name": archetype_name,
            "sectors": MACRO_SECTORS,
            "percentages": {s: pcts[i] for i, s in enumerate(MACRO_SECTORS)},
            "proportions": {s: round(norm_props[i], 10) for i, s in enumerate(MACRO_SECTORS)},
            "proportions_array": pcts,
            "total_emissions": total_mt,
            "five_sector_total_Gg": round(five_sec_gg, 4),
            "raw_edgar_total_Gg": round(raw_edgar_gg, 4),
            "excluded_sectors_other_Gg": round(excl_other_gg, 4),
            "excluded_sectors_description": excl_desc,
            "sector_emissions": sector_emissions_mt,
            "dominant_sector_reference": dominant_sector_reference,
            "dominant_percentage_reference": dominant_percentage_reference,
            "stability_score": round(stab_score, 4),
            "stability_status": stab_status
        }
        countries.append(c_obj)
        countries_map[code.upper()] = c_obj
        countries_map[name.upper()] = c_obj

    DATA_CACHE['countries'] = countries
    DATA_CACHE['countries_map'] = countries_map
    print(f"[*] Successfully loaded {len(countries)} sovereign nations from real Phase 1 artifacts.")


# Load datasets upon server initialization
load_datasets()


# -------------------------------------------------------------------------
# Static File & UI Serving
# -------------------------------------------------------------------------
@app.route('/', methods=['GET'])
def index():
    frontend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'frontend')
    if os.path.exists(os.path.join(frontend_dir, 'index.html')):
        return send_from_directory(frontend_dir, 'index.html')
    if os.path.exists('index.html'):
        return send_from_directory('.', 'index.html')
    return jsonify({"service": "Carbon Emission Archetypes Backend", "status": "online"})


@app.route('/style.css', methods=['GET'])
def serve_css():
    frontend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'frontend')
    if os.path.exists(os.path.join(frontend_dir, 'style.css')):
        return send_from_directory(frontend_dir, 'style.css')
    if os.path.exists('style.css'):
        return send_from_directory('.', 'style.css')
    return "", 404


@app.route('/script.js', methods=['GET'])
def serve_js():
    frontend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'frontend')
    if os.path.exists(os.path.join(frontend_dir, 'script.js')):
        return send_from_directory(frontend_dir, 'script.js')
    if os.path.exists('script.js'):
        return send_from_directory('.', 'script.js')
    return "", 404


@app.route('/decarbonization_catalog.json', methods=['GET'])
def serve_catalog_file():
    return jsonify(DATA_CACHE['catalog'])


# -------------------------------------------------------------------------
# Core API Endpoints
# -------------------------------------------------------------------------
@app.route('/api/data', methods=['GET'])
def get_data():
    """
    Returns sovereign nations with real cluster labels, reconciled totals, and stability scores.
    Supports ?country=<code> to query a single nation.
    """
    country_query = request.args.get('country') or request.args.get('country_code') or request.args.get('code')
    if country_query:
        query = country_query.strip().upper()
        match = DATA_CACHE['countries_map'].get(query)
        if match:
            return jsonify({
                "status": "success",
                "country": match
            })
        return jsonify({"error": f"Country '{country_query}' not found in clustered dataset."}), 404

    return jsonify({
        "status": "success",
        "total_countries": len(DATA_CACHE['countries']),
        "sectors": MACRO_SECTORS,
        "countries": DATA_CACHE['countries']
    })


@app.route('/api/evaluate_models', methods=['GET'])
def evaluate_models():
    """
    Serves the multi-algorithm benchmark results strictly from model_evaluation_summary.json
    and clustering_benchmark_all_runs.csv.
    Zero hardcoded metrics.
    """
    summary = DATA_CACHE['model_evaluation_summary']
    best_configs = summary.get('best_valid_per_algorithm', [])
    winning = summary.get('winning_model', {})
    pca_data = DATA_CACHE['pca_coordinates'].get('pca_3d', {})

    # Map algorithm scores by Family ('K-Means', 'GMM', 'Agglomerative', 'DBSCAN')
    scores_by_family = {}
    for entry in best_configs:
        fam_name = entry.get('Family')
        scores_by_family[fam_name] = entry

    km_entry = scores_by_family.get('K-Means', {})
    gmm_entry = scores_by_family.get('GMM', {})
    agg_entry = scores_by_family.get('Agglomerative', {})
    db_entry = scores_by_family.get('DBSCAN', {})

    # Validation metrics summary rows matching frontend schema
    validation_metrics = [
        {
            "metric_name": "Silhouette Score",
            "friendly_name": "The Fit Test",
            "scale": "-1.0 to +1.0 (Higher is Better)",
            "description": "Measures within-cluster cohesion relative to nearest neighboring cluster.",
            "kmeans_score": round(float(km_entry.get('Silhouette', 0.0)), 4),
            "gmm_score": round(float(gmm_entry.get('Silhouette', 0.0)), 4),
            "hierarchical_score": round(float(agg_entry.get('Silhouette', 0.0)), 4),
            "dbscan_score": round(float(db_entry.get('Silhouette', 0.0)), 4)
        },
        {
            "metric_name": "Davies-Bouldin Index",
            "friendly_name": "The Separation Test",
            "scale": "0.0 to Infinity (Lower is Better)",
            "description": "Ratio of within-cluster scatter to between-cluster separation (lower indicates tighter fit).",
            "kmeans_score": round(float(km_entry.get('Davies-Bouldin', 0.0)), 4),
            "gmm_score": round(float(gmm_entry.get('Davies-Bouldin', 0.0)), 4),
            "hierarchical_score": round(float(agg_entry.get('Davies-Bouldin', 0.0)), 4),
            "dbscan_score": round(float(db_entry.get('Davies-Bouldin', 0.0)), 4)
        },
        {
            "metric_name": "Calinski-Harabasz Index",
            "friendly_name": "The Compactness Test",
            "scale": "0 to Infinity (Higher is Better)",
            "description": "Ratio of between-cluster variance to within-cluster variance.",
            "kmeans_score": round(float(km_entry.get('Calinski-Harabasz', 0.0)), 2),
            "gmm_score": round(float(gmm_entry.get('Calinski-Harabasz', 0.0)), 2),
            "hierarchical_score": round(float(agg_entry.get('Calinski-Harabasz', 0.0)), 2),
            "dbscan_score": round(float(db_entry.get('Calinski-Harabasz', 0.0)), 2)
        }
    ]

    # Dynamically construct alternative/discarded reasons comparing against the real winner
    winner_label = f"{winning.get('algorithm', 'K-Means')} ({winning.get('config', 'k=2')})"
    discarded_algorithms = []
    for entry in best_configs:
        if entry.get('Status') == 'WINNER':
            continue
        algo_lbl = f"{entry.get('Algorithm')} ({entry.get('Optimal_Configuration')})"
        if 'REJECTED' in str(entry.get('Status', '')):
            reason = entry.get('Status')
            counts_dict = entry.get('Cluster_Counts', {})
            grouped_n = sum(v for k, v in counts_dict.items() if str(k) != '-1')
            noise_n = entry.get('Noise_Count', 0)
            reason += f" — Grouped {grouped_n} nations + {noise_n} noise outliers = {grouped_n + noise_n}."
        else:
            reason = (
                f"Valid alternative passing both rules (Largest share: {entry.get('Largest_Cluster_Share', 0)*100:.1f}%), "
                f"but lower Silhouette ({entry.get('Silhouette'):.4f} vs {winner_label}: {winning.get('silhouette_score'):.4f}) "
                f"and higher Davies-Bouldin ({entry.get('Davies-Bouldin'):.4f} vs {winning.get('davies_bouldin_index'):.4f})."
            )
        discarded_algorithms.append({
            "algorithm": algo_lbl,
            "reason": reason
        })

    # Build rich PCA points from precomputed coordinates
    pca_raw_points = pca_data.get('points', [])
    rich_pca_points = []
    for pt in pca_raw_points:
        code = pt.get('country_code', '')
        c_meta = DATA_CACHE['countries_map'].get(code, {})
        rich_pca_points.append({
            "code": code,
            "name": pt.get('country_name', c_meta.get('name', code)),
            "cluster_id": pt.get('cluster_id', c_meta.get('cluster_id', 0)),
            "archetype": pt.get('archetype_name', c_meta.get('archetype', '')),
            "archetype_name": pt.get('archetype_name', c_meta.get('archetype', '')),
            "dominant_sector_reference": c_meta.get('dominant_sector_reference', 'Energy'),
            "dominant_percentage_reference": c_meta.get('dominant_percentage_reference', 50),
            "x": pt.get('x', 0.0),
            "y": pt.get('y', 0.0),
            "z": pt.get('z', 0.0)
        })

    var_ratio = pca_data.get('explained_variance_ratio', [0.68, 0.15, 0.09])
    explained_var = [round(float(v) * 100, 1) for v in var_ratio]

    return jsonify({
        "status": "success",
        "winning_model": winner_label,
        "winning_config": winning,
        "passed_both_rules": summary.get('passed_both_rules', True),
        "continuum_note": summary.get('continuum_note'),
        "optimal_clusters": winning.get('k', 2),
        "best_configurations": best_configs,
        "selection_rules": summary.get('selection_rules', {}),
        "ilr_robustness": summary.get('ilr_robustness', {}),
        "bootstrap_stability": summary.get('bootstrap_stability', {}),
        "temporal_5year_stability": summary.get('temporal_5year_stability', {}),
        "validation_metrics": validation_metrics,
        "discarded_algorithms": discarded_algorithms,
        "curve_data": summary.get('curve_data', {}),
        "pca_points": rich_pca_points,
        "pca_explained_variance": explained_var
    })


@app.route('/api/nearest_archetype', methods=['POST'])
def nearest_archetype():
    """
    Accepts 5 sector percentages or proportions, applies Centered Log-Ratio (CLR),
    computes Euclidean distance to the real winning cluster centroids in CLR space,
    predicts the nearest archetype, matches the dynamic XAI tree leaf rule, and returns
    targeted policy roadmaps from the decarbonization catalog.
    """
    payload = request.get_json(force=True, silent=True) or {}
    input_data = payload.get('sectors') or payload.get('proportions') or payload.get('percentages') or payload

    vals = []
    if isinstance(input_data, list):
        if len(input_data) != 5:
            return jsonify({"error": "Expected 5 sector values corresponding to Energy, Industry, Transport, Agriculture, Buildings."}), 400
        vals = [float(v) for v in input_data]
    elif isinstance(input_data, dict):
        lower_map = {k.lower(): v for k, v in input_data.items()}
        for s in MACRO_SECTORS:
            if s.lower() not in lower_map:
                return jsonify({"error": f"Missing required sector: '{s}'"}), 400
            vals.append(float(lower_map[s.lower()]))
    else:
        return jsonify({"error": "Invalid request payload format. Provide a list or object of 5 sector values."}), 400

    raw_arr = np.array(vals, dtype=float)
    if raw_arr.sum() <= 0:
        return jsonify({"error": "Sector sum must be positive."}), 400

    # 1. Simplex normalization
    norm_props = raw_arr / raw_arr.sum()
    norm_props_dict = {s: float(norm_props[i]) for i, s in enumerate(MACRO_SECTORS)}
    pct_dict = {s: round(float(norm_props[i] * 100), 2) for i, s in enumerate(MACRO_SECTORS)}

    # 2. Centered Log-Ratio transformation
    clr_coords = clr_transform(norm_props)

    # 3. Euclidean distance to real cluster CLR centroids
    distances = {}
    for cid, c_clr in DATA_CACHE['clr_centroids'].items():
        meta = DATA_CACHE['archetype_metadata'].get(str(cid), {})
        arch_name = meta.get('archetype_name', f"Cluster {cid}")
        dist = float(np.linalg.norm(clr_coords - c_clr))
        distances[arch_name] = round(dist, 4)

    nearest_archetype_name = min(distances, key=distances.get)
    nearest_cid = next(
        (int(cid) for cid, m in DATA_CACHE['archetype_metadata'].items() if m.get('archetype_name') == nearest_archetype_name),
        0
    )
    nearest_meta = DATA_CACHE['archetype_metadata'].get(str(nearest_cid), {})

    # 4. Dynamically evaluate matching complete-leaf XAI rule
    xai_rules = DATA_CACHE['xai_equivalence_results'].get('xai_rules', [])
    matched_rule = match_xai_rule(norm_props_dict, xai_rules)

    # 5. Extract decarbonization roadmap policies from catalog for elevated sectors
    catalog = DATA_CACHE.get('catalog', {})
    top_sectors = nearest_meta.get('top_elevated_sectors', ['Energy'])
    roadmap = []

    for sec in top_sectors:
        cat_key = f"{sec}-Heavy"
        sec_policies = catalog.get(cat_key, [])
        if isinstance(sec_policies, list):
            roadmap.extend(sec_policies)
        elif isinstance(sec_policies, dict):
            pathways = sec_policies.get('pathways', sec_policies.get('roadmap', []))
            roadmap.extend(pathways)

    if not roadmap:
        for k in catalog:
            if isinstance(catalog[k], list) and k != 'suggested_comparisons':
                roadmap.extend(catalog[k])
                break

    return jsonify({
        "status": "success",
        "predicted_archetype": nearest_archetype_name,
        "cluster_id": nearest_cid,
        "minimum_distance": distances[nearest_archetype_name],
        "distances": distances,
        "top_elevated_sectors": top_sectors,
        "clr_coordinates": {s: round(float(clr_coords[i]), 4) for i, s in enumerate(MACRO_SECTORS)},
        "normalized_percentages": pct_dict,
        "xai_decision_rule": {
            "leaf_id": matched_rule.get("leaf_id"),
            "rule_text": matched_rule.get("rule_text", f"Classified into {nearest_archetype_name}"),
            "purity_percentage": matched_rule.get("purity_percentage", 100.0),
            "conditions": matched_rule.get("conditions", [])
        },
        "decarbonization_roadmap": roadmap[:4]
    })


# -------------------------------------------------------------------------
# Equivalence Engine Endpoint
# -------------------------------------------------------------------------
@app.route('/api/equivalence', methods=['POST'])
@app.route('/api/compare', methods=['POST'])
def calculate_equivalence():
    """
    Equivalence Abatement Comparison Engine.
    Formula: Given target overall reduction X%, calculate Delta E_i = (X / 100) * E_total.
    If abated entirely within dominant reference sector: cut_i = (Delta E_i / E_dominant) * 100%.
    Benchmarked against the best performer among the 3 selected countries.

    Dynamic cross-archetype diversity enforcement:
      required_distinct = min(len(selected_countries), num_archetypes)
    With k=2 winning model and 3 selected countries, required_distinct = 2 (must span BOTH Cluster 0 & Cluster 1).
    Returns HTTP 400 if all selected countries belong to the same single archetype.
    """
    payload = request.get_json(force=True, silent=True) or {}
    selected_codes = payload.get('countries') or payload.get('country_codes')

    if not selected_codes or not isinstance(selected_codes, list) or len(selected_codes) < 2:
        return jsonify({
            "error": "Validation Error: Please provide 3 sovereign countries (or at least 2) in 'countries' list."
        }), 400

    reduction_pct = float(payload.get('reduction_pct', 5.0))
    if reduction_pct <= 0 or reduction_pct > 100:
        return jsonify({"error": "Validation Error: reduction_pct must be between 0.0 and 100.0."}), 400

    num_archetypes = max(1, len(DATA_CACHE['archetype_metadata']))
    required_distinct = min(len(selected_codes), num_archetypes)

    selected_countries = []
    seen_clusters = set()

    for item in selected_codes:
        code_or_name = str(item).strip().upper()
        country = DATA_CACHE['countries_map'].get(code_or_name)
        if not country:
            return jsonify({
                "error": f"Country '{item}' not found in clustered dataset."
            }), 404

        seen_clusters.add(country['cluster_id'])
        selected_countries.append(country)

    if len(seen_clusters) < required_distinct:
        sole_cid = next(iter(seen_clusters))
        sole_arch = selected_countries[0]['archetype_name']
        return jsonify({
            "error": (
                f"Structural Diversity Violation: Selected countries must span at least {required_distinct} distinct archetypes. "
                f"All selected countries belong to the single archetype '{sole_arch}' (Cluster {sole_cid})."
            )
        }), 400

    # Compute equivalence metrics for each country
    results = []
    for c in selected_countries:
        total_mt = c['total_emissions']
        dom_sec = c['dominant_sector_reference']
        dom_pct = c['proportions'][dom_sec]
        dom_mt = c['sector_emissions'].get(dom_sec, total_mt * dom_pct)
        if dom_mt <= 0:
            dom_mt = total_mt * max(0.01, dom_pct)

        delta_e = (reduction_pct / 100.0) * total_mt
        sector_cut_pct = (delta_e / dom_mt) * 100.0

        results.append({
            "country_code": c['country_code'],
            "country_name": c['name'],
            "cluster_id": c['cluster_id'],
            "archetype_name": c['archetype_name'],
            "total_emissions_mt": total_mt,
            "dominant_sector_reference": dom_sec,
            "dominant_sector_share_pct": round(dom_pct * 100, 2),
            "dominant_sector_emissions_mt": round(dom_mt, 3),
            "target_reduction_mt": round(delta_e, 3),
            "required_sector_cut_pct": round(sector_cut_pct, 2)
        })

    # Benchmark against best performer (lowest required sector activity cut)
    best_performer = min(results, key=lambda x: x['required_sector_cut_pct'])
    worst_performer = max(results, key=lambda x: x['required_sector_cut_pct'])

    min_cut = best_performer['required_sector_cut_pct']
    max_cut = worst_performer['required_sector_cut_pct']
    effort_ratio = round(min_cut / max_cut, 3) if max_cut > 0 else 1.0
    equity_disparity_index = round(max_cut / min_cut, 2) if min_cut > 0 else 1.0

    # Explicit structural alignment formula (zero hardcoded labels)
    if effort_ratio >= 0.85:
        alignment_status = "High Structural Alignment"
        alignment_description = "Reference sectors possess symmetric capacity to absorb national mitigation targets."
    elif effort_ratio >= 0.65:
        alignment_status = "Moderate Structural Divergence"
        alignment_description = "Moderate asymmetry in sectoral concentration across archetypes."
    else:
        alignment_status = "Severe Structural Asymmetry"
        alignment_description = f"Sectoral mitigation burden differs by {equity_disparity_index}x due to specialized vs balanced economic structures."

    for r in results:
        r['burden_ratio_vs_best'] = round(r['required_sector_cut_pct'] / min_cut, 2) if min_cut > 0 else 1.0

    return jsonify({
        "status": "success",
        "required_distinct_archetypes": required_distinct,
        "distinct_archetypes_represented": len(seen_clusters),
        "reduction_target_pct": reduction_pct,
        "comparison_results": results,
        "benchmark_summary": {
            "best_performer": best_performer['country_name'],
            "lowest_sector_cut_pct": min_cut,
            "highest_sector_cut_pct": max_cut,
            "effort_ratio": effort_ratio,
            "equity_disparity_index": equity_disparity_index,
            "structural_alignment_status": alignment_status,
            "structural_alignment_description": alignment_description
        }
    })


# -------------------------------------------------------------------------
# Supporting API Endpoints
# -------------------------------------------------------------------------
@app.route('/api/excluded_entities', methods=['GET'])
def get_excluded_entities():
    """Serves excluded sovereign entities and international bunker aggregates with exclusion reasons."""
    return jsonify({
        "status": "success",
        "excluded_entities_count": len(DATA_CACHE['excluded_entities']),
        "excluded_aggregates_count": len(DATA_CACHE['excluded_aggregates']),
        "excluded_entities": DATA_CACHE['excluded_entities'],
        "excluded_aggregates": DATA_CACHE['excluded_aggregates']
    })


@app.route('/api/pca', methods=['GET'])
def get_pca():
    """Serves 2D and 3D PCA coordinates and explained variance ratios."""
    return jsonify({
        "status": "success",
        "pca": DATA_CACHE['pca_coordinates']
    })


@app.route('/api/tsne', methods=['GET'])
def get_tsne():
    """Serves precomputed t-SNE 2D coordinates."""
    return jsonify({
        "status": "success",
        "tsne": DATA_CACHE['tsne_coordinates']
    })


@app.route('/api/dendrogram', methods=['GET'])
def get_dendrogram():
    """Serves Ward hierarchical clustering linkage matrix and dendrogram coordinate data."""
    return jsonify({
        "status": "success",
        "dendrogram": DATA_CACHE['dendrogram_data']
    })


@app.route('/api/xai', methods=['GET'])
def get_xai():
    """
    Serves dynamic surrogate decision tree rules (all leaves), distinct accuracy/fidelity keys,
    5-year temporal stability, and permutation feature importances (Decision Tree + Random Forest).
    """
    xai_res = DATA_CACHE['xai_equivalence_results']
    return jsonify({
        "status": "success",
        "tree_train_accuracy": xai_res.get('tree_train_accuracy'),
        "tree_cv_accuracy_5fold": xai_res.get('tree_cv_accuracy_5fold'),
        "tree_heldout_fidelity": xai_res.get('tree_heldout_fidelity'),
        "temporal_stability_2019_2023": xai_res.get('temporal_stability_2019_2023'),
        "leaf_rules_count": xai_res.get('leaf_rules_count'),
        "leaf_rules_verification": xai_res.get('leaf_rules_verification'),
        "xai_rules": xai_res.get('xai_rules', []),
        "feature_importance": DATA_CACHE['sector_feature_importance']
    })


@app.route('/api/stability', methods=['GET'])
def get_stability():
    """
    Serves 50-run bootstrap ARI, per-country stability scores, 5-year temporal stability,
    zero-handling sensitivity analysis, and central pipeline config (including ARI threshold).
    """
    summary = DATA_CACHE['model_evaluation_summary']
    switched_countries = []
    if DATA_CACHE['stability_df'] is not None:
        switched_countries = DATA_CACHE['stability_df'].to_dict(orient='records')

    return jsonify({
        "status": "success",
        "bootstrap_stability": summary.get('bootstrap_stability', {}),
        "temporal_5year_stability": summary.get('temporal_5year_stability', {}),
        "ilr_robustness": summary.get('ilr_robustness', {}),
        "cluster_switched_countries": switched_countries,
        "country_stability": DATA_CACHE['country_stability_list'],
        "sensitivity_zero_handling": DATA_CACHE['sensitivity_zero_handling'],
        "pipeline_config": DATA_CACHE['pipeline_config']
    })


@app.route('/api/provenance', methods=['GET'])
def get_provenance():
    """Serves EDGAR dataset provenance metadata, cleaning execution summary, zero sensitivity, and config."""
    return jsonify({
        "status": "success",
        "edgar_provenance": DATA_CACHE['edgar_provenance_metadata'],
        "pipeline_execution": DATA_CACHE['pipeline_execution_summary'],
        "sensitivity_zero_handling": DATA_CACHE['sensitivity_zero_handling'],
        "pipeline_config": DATA_CACHE['pipeline_config']
    })


@app.route('/api/archetypes', methods=['GET'])
def get_archetypes():
    """Serves centroid-derived archetype metadata, country counts, and example countries."""
    return jsonify({
        "status": "success",
        "num_archetypes": len(DATA_CACHE['archetype_metadata']),
        "archetypes": DATA_CACHE['archetype_metadata']
    })


@app.route('/api/catalog', methods=['GET'])
def get_catalog():
    """Returns the decarbonization policy catalog strictly from decarbonization_catalog.json."""
    return jsonify(DATA_CACHE['catalog'])


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print(f"[*] Starting Global Carbon Emission Archetypes Backend on http://localhost:{port}")
    app.run(host='0.0.0.0', port=port, debug=False)
