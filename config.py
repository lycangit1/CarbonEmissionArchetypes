# -*- coding: utf-8 -*-
"""
Central Configuration & Deterministic Utility Module for CarbonEmissionArchetypes
Stores all seeds, thresholds, and deterministic rounding helpers.
"""

import os
import json
import numpy as np
import pandas as pd
from typing import Any

CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'pipeline_config.json')

if os.path.exists(CONFIG_PATH):
    with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
        CONFIG = json.load(f)
else:
    CONFIG = {
        "random_seed": 42,
        "bootstrap_runs": 50,
        "mean_ari_warning_threshold": 0.7,
        "country_stability_unstable_threshold": 0.6,
        "selection_rules": {
            "rule1_min_cluster_size": 5,
            "rule1_max_noise_share": 0.10,
            "rule2_max_largest_cluster_share": 0.60
        },
        "sensitivity_analysis": {
            "zero_imputation_epsilons": [1e-5, 1e-4, 1e-3]
        },
        "float_precision": 10,
        "target_year": 2023,
        "stability_window": {
            "start_year": 2019,
            "end_year": 2023
        },
        "macro_sectors": ["Energy", "Industry", "Transport", "Agriculture", "Buildings"]
    }

RANDOM_SEED = CONFIG.get("random_seed", 42)
BOOTSTRAP_RUNS = CONFIG.get("bootstrap_runs", 50)
MEAN_ARI_WARNING_THRESHOLD = CONFIG.get("mean_ari_warning_threshold", 0.7)
COUNTRY_STABILITY_UNSTABLE_THRESHOLD = CONFIG.get("country_stability_unstable_threshold", 0.6)
RULE1_MIN_CLUSTER_SIZE = CONFIG.get("selection_rules", {}).get("rule1_min_cluster_size", 5)
RULE1_MAX_NOISE_SHARE = CONFIG.get("selection_rules", {}).get("rule1_max_noise_share", 0.10)
RULE2_MAX_LARGEST_CLUSTER_SHARE = CONFIG.get("selection_rules", {}).get("rule2_max_largest_cluster_share", 0.60)
ZERO_IMPUTATION_EPSILONS = CONFIG.get("sensitivity_analysis", {}).get("zero_imputation_epsilons", [1e-5, 1e-4, 1e-3])
FLOAT_PRECISION = CONFIG.get("float_precision", 10)
MACRO_SECTORS = CONFIG.get("macro_sectors", ["Energy", "Industry", "Transport", "Agriculture", "Buildings"])


def round_floats(obj: Any, decimals: int = FLOAT_PRECISION) -> Any:
    """
    Recursively rounds all floating-point numbers in a data structure to `decimals` places
    to eliminate git-diff float jitter.
    """
    if isinstance(obj, float):
        if np.isnan(obj) or np.isinf(obj):
            return obj
        return round(float(obj), decimals)
    elif isinstance(obj, (np.floating, np.float32, np.float64)):
        val = float(obj)
        if np.isnan(val) or np.isinf(val):
            return val
        return round(val, decimals)
    elif isinstance(obj, (np.integer, np.int32, np.int64)):
        return int(obj)
    elif isinstance(obj, dict):
        return {str(k): round_floats(v, decimals) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [round_floats(v, decimals) for v in obj]
    elif isinstance(obj, np.ndarray):
        return round_floats(obj.tolist(), decimals)
    return obj


def save_json_deterministic(data: Any, filepath: str, indent: int = 4):
    """Saves a JSON file with deterministic 10-decimal floating point precision."""
    sanitized = round_floats(data, FLOAT_PRECISION)
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(sanitized, f, indent=indent, sort_keys=False)


def save_csv_deterministic(df: pd.DataFrame, filepath: str, index: bool = True):
    """Saves a pandas DataFrame with deterministic 10-decimal float format."""
    df_to_save = df.copy()
    num_cols = df_to_save.select_dtypes(include=[np.number]).columns
    df_to_save[num_cols] = df_to_save[num_cols].round(FLOAT_PRECISION)
    df_to_save.to_csv(filepath, index=index, float_format=f'%.{FLOAT_PRECISION}f')
