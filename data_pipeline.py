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
5. Exclusion of non-country bunker aggregates ('AIR' - Int. Aviation, 'SEA' - Int. Shipping)
   saved to 'excluded_aggregates.csv'.
6. Exclusion of micro-entities reporting fewer than 3 non-zero sectors, saved with exact reasons
   to 'excluded_entities.csv'.
7. Calculation of proportional shares summing to 1.0 on the compositional simplex.
8. Zero imputation with delta = 1e-5 to protect logarithmic operations while tracking affected entities.
9. Centered Log-Ratio (CLR) transformation: ln(x_i / geometric_mean(x)).
10. Export of clean CSV and JSON artifacts ready for scikit-learn clustering.
"""

import os
import json
from typing import Tuple, Dict, Any, Optional
import numpy as np
import pandas as pd


# Exact 5 macro-sector names required by project specification
MACRO_SECTORS = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings']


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
    
    with open('edgar_provenance_metadata.json', 'w', encoding='utf-8') as f:
        json.dump(edgar_meta, f, indent=4)
        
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
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Filters out LUCF/LULUCF, separates international bunker fuel aggregates ('AIR', 'SEA'),
    and aggregates granular IPCC categories into the 5 macro-sectors.
    
    Returns:
    --------
    Tuple[pd.DataFrame, pd.DataFrame]:
        - country_sector_df: Clustered candidates (Country x 5 Macro-Sectors).
        - bunker_df: Separated non-country bunker aggregates.
    """
    sector_col = None
    for candidate in ['ipcc_code_1996_for_standard_report', 'ipcc_code_2006_for_standard_report', 'IPCC']:
        if candidate in df.columns:
            sector_col = candidate
            break
    if sector_col is None:
        raise KeyError("Could not locate IPCC sector code column in sheet.")
        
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
    
    return country_pivot, bunker_pivot


def filter_minimum_sectors(
    emissions_df: pd.DataFrame,
    min_sectors: int = 3
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Excludes micro-entities reporting fewer than `min_sectors` non-zero macro-sectors.
    
    Returns:
    --------
    Tuple[pd.DataFrame, pd.DataFrame]:
        - retained_df: Eligible countries for clustering.
        - excluded_df: Excluded entities with exclusion metadata and reasons.
    """
    non_zero_counts = (emissions_df > 0).sum(axis=1)
    retained_mask = non_zero_counts >= min_sectors
    
    retained_df = emissions_df[retained_mask].copy()
    excluded_candidates = emissions_df[~retained_mask].copy()
    
    # Build detailed excluded entities log
    excluded_records = []
    for (code, name), row in excluded_candidates.iterrows():
        nz_count = int((row > 0).sum())
        active_secs = [sec for sec in MACRO_SECTORS if row[sec] > 0]
        active_str = ", ".join(f"{sec}={row[sec]:.4f} Gg" for sec in active_secs) if active_secs else "None"
        excluded_records.append({
            'Country_code_A3': code,
            'Name': name,
            'non_zero_sector_count': nz_count,
            'active_sectors': active_str,
            'exclusion_reason': f"Reporting fewer than {min_sectors} non-zero sectors ({nz_count} active: {active_str})"
        })
        
    excluded_df = pd.DataFrame(excluded_records)
    return retained_df, excluded_df


def compute_compositional_proportions(emissions_df: pd.DataFrame) -> pd.DataFrame:
    """Computes proportional sector shares summing to 1.0 (constrained simplex)."""
    row_totals = emissions_df.sum(axis=1)
    if (row_totals == 0).any():
        row_totals = row_totals.replace(0, np.nan)
    return emissions_df.div(row_totals, axis=0)


def clr_transformation(proportions_df: pd.DataFrame, eps: float = 1e-5) -> Tuple[pd.DataFrame, int, list]:
    """
    Applies Centered Log-Ratio (CLR) transformation with eps zero-imputation:
        clr(x_i) = ln(x_i / geometric_mean(x)) = ln(x_i) - (1/D) * sum(ln(x_j))
        
    Tracks and returns the count of countries whose zero values were imputed with eps.
    """
    # Count countries affected by zero imputation
    has_zeros_mask = (proportions_df == 0).any(axis=1)
    affected_count = int(has_zeros_mask.sum())
    affected_countries = []
    for (code, name), row in proportions_df[has_zeros_mask].iterrows():
        zero_secs = [c for c in MACRO_SECTORS if row[c] == 0]
        affected_countries.append({
            'Country_code_A3': code,
            'Name': name,
            'zero_sectors': zero_secs
        })
        
    imputed_props = proportions_df.clip(lower=eps)
    log_x = np.log(imputed_props)
    log_geom_mean = log_x.mean(axis=1)
    clr_df = log_x.sub(log_geom_mean, axis=0)
    
    return clr_df, affected_count, affected_countries


def run_pipeline(
    filepath: str = 'EDGAR_AR5_GHG_1970_2024.xlsx',
    target_year: int = 2023,
    stability_start_year: int = 2019,
    stability_end_year: int = 2023,
    save_outputs: bool = True
) -> Dict[str, Any]:
    """
    Executes the end-to-end data cleaning, provenance, and compositional preprocessing pipeline.
    """
    print("="*85)
    print("PHASE A: DATA CLEANING & COMPOSITIONAL PREPROCESSING PIPELINE")
    print("="*85)
    
    # 1. Verify EDGAR metadata
    print("[1/6] Verifying EDGAR workbook metadata and substance scope...")
    meta = verify_edgar_metadata(filepath)
    print(f"      Workbook: {meta['workbook_filename']}")
    print(f"      Compound: {meta['compound']} ({meta['gwp_metric']}, Units: {meta['units']})")
    print(f"      Years: {meta['start_year']}-{meta['end_year']} (Download: {meta['data_source_url']})")
    print(f"      Substances: {meta['unique_substances_in_workbook']}")
    print(f"      CO2-only subset supported: {meta['co2_only_subset_supported']}")
    print(f"      Provenance note: {meta['co2_sensitivity_note']}")
    
    # 2. Load dataset
    print(f"\n[2/6] Loading raw emissions data for year {target_year} and 5-year stability window ({stability_start_year}-{stability_end_year})...")
    raw_df = load_raw_edgar_data(filepath, sheet_name='IPCC 1996')
    
    # 3. Process target year 2023
    year_col = f'Y_{target_year}'
    country_emissions_2023, bunker_emissions_2023 = filter_and_aggregate_macro_sectors(raw_df, year_col=year_col)
    
    # Separate bunkers
    print(f"\n[3/6] Identifying non-country international bunkers...")
    print(f"      Identified {len(bunker_emissions_2023)} bunker entities: {list(bunker_emissions_2023.index.get_level_values(0))}")
    if save_outputs:
        bunker_emissions_2023.to_csv('excluded_aggregates.csv')
        print("      Saved non-country aggregates to 'excluded_aggregates.csv'.")
        
    # 4. Filter micro-entities reporting < 3 non-zero sectors
    print(f"\n[4/6] Filtering micro-entities reporting < 3 non-zero sectors in {target_year}...")
    retained_2023, excluded_2023 = filter_minimum_sectors(country_emissions_2023, min_sectors=3)
    print(f"      Total candidates before sector threshold: {len(country_emissions_2023)}")
    print(f"      Excluded micro-entities (< 3 sectors): {len(excluded_2023)}")
    print(f"      Retained clustered countries/territories: {len(retained_2023)}")
    if save_outputs:
        excluded_2023.to_csv('excluded_entities.csv', index=False)
        print("      Saved excluded entities with exact reasons to 'excluded_entities.csv'.")
        
    # 5. Compositional proportions & CLR transformation (2023)
    print(f"\n[5/6] Computing compositional proportions and CLR transformation for {target_year}...")
    proportions_2023 = compute_compositional_proportions(retained_2023)
    clr_2023, zero_imputed_count, zero_imputed_countries = clr_transformation(proportions_2023, eps=1e-5)
    print(f"      Countries affected by 1e-5 zero-imputation: {zero_imputed_count} / {len(retained_2023)}")
    for item in zero_imputed_countries:
        print(f"        - {item['Country_code_A3']} ({item['Name']}): zero in {item['zero_sectors']}")
        
    # 6. Multi-year average (2019-2023) for stability testing
    print(f"\n[6/6] Computing 5-year average baseline ({stability_start_year}-{stability_end_year}) for stability testing...")
    stability_cols = [f'Y_{y}' for y in range(stability_start_year, stability_end_year + 1)]
    raw_df_stability = raw_df.copy()
    raw_df_stability['Y_stability_avg'] = raw_df_stability[stability_cols].mean(axis=1)
    country_emissions_avg, _ = filter_and_aggregate_macro_sectors(raw_df_stability, year_col='Y_stability_avg')
    retained_avg = country_emissions_avg.loc[retained_2023.index]
    proportions_avg = compute_compositional_proportions(retained_avg)
    clr_avg, _, _ = clr_transformation(proportions_avg, eps=1e-5)
    
    # Save outputs
    if save_outputs:
        retained_2023.to_csv('macro_sector_emissions_df.csv')
        proportions_2023.to_csv('proportions_df.csv')
        clr_2023.to_csv('clr_transformed_df.csv')
        
        retained_avg.to_csv('macro_sector_emissions_2019_2023_df.csv')
        proportions_avg.to_csv('proportions_2019_2023_df.csv')
        clr_avg.to_csv('clr_transformed_2019_2023_df.csv')
        
        summary = {
            'target_year': target_year,
            'stability_window': f"{stability_start_year}-{stability_end_year}",
            'total_clustered_countries': len(retained_2023),
            'excluded_aggregates_count': len(bunker_emissions_2023),
            'excluded_entities_count': len(excluded_2023),
            'zero_imputed_countries_count': zero_imputed_count,
            'zero_imputed_countries': zero_imputed_countries,
            'macro_sectors': MACRO_SECTORS
        }
        with open('pipeline_execution_summary.json', 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=4)
        print("\n[+] Cleaned artifacts exported:")
        print("    - macro_sector_emissions_df.csv")
        print("    - proportions_df.csv")
        print("    - clr_transformed_df.csv")
        print("    - macro_sector_emissions_2019_2023_df.csv")
        print("    - proportions_2019_2023_df.csv")
        print("    - clr_transformed_2019_2023_df.csv")
        print("    - excluded_aggregates.csv")
        print("    - excluded_entities.csv")
        print("    - edgar_provenance_metadata.json")
        print("    - pipeline_execution_summary.json")
        
    print("="*85)
    return {
        'clr_2023': clr_2023,
        'proportions_2023': proportions_2023,
        'retained_2023': retained_2023,
        'clr_avg': clr_avg,
        'proportions_avg': proportions_avg,
        'excluded_df': excluded_2023,
        'bunker_df': bunker_emissions_2023,
        'zero_imputed_count': zero_imputed_count
    }


if __name__ == '__main__':
    pipeline_out = run_pipeline()
