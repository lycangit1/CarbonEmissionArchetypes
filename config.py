# -*- coding: utf-8 -*-
"""
Central Configuration, Frozen Protocol Loader & Deterministic Utility Module
Module: config.py
"""

import os
import json
import hashlib
import numpy as np
import pandas as pd
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROTOCOL_PATH = os.path.join(BASE_DIR, 'protocol.json')

if not os.path.exists(PROTOCOL_PATH):
    raise FileNotFoundError(f"Frozen protocol file not found at {PROTOCOL_PATH}. Create protocol.json first.")

with open(PROTOCOL_PATH, 'r', encoding='utf-8') as f:
    PROTOCOL: Dict[str, Any] = json.load(f)


def get_protocol_sha256() -> str:
    """Computes the exact SHA-256 hash of protocol.json to detect any post-hoc changes."""
    with open(PROTOCOL_PATH, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


# Reproducibility & Precision
RANDOM_SEED: int = int(PROTOCOL['reproducibility']['random_seed'])
FLOAT_PRECISION: int = int(PROTOCOL['reproducibility']['float_precision'])

# Data Source
WORKBOOK_FILENAME: str = PROTOCOL['data_source']['workbook_filename']
SHEET_NAME: str = PROTOCOL['data_source']['sheet_name']
PRIMARY_YEAR: int = int(PROTOCOL['data_source']['primary_year'])
TEMPORAL_WINDOW: List[int] = [int(y) for y in PROTOCOL['data_source']['temporal_stability_window']]
UNITS_LABEL: str = PROTOCOL['data_source']['units']

# Feature Selection Rules
SUBSECTOR_MAPPING: Dict[str, List[str]] = PROTOCOL['feature_selection_rule']['ipcc_1996_subsector_mapping']
EXCLUDED_IPCC_PREFIXES: tuple = tuple(PROTOCOL['feature_selection_rule']['excluded_ipcc_prefixes'])
KEEP_MIN_COUNTRY_FRACTION: float = float(PROTOCOL['feature_selection_rule']['keep_min_country_fraction'])
KEEP_MIN_SHARE_THRESHOLD: float = float(PROTOCOL['feature_selection_rule']['keep_min_share_threshold'])
MERGE_TARGET_NAME: str = PROTOCOL['feature_selection_rule']['merge_below_threshold_into']

# Legacy 5 Macro-Sectors for Step 7 baseline comparison
LEGACY_MACRO_SECTORS: List[str] = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings']

# Entity Filtering & Zero-Replacement Rules
EXCLUDE_AGGREGATES: List[str] = PROTOCOL['entity_filtering_rule']['exclude_aggregates']
MIN_NONZERO_KEPT_FEATURES: int = int(PROTOCOL['entity_filtering_rule']['min_nonzero_kept_features'])
DEFAULT_ZERO_EPSILON: float = float(PROTOCOL['entity_filtering_rule']['default_zero_epsilon'])
SENSITIVITY_EPSILONS: List[float] = [float(e) for e in PROTOCOL['entity_filtering_rule']['sensitivity_epsilons']]

# Validity Constraints
MIN_CLUSTER_SIZE: int = int(PROTOCOL['validity_constraints']['min_cluster_size'])
MAX_LARGEST_CLUSTER_SHARE: float = float(PROTOCOL['validity_constraints']['max_largest_cluster_share'])
MAX_NOISE_SHARE: float = float(PROTOCOL['validity_constraints']['max_noise_share'])
MIN_CLUSTERS: int = int(PROTOCOL['validity_constraints']['min_clusters'])

# Algorithms & Selection Rules
K_RANGE: List[int] = [int(k) for k in PROTOCOL['algorithms']['k_range']]
KMEANS_N_INIT: int = int(PROTOCOL['algorithms']['kmeans']['n_init'])
GMM_COVARIANCE_TYPES: List[str] = PROTOCOL['algorithms']['gmm']['covariance_types']
GMM_REG_COVAR: float = float(PROTOCOL['algorithms']['gmm']['reg_covar'])
AGGLOMERATIVE_LINKAGES: List[str] = PROTOCOL['algorithms']['agglomerative']['linkages']
DBSCAN_EPS_GRID: List[float] = [float(e) for e in PROTOCOL['algorithms']['dbscan']['eps_grid']]
DBSCAN_MIN_SAMPLES_GRID: List[int] = [int(m) for m in PROTOCOL['algorithms']['dbscan']['min_samples_grid']]

BOOTSTRAP_RESAMPLES: int = int(PROTOCOL['selection_rule']['bootstrap_resamples'])
GAP_REFERENCE_DRAWS: int = int(PROTOCOL['selection_rule']['gap_reference_draws'])
STABILITY_TIE_BREAK_MIN_ARI: float = float(PROTOCOL['selection_rule']['stability_tie_break_min_ari'])
STABLE_LABEL_THRESHOLD: float = float(PROTOCOL['selection_rule']['stable_label_threshold'])
HIERARCHICAL_TRIGGER_ARI: float = float(PROTOCOL['hierarchical_reporting_rule']['trigger_mean_bootstrap_ari_below'])


def round_floats(obj: Any, decimals: int = FLOAT_PRECISION) -> Any:
    """
    Recursively rounds all floating-point numbers in a data structure to `decimals` places
    for deterministic exports without git-diff jitter.
    """
    if isinstance(obj, float):
        if np.isnan(obj) or np.isinf(obj):
            return None
        return round(float(obj), decimals)
    elif isinstance(obj, (np.floating, np.float32, np.float64)):
        val = float(obj)
        if np.isnan(val) or np.isinf(val):
            return None
        return round(val, decimals)
    elif isinstance(obj, (np.integer, np.int32, np.int64)):
        return int(obj)
    elif isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    elif isinstance(obj, dict):
        return {str(k): round_floats(v, decimals) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [round_floats(v, decimals) for v in obj]
    elif isinstance(obj, np.ndarray):
        return round_floats(obj.tolist(), decimals)
    return obj


def save_json_deterministic(data: Any, filepath: str, indent: int = 4):
    """Saves a JSON file with deterministic 10-decimal float precision."""
    sanitized = round_floats(data, FLOAT_PRECISION)
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(sanitized, f, indent=indent, sort_keys=False)


def save_csv_deterministic(df: pd.DataFrame, filepath: str, index: bool = True):
    """Saves a pandas DataFrame with deterministic 10-decimal float formatting."""
    df_to_save = df.copy()
    num_cols = df_to_save.select_dtypes(include=[np.number]).columns
    df_to_save[num_cols] = df_to_save[num_cols].round(FLOAT_PRECISION)
    df_to_save.to_csv(filepath, index=index, float_format=f'%.{FLOAT_PRECISION}f')


# Step 5: OWID Cross-Check (latest common year verified in EDGAR 1970-2024 & OWID 1990-2023)
OWID_COMMON_YEAR = 2023
OWID_SOURCE_CSV = "ghg-emissions-by-sector.csv"
