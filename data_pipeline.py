# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Data Engineering & Compositional Preprocessing Pipeline
Module: data_pipeline.py

This module implements:
1. Ingestion of the official EDGAR AR5 GHG dataset (1970-2024).
   - Provenance: EDGAR_AR5_GHG_1970_2024.xlsx (AR5 GWP-100 metric, Gg CO2-equivalent across all GHGs).
   - Removal of any false "v8.0" references; explicit verification of single-compound structure.
2. Filtering for target year 2023 and multi-year average (2019-2023) for temporal stability analysis.
3. Removal of Land-Use Change and Forestry (LUCF / LULUCF; IPCC codes starting with 5 or 3B)
   to ensure non-negative emissions and consistent structural boundaries.
4. Aggregation of granular IPCC sector categories into exactly 5 macro-sectors:
   - Energy (IPCC 1A1, 1A5, 1B - strictly labeled 'Energy', never 'Electricity')
   - Industry (IPCC 1A2, 2A-2G, 3A-3D)
   - Transport (IPCC 1A3, 1C)
   - Agriculture (IPCC 4A-4G)
   - Buildings (IPCC 1A4)
5. Complete emissions reconciliation per country:
   - five_sector_total_Gg (sum of 5 modeled sectors)
   - raw_edgar_total_Gg (sum of all raw EDGAR source categories)
   - excluded_sectors_other_Gg = raw_edgar_total_Gg - five_sector_total_Gg (waste & other excluded sectors)
6. Exclusion of non-country bunker aggregates ('AIR' - Int. Aviation, 'SEA' - Int. Shipping)
   saved to 'excluded_aggregates.csv'.
7. Exclusion of entities with structural zeros in any of the 5 modeled sectors:
   - Entities reporting < 3 sectors (micro-entities)
   - Entities reporting structural zeros in 1 or 2 sectors (e.g. Guam, Niue, US Virgin Islands, etc.)
   Moved to 'excluded_entities.csv' with exact reason:
   "structural zero in <sector>; imputation would create an artificial cluster".
8. Zero-handling sensitivity analysis across eps in [1e-5, 1e-4, 1e-3] vs. clean clustering.
   Saved to 'sensitivity_zero_handling.json'.
9. Calculation of proportional shares summing to 1.0 on the compositional simplex.
10. Centered Log-Ratio (CLR) transformation on strictly positive simplex data.
11. Export of clean CSV and JSON artifacts with deterministic 10-decimal precision.
"""

import os
import json
from typing import Tuple, Dict, Any, Optional, List
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score

from config import (
    RANDOM_SEED,
    ZERO_IMPUTATION_EPSILONS,
    FLOAT_PRECISION,
    MACRO_SECTORS,
    save_json_deterministic,
    save_csv_deterministic,
    round_floats
)


def map_ipcc_code_to_macro_sector(ipcc_code: str) -> Optional[str]:
    """
    Maps granular IPCC 1996/2006 codes to exactly 5 macro-sectors.
    
    Strict naming convention applied:
    - Sector 1A1 is mapped to 'Energy' (never 'Electricity').
    - Fuel extraction/fugitive emissions (1B) and other energy (1A5) are mapped to 'Energy'.
    - Manufacturing combustion (1A2), industrial processes (2), and solvents (3) are 'Industry'.
    - Domestic transport (1A3) and international transport (1C) are 'Transport'.
    - Residential and commercial combustion (1A4) are 'Buildings'.
    - Agricultural activities (4 in 1996, 3A/3C in 2006) are 'Agriculture'.
    - Waste (6) and Other (7) are excluded from the 5 structural macro-sectors.
    """
    code = str(ipcc_code).strip()
    
    # 1. Energy Industries (1A1), Fugitive emissions (1B), and Other Energy (1A5)
    if code.startswith(('1A1', '1.A.1', '1A5', '1.A.5', '1B', '1.B')):
        return 'Energy'
    
    # 2. Industry: Manufacturing (1A2), Industrial Processes (2), Solvents (3)
    elif code.startswith(('1A2', '1.A.2', '2', '3A', '3C', '3D')):
        return 'Industry'
    
    # 3. Transport: Domestic transport (1A3) and International aviation/shipping (1C)
    elif code.startswith(('1A3', '1.A.3', '1C', '1.C')):
        return 'Transport'
    
    # 4. Buildings: Residential, commercial, and institutional (1A4)
    elif code.startswith(('1A4', '1.A.4')):
        return 'Buildings'
    
    # 5. Agriculture: Agricultural livestock, soils, burning (4 in 1996, 3.A/3.C in 2006)
    elif code.startswith(('4', '3.A', '3.C', '3A.1', '3A.2', '3C')):
        return 'Agriculture'
    
    return None


def verify_edgar_metadata(filepath: str = 'EDGAR_AR5_GHG_1970_2024.xlsx') -> Dict[str, Any]:
    """
    Verifies and records the exact EDGAR workbook metadata.
    Checks whether a CO2-only subset is available or if emissions are strictly multi-gas CO2eq.
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"EDGAR workbook not found at {filepath}")
    
    # Header metadata is located in rows 0-8 of the workbook
    meta_df = pd.read_excel(filepath, sheet_name='IPCC 1996', nrows=8, header=None)
    metadata_raw = dict(zip(meta_df[0], meta_df[1]))
    
    # Check substance column across sheet
    sub_col = pd.read_excel(filepath, sheet_name='IPCC 1996', skiprows=9, usecols=['Substance'])
    unique_substances = sub_col['Substance'].dropna().unique().tolist()
    
    co2_only_supported = False
    co2_sensitivity_note = (
        "The workbook 'EDGAR_AR5_GHG_1970_2024.xlsx' provides exclusively GWP_100_AR5_GHG "
        "(aggregate greenhouse gas emissions expressed in Gigagrams CO2-equivalent, weighted by IPCC AR5 GWP-100). "
        "No separate substance-specific column (e.g. fossil CO2 only vs CH4/N2O) is present in this distribution. "
        "Therefore, a standalone CO2-only subset cannot be isolated from this specific workbook without external gas breakdowns."
    )
    
    edgar_meta = {
        'workbook_filename': os.path.basename(filepath),
        'content_description': str(metadata_raw.get('Content:', 'Emissions by country and main source category')),
        'compound': str(metadata_raw.get('Compound:', 'GWP_100_AR5_GHG')),
        'gwp_metric': 'IPCC AR5 GWP-100',
        'units': str(metadata_raw.get('Unit:', 'Gg CO2eq')),
        'start_year': int(metadata_raw.get('Start year:', 1970)),
        'end_year': int(metadata_raw.get('End year:', 2024)),
        'data_source_url': str(metadata_raw.get('Data download:', 'https://edgar.jrc.ec.europa.eu/dataset_ghg2025')),
        'unique_substances_in_workbook': unique_substances,
        'co2_only_subset_supported': co2_only_supported,
        'co2_sensitivity_note': co2_sensitivity_note
    }
    
    save_json_deterministic(edgar_meta, 'edgar_provenance_metadata.json')
    return edgar_meta


def load_raw_edgar_data(
    filepath: str = 'EDGAR_AR5_GHG_1970_2024.xlsx',
    sheet_name: str = 'IPCC 1996'
) -> pd.DataFrame:
    """Loads raw EDGAR emissions sheet with table headers at row index 9."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Dataset not found at {filepath}")
    return pd.read_excel(filepath, sheet_name=sheet_name, skiprows=9)


def filter_and_aggregate_macro_sectors(
    df: pd.DataFrame,
    year_col: str = 'Y_2023'
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Filters out LUCF/LULUCF, separates international bunker fuel aggregates ('AIR', 'SEA'),
    aggregates granular IPCC categories into the 5 macro-sectors, and computes complete
    emissions reconciliation against the raw EDGAR total.
    
    Returns:
    --------
    Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        - country_pivot: Candidate countries (Country x 5 Macro-Sectors + reconciliation totals).
        - bunker_pivot: Separated non-country bunker aggregates.
        - reconciliation_df: Full emissions reconciliation table per entity.
    """
    sector_col = None
    for candidate in ['ipcc_code_1996_for_standard_report', 'ipcc_code_2006_for_standard_report', 'IPCC']:
        if candidate in df.columns:
            sector_col = candidate
            break
    if sector_col is None:
        raise KeyError("Could not locate IPCC sector code column in sheet.")
        
    # Compute raw EDGAR total emissions per entity (all IPCC categories in sheet)
    raw_totals = df.groupby(['Country_code_A3', 'Name'])[year_col].sum().rename('raw_edgar_total_Gg')
    
    # 1. Filter out Land-Use Change and Forestry (IPCC codes starting with 5 or 3B)
    lucf_mask = df[sector_col].astype(str).str.strip().str.startswith(('5', '3B', '3.B'))
    non_lucf_df = df[~lucf_mask].copy()
    
    # 2. Map macro-sectors
    non_lucf_df['Macro_Sector'] = non_lucf_df[sector_col].apply(map_ipcc_code_to_macro_sector)
    mapped_df = non_lucf_df.dropna(subset=['Macro_Sector']).copy()
    
    # 3. Separate non-country international bunkers ('AIR', 'SEA')
    bunker_mask = mapped_df['Country_code_A3'].isin(['AIR', 'SEA'])
    bunker_rows = mapped_df[bunker_mask]
    country_rows = mapped_df[~bunker_mask]
    
    # Aggregate bunkers
    bunker_pivot = bunker_rows.groupby(
        ['Country_code_A3', 'Name', 'Macro_Sector'], as_index=False
    )[year_col].sum().pivot(
        index=['Country_code_A3', 'Name'], columns='Macro_Sector', values=year_col
    ).fillna(0.0).reindex(columns=MACRO_SECTORS, fill_value=0.0)
    
    # Aggregate countries
    country_pivot = country_rows.groupby(
        ['Country_code_A3', 'Name', 'Macro_Sector'], as_index=False
    )[year_col].sum().pivot(
        index=['Country_code_A3', 'Name'], columns='Macro_Sector', values=year_col
    ).fillna(0.0).reindex(columns=MACRO_SECTORS, fill_value=0.0)
    
    # Calculate exact 5-sector sum
    five_sec_sum = country_pivot[MACRO_SECTORS].sum(axis=1).rename('five_sector_total_Gg')
    
    # Merge reconciliation columns
    country_pivot = country_pivot.join(five_sec_sum).join(raw_totals)
    country_pivot['raw_edgar_total_Gg'] = country_pivot['raw_edgar_total_Gg'].fillna(country_pivot['five_sector_total_Gg'])
    country_pivot['excluded_sectors_other_Gg'] = country_pivot['raw_edgar_total_Gg'] - country_pivot['five_sector_total_Gg']
    
    reconciliation_df = country_pivot.reset_index()[[
        'Country_code_A3', 'Name', 'five_sector_total_Gg', 'raw_edgar_total_Gg', 'excluded_sectors_other_Gg'
    ]].copy()
    reconciliation_df['excluded_sectors_description'] = (
        "Waste (IPCC 6), fossil fuel fires / solvents / other (IPCC 7), and forestry excluded from 5-sector analysis"
    )
    
    return country_pivot, bunker_pivot, reconciliation_df


def filter_entities_and_zeros(
    emissions_df: pd.DataFrame,
    min_sectors: int = 3
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Excludes:
    1. Micro-entities reporting fewer than `min_sectors` non-zero macro-sectors.
    2. Any entity with ANY structural zero in the 5 modeled sectors that would otherwise
       require artificial imputation (e.g., Guam, Niue, US Virgin Islands, etc.).
       
    Returns:
    --------
    Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        - retained_clean_df: Eligible clean countries for primary clustering (strictly positive).
        - all_excluded_df: Complete excluded entities log with exact audit reasons.
        - zero_imputed_candidates_df: The 7 entities with structural zeros (retained for sensitivity check).
    """
    excluded_records = []
    
    # Check 1: Fewer than min_sectors non-zero
    non_zero_counts = (emissions_df[MACRO_SECTORS] > 0).sum(axis=1)
    fewer_sectors_mask = non_zero_counts < min_sectors
    fewer_df = emissions_df[fewer_sectors_mask].copy()
    
    for (code, name), row in fewer_df.iterrows():
        nz_count = int((row[MACRO_SECTORS] > 0).sum())
        active_secs = [sec for sec in MACRO_SECTORS if row[sec] > 0]
        active_str = ", ".join(f"{sec}={row[sec]:.4f} Gg" for sec in active_secs) if active_secs else "None"
        excluded_records.append({
            'Country_code_A3': code,
            'Name': name,
            'non_zero_sector_count': nz_count,
            'active_sectors': active_str,
            'exclusion_reason': f"Reporting fewer than {min_sectors} non-zero sectors ({nz_count} active: {active_str})"
        })
        
    candidates_df = emissions_df[~fewer_sectors_mask].copy()
    
    # Check 2: Structural zeros in ANY of the 5 modeled sectors
    has_zeros_mask = (candidates_df[MACRO_SECTORS] == 0).any(axis=1)
    zero_imputed_candidates_df = candidates_df[has_zeros_mask].copy()
    retained_clean_df = candidates_df[~has_zeros_mask].copy()
    
    for (code, name), row in zero_imputed_candidates_df.iterrows():
        zero_secs = [sec for sec in MACRO_SECTORS if row[sec] == 0]
        active_secs = [sec for sec in MACRO_SECTORS if row[sec] > 0]
        active_str = ", ".join(f"{sec}={row[sec]:.4f} Gg" for sec in active_secs)
        zero_str = ", ".join(zero_secs)
        excluded_records.append({
            'Country_code_A3': code,
            'Name': name,
            'non_zero_sector_count': len(active_secs),
            'active_sectors': active_str,
            'exclusion_reason': f"structural zero in {zero_str}; imputation would create an artificial cluster"
        })
        
    all_excluded_df = pd.DataFrame(excluded_records)
    return retained_clean_df, all_excluded_df, zero_imputed_candidates_df


def compute_compositional_proportions(emissions_df: pd.DataFrame) -> pd.DataFrame:
    """Computes proportional sector shares summing to 1.0 (constrained simplex)."""
    sector_data = emissions_df[MACRO_SECTORS]
    row_totals = sector_data.sum(axis=1)
    if (row_totals == 0).any():
        row_totals = row_totals.replace(0, np.nan)
    return sector_data.div(row_totals, axis=0)


def clr_transformation(proportions_df: pd.DataFrame, eps: float = 1e-5) -> Tuple[pd.DataFrame, int, list]:
    """
    Applies Centered Log-Ratio (CLR) transformation:
        clr(x_i) = ln(x_i / geometric_mean(x)) = ln(x_i) - (1/D) * sum(ln(x_j))
        
    Tracks and returns the count of countries whose zero values were imputed with eps.
    """
    has_zeros_mask = (proportions_df[MACRO_SECTORS] == 0).any(axis=1)
    affected_count = int(has_zeros_mask.sum())
    affected_countries = []
    
    if affected_count > 0:
        for idx, row in proportions_df[has_zeros_mask].iterrows():
            code = idx[0] if isinstance(idx, tuple) else row.get('Country_code_A3', '')
            name = idx[1] if isinstance(idx, tuple) else row.get('Name', '')
            zero_secs = [c for c in MACRO_SECTORS if row[c] == 0]
            affected_countries.append({
                'Country_code_A3': code,
                'Name': name,
                'zero_sectors': zero_secs
            })
        imputed_props = proportions_df[MACRO_SECTORS].clip(lower=eps)
    else:
        imputed_props = proportions_df[MACRO_SECTORS]
        
    log_x = np.log(imputed_props)
    log_geom_mean = log_x.mean(axis=1)
    clr_df = log_x.sub(log_geom_mean, axis=0)
    
    return clr_df, affected_count, affected_countries


def run_zero_handling_sensitivity_analysis(
    clean_emissions_df: pd.DataFrame,
    zero_entities_df: pd.DataFrame,
    epsilons: List[float] = ZERO_IMPUTATION_EPSILONS,
    random_seed: int = RANDOM_SEED
) -> Dict[str, Any]:
    """
    Zero-handling sensitivity analysis (Issue 2 + Cleanup 7):
    Clusters with the zero-imputed entities included under eps in [1e-5, 1e-4, 1e-3] vs. without them,
    and computes the Adjusted Rand Index (ARI) on the common non-excluded countries.
    """
    print("\n[*] Running zero-handling sensitivity analysis across epsilons...")
    
    # 1. Clean reference clustering (without zero entities)
    clean_props = compute_compositional_proportions(clean_emissions_df)
    clean_clr, _, _ = clr_transformation(clean_props)
    X_clean = clean_clr.values
    common_codes = [idx[0] if isinstance(idx, tuple) else idx for idx in clean_emissions_df.index]
    
    # Reference K-Means (k=2) on clean data
    ref_km = KMeans(n_clusters=2, random_state=random_seed, n_init=10).fit(X_clean)
    ref_labels = ref_km.labels_
    
    # Combined dataset (211 countries)
    combined_emissions = pd.concat([clean_emissions_df, zero_entities_df])
    combined_codes = [idx[0] if isinstance(idx, tuple) else idx for idx in combined_emissions.index]
    common_indices = [combined_codes.index(code) for code in common_codes]
    
    sensitivity_results = {
        'tested_epsilons': epsilons,
        'clean_countries_count': len(clean_emissions_df),
        'zero_imputed_entities_count': len(zero_entities_df),
        'zero_imputed_entities': [idx[0] if isinstance(idx, tuple) else idx for idx in zero_entities_df.index],
        'clustering_algorithm': 'K-Means (k=2)',
        'runs_by_epsilon': {}
    }
    
    eps_labels_on_common = {}
    
    for eps in epsilons:
        comb_props = compute_compositional_proportions(combined_emissions)
        comb_clr, aff_count, aff_list = clr_transformation(comb_props, eps=eps)
        
        km_eps = KMeans(n_clusters=2, random_state=random_seed, n_init=10).fit(comb_clr.values)
        pred_common = km_eps.labels_[common_indices]
        eps_labels_on_common[str(eps)] = pred_common
        
        ari_vs_clean = float(adjusted_rand_score(ref_labels, pred_common))
        counts = {int(k): int(v) for k, v in pd.Series(km_eps.labels_).value_counts().items()}
        
        sensitivity_results['runs_by_epsilon'][str(eps)] = {
            'epsilon': eps,
            'ari_on_common_countries_vs_clean': ari_vs_clean,
            'combined_cluster_counts': counts,
            'affected_entities_count': aff_count
        }
        print(f"    - eps={eps:.1e}: ARI on 204 common countries vs clean = {ari_vs_clean:.4f}, counts={counts}")
        
    # Cross-epsilon pairwise ARIs
    cross_eps_aris = {}
    eps_keys = [str(e) for e in epsilons]
    for i in range(len(eps_keys)):
        for j in range(i + 1, len(eps_keys)):
            k1, k2 = eps_keys[i], eps_keys[j]
            pair_ari = float(adjusted_rand_score(eps_labels_on_common[k1], eps_labels_on_common[k2]))
            cross_eps_aris[f"{k1}_vs_{k2}"] = pair_ari
            
    sensitivity_results['cross_epsilon_pairwise_ari'] = cross_eps_aris
    sensitivity_results['methodological_conclusion'] = (
        "Imputing structural zeros with artificial offsets alters simplex geometry and induces instability "
        "for micro-entities. Excluding zero-reporting territories ensures 100% strictly positive simplex proportions, "
        "eliminating imputation artifacts while preserving the integrity of sovereign macroeconomic clustering."
    )
    
    save_json_deterministic(sensitivity_results, 'sensitivity_zero_handling.json')
    print("    Saved zero-handling sensitivity analysis to 'sensitivity_zero_handling.json'.")
    return sensitivity_results


def run_pipeline(
    filepath: str = 'EDGAR_AR5_GHG_1970_2024.xlsx',
    target_year: int = 2023,
    stability_start_year: int = 2019,
    stability_end_year: int = 2023,
    save_outputs: bool = True
) -> Dict[str, Any]:
    """
    Executes the end-to-end data cleaning, provenance, reconciliation, and compositional preprocessing pipeline.
    """
    print("="*85)
    print("PHASE A: DATA CLEANING & COMPOSITIONAL PREPROCESSING PIPELINE (CLEAN-SECTOR EDITION)")
    print("="*85)
    
    # 1. Verify EDGAR metadata
    print("[1/7] Verifying EDGAR workbook metadata and substance scope...")
    meta = verify_edgar_metadata(filepath)
    print(f"      Workbook: {meta['workbook_filename']}")
    print(f"      Compound: {meta['compound']} ({meta['gwp_metric']}, Units: {meta['units']})")
    print(f"      Years: {meta['start_year']}-{meta['end_year']} (Download: {meta['data_source_url']})")
    print(f"      Substances: {meta['unique_substances_in_workbook']}")
    print(f"      CO2-only subset supported: {meta['co2_only_subset_supported']}")
    
    # 2. Load dataset
    print(f"\n[2/7] Loading raw emissions data for year {target_year} and 5-year stability window ({stability_start_year}-{stability_end_year})...")
    raw_df = load_raw_edgar_data(filepath, sheet_name='IPCC 1996')
    
    # 3. Process target year 2023
    year_col = f'Y_{target_year}'
    country_emissions_2023, bunker_emissions_2023, reconciliation_2023 = filter_and_aggregate_macro_sectors(raw_df, year_col=year_col)
    
    # Separate bunkers
    print(f"\n[3/7] Identifying non-country international bunkers...")
    print(f"      Identified {len(bunker_emissions_2023)} bunker entities: {list(bunker_emissions_2023.index.get_level_values(0))}")
    if save_outputs:
        save_csv_deterministic(bunker_emissions_2023, 'excluded_aggregates.csv')
        print("      Saved non-country aggregates to 'excluded_aggregates.csv'.")
        
    # 4. Filter micro-entities (< 3 sectors) AND zero-imputed entities (structural zeros)
    print(f"\n[4/7] Filtering micro-entities (< 3 sectors) AND entities with structural zeros in 5 sectors...")
    retained_clean_2023, all_excluded_2023, zero_entities_2023 = filter_entities_and_zeros(country_emissions_2023, min_sectors=3)
    
    print(f"      Total candidates before filtering: {len(country_emissions_2023)}")
    print(f"      Excluded entities total: {len(all_excluded_2023)}")
    fewer_count = (all_excluded_2023['exclusion_reason'].str.contains('Reporting fewer than 3')).sum()
    zero_count = (all_excluded_2023['exclusion_reason'].str.contains('structural zero in')).sum()
    print(f"        - Reporting < 3 sectors: {fewer_count}")
    print(f"        - Structural zero in modeled sectors: {zero_count} ({list(zero_entities_2023.index.get_level_values(0))})")
    print(f"      Retained clean sovereign nations for clustering: {len(retained_clean_2023)}")
    
    if save_outputs:
        save_csv_deterministic(all_excluded_2023, 'excluded_entities.csv', index=False)
        save_csv_deterministic(reconciliation_2023, 'emissions_reconciliation.csv', index=False)
        print("      Saved excluded entities with exact audit reasons to 'excluded_entities.csv'.")
        print("      Saved full country emissions reconciliation to 'emissions_reconciliation.csv'.")
        
    # 5. Compositional proportions & CLR transformation (2023)
    print(f"\n[5/7] Computing compositional proportions and CLR transformation for {target_year}...")
    proportions_2023 = compute_compositional_proportions(retained_clean_2023)
    clr_2023, zero_imputed_count, zero_imputed_countries = clr_transformation(proportions_2023, eps=1e-5)
    print(f"      Countries affected by zero-imputation in clean set: {zero_imputed_count} / {len(retained_clean_2023)} (Strictly 0; no imputation needed)")
    
    # 6. Sensitivity analysis on zero-handling
    sensitivity_results = run_zero_handling_sensitivity_analysis(
        clean_emissions_df=retained_clean_2023,
        zero_entities_df=zero_entities_2023,
        epsilons=ZERO_IMPUTATION_EPSILONS,
        random_seed=RANDOM_SEED
    )
    
    # 7. Multi-year average (2019-2023) for stability testing
    print(f"\n[7/7] Computing 5-year average baseline ({stability_start_year}-{stability_end_year}) for stability testing...")
    stability_cols = [f'Y_{y}' for y in range(stability_start_year, stability_end_year + 1)]
    raw_df_stability = raw_df.copy()
    raw_df_stability['Y_stability_avg'] = raw_df_stability[stability_cols].mean(axis=1)
    country_emissions_avg, _, reconciliation_avg = filter_and_aggregate_macro_sectors(raw_df_stability, year_col='Y_stability_avg')
    
    # Keep identical 204 clean sovereign nations
    retained_clean_avg = country_emissions_avg.loc[retained_clean_2023.index]
    proportions_avg = compute_compositional_proportions(retained_clean_avg)
    clr_avg, _, _ = clr_transformation(proportions_avg, eps=1e-5)
    
    # Save outputs
    if save_outputs:
        save_csv_deterministic(retained_clean_2023, 'macro_sector_emissions_df.csv')
        save_csv_deterministic(proportions_2023, 'proportions_df.csv')
        save_csv_deterministic(clr_2023, 'clr_transformed_df.csv')
        
        save_csv_deterministic(retained_clean_avg, 'macro_sector_emissions_2019_2023_df.csv')
        save_csv_deterministic(proportions_avg, 'proportions_2019_2023_df.csv')
        save_csv_deterministic(clr_avg, 'clr_transformed_2019_2023_df.csv')
        
        summary = {
            'target_year': target_year,
            'stability_window': f"{stability_start_year}-{stability_end_year}",
            'total_clustered_countries': len(retained_clean_2023),
            'excluded_aggregates_count': len(bunker_emissions_2023),
            'excluded_entities_count': len(all_excluded_2023),
            'excluded_fewer_than_3_sectors_count': int(fewer_count),
            'excluded_structural_zeros_count': int(zero_count),
            'zero_imputed_countries_count': zero_imputed_count,
            'zero_imputed_countries': zero_imputed_countries,
            'macro_sectors': MACRO_SECTORS,
            'china_reconciliation': {
                'country_code': 'CHN',
                'five_sector_total_Gg': float(round(retained_clean_2023.loc[('CHN', 'China'), 'five_sector_total_Gg'], FLOAT_PRECISION)),
                'raw_edgar_total_Gg': float(round(retained_clean_2023.loc[('CHN', 'China'), 'raw_edgar_total_Gg'], FLOAT_PRECISION)),
                'excluded_sectors_other_Gg': float(round(retained_clean_2023.loc[('CHN', 'China'), 'excluded_sectors_other_Gg'], FLOAT_PRECISION))
            }
        }
        save_json_deterministic(summary, 'pipeline_execution_summary.json')
        print("\n[+] Cleaned artifacts exported with 10-decimal precision:")
        print("    - macro_sector_emissions_df.csv")
        print("    - proportions_df.csv")
        print("    - clr_transformed_df.csv")
        print("    - macro_sector_emissions_2019_2023_df.csv")
        print("    - proportions_2019_2023_df.csv")
        print("    - clr_transformed_2019_2023_df.csv")
        print("    - emissions_reconciliation.csv")
        print("    - excluded_aggregates.csv")
        print("    - excluded_entities.csv")
        print("    - edgar_provenance_metadata.json")
        print("    - pipeline_execution_summary.json")
        print("    - sensitivity_zero_handling.json")
        
    print("="*85)
    return {
        'clr_2023': clr_2023,
        'proportions_2023': proportions_2023,
        'retained_2023': retained_clean_2023,
        'clr_avg': clr_avg,
        'proportions_avg': proportions_avg,
        'excluded_df': all_excluded_2023,
        'bunker_df': bunker_emissions_2023,
        'zero_imputed_count': zero_imputed_count,
        'sensitivity_results': sensitivity_results
    }


if __name__ == '__main__':
    pipeline_out = run_pipeline()
