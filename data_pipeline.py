# -*- coding: utf-8 -*-
"""
Global Carbon Emission Archetypes - Data Engineering & Sub-Sector CoDa Pipeline
Module: data_pipeline.py

Implements Step 1 of the Frozen Protocol (protocol.json):
1. Ingestion of EDGAR_AR5_GHG_1970_2024.xlsx (sheet 'IPCC 1996', units Gg CO2e, AR5 GWP-100).
2. Mapping of 58 IPCC 1996 granular source codes into 18 domain sub-sectors.
   Excludes IPCC 5 (land-use), 7 (other), and 1C (international bunkers).
3. Applies >= 20% countries at >= 1% share feature rule in code, merging below-threshold
   sub-sectors into 'Other' and exporting 'feature_selection_report.json'.
4. Excludes AIR, SEA, and any entity with < 6 non-zero kept features after merging,
   logging all exclusions with exact audit reasons to 'excluded_entities.csv'.
5. Applies compositional multiplicative zero replacement (Martin-Fernandez et al., 2003)
   with epsilon from config.py, recording exact zero-replacement counts per feature.
6. Computes Centered Log-Ratio (CLR, primary) and Isometric Log-Ratio (ILR via Helmert basis,
   sanity check only — sharing identical pairwise Euclidean distances with CLR).
7. Reconciles exact modeled_subsector_total_Gg, raw_edgar_total_Gg, and excluded_sectors_other_Gg
   in 'emissions_reconciliation.csv'.
8. Exports legacy 5-sector proportions for Step 7 baseline comparison ('legacy_5sector_proportions.csv')
   and 2019-2023 5-year average CLR features for temporal stability validation.
"""

import os
from typing import Tuple, Dict, Any, Optional, List
import numpy as np
import pandas as pd

from config import (
    WORKBOOK_FILENAME,
    SHEET_NAME,
    PRIMARY_YEAR,
    TEMPORAL_WINDOW,
    UNITS_LABEL,
    EXCLUDED_IPCC_PREFIXES,
    KEEP_MIN_COUNTRY_FRACTION,
    KEEP_MIN_SHARE_THRESHOLD,
    MERGE_TARGET_NAME,
    LEGACY_MACRO_SECTORS,
    EXCLUDE_AGGREGATES,
    MIN_NONZERO_KEPT_FEATURES,
    DEFAULT_ZERO_EPSILON,
    FLOAT_PRECISION,
    save_json_deterministic,
    save_csv_deterministic,
    round_floats
)


def map_ipcc_1996_to_subsector(ipcc_code: str) -> Optional[str]:
    """
    Maps granular IPCC 1996 codes to the 18 protocol sub-sectors.
    Excludes IPCC 5 (land-use), 7 (other), and 1C (international bunkers).
    """
    c = str(ipcc_code).strip()
    if c.startswith(EXCLUDED_IPCC_PREFIXES) or c.startswith(('1.C',)):
        return None
    if c == '1A1a':
        return 'Power & heat'
    if c in ('1A1bc', '1A5'):
        return 'Other energy industries'
    if c == '1B1':
        return 'Coal mining'
    if c == '1B2':
        return 'Oil & gas fugitive'
    if c == '1A2':
        return 'Industry fuel use'
    if c.startswith('2A'):
        return 'Minerals'
    if c == '2B':
        return 'Chemicals'
    if c == '2C':
        return 'Metals'
    if c.startswith(('2D', '2E', '2F', '2G', '3')):
        return 'Other industrial processes/products'
    if c.startswith('1A3b'):
        return 'Road transport'
    if c == '1A3a':
        return 'Aviation (domestic)'
    if c in ('1A3c', '1A3d', '1A3e'):
        return 'Other transport'
    if c == '1A4':
        return 'Buildings & other'
    if c == '4A':
        return 'Livestock'
    if c == '4C':
        return 'Rice'
    if c.startswith('4D'):
        return 'Soils'
    if c in ('4B', '4E', '4F', '4G'):
        return 'Other agriculture'
    if c.startswith('6'):
        return 'Waste'
    return None


def map_ipcc_to_legacy_5sector(ipcc_code: str) -> Optional[str]:
    """Maps IPCC 1996 codes to the legacy 5 macro-sectors for the Step 7 baseline comparison."""
    c = str(ipcc_code).strip()
    if c.startswith(('5', '7', '1C', '1.C')):
        return None
    if c.startswith(('1A1', '1A5', '1B')):
        return 'Energy'
    if c.startswith(('1A2', '2', '3')):
        return 'Industry'
    if c.startswith('1A3'):
        return 'Transport'
    if c.startswith('1A4'):
        return 'Buildings'
    if c.startswith('4'):
        return 'Agriculture'
    return None


def verify_edgar_metadata(filepath: str = WORKBOOK_FILENAME) -> Dict[str, Any]:
    """Verifies EDGAR workbook metadata and exports provenance JSON."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"EDGAR workbook not found at {filepath}")

    meta_df = pd.read_excel(filepath, sheet_name=SHEET_NAME, nrows=8, header=None)
    metadata_raw = dict(zip(meta_df[0], meta_df[1]))

    sub_col = pd.read_excel(filepath, sheet_name=SHEET_NAME, skiprows=9, usecols=['Substance'])
    unique_substances = sub_col['Substance'].dropna().unique().tolist()

    edgar_meta = {
        'workbook_filename': os.path.basename(filepath),
        'sheet_name': SHEET_NAME,
        'content_description': str(metadata_raw.get('Content:', 'Emissions by country and main source category')),
        'compound': str(metadata_raw.get('Compound:', 'GWP_100_AR5_GHG')),
        'gwp_metric': 'IPCC AR5 GWP-100',
        'units': str(metadata_raw.get('Unit:', 'Gg CO2eq')),
        'start_year': int(metadata_raw.get('Start year:', 1970)),
        'end_year': int(metadata_raw.get('End year:', 2024)),
        'data_source_url': str(metadata_raw.get('Data download:', 'https://edgar.jrc.ec.europa.eu/dataset_ghg2025')),
        'unique_substances_in_workbook': unique_substances,
        'co2_only_subset_supported': False,
        'co2_sensitivity_note': (
            "The workbook 'EDGAR_AR5_GHG_1970_2024.xlsx' provides exclusively GWP_100_AR5_GHG "
            "(multi-gas aggregate CO2-equivalent emissions in Gg, IPCC AR5 GWP-100). "
            "No standalone fossil CO2-only series is present."
        )
    }
    save_json_deterministic(edgar_meta, 'edgar_provenance_metadata.json')
    return edgar_meta


def load_raw_edgar_data(filepath: str = WORKBOOK_FILENAME) -> pd.DataFrame:
    """Loads raw EDGAR sheet starting at row index 9."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Dataset not found at {filepath}")
    return pd.read_excel(filepath, sheet_name=SHEET_NAME, skiprows=9)


def aggregate_subsectors(
    df: pd.DataFrame,
    year_col: str = 'Y_2023'
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Aggregates raw EDGAR rows into the 18 domain sub-sectors and separates AIR/SEA bunkers.
    Also builds raw EDGAR totals and legacy 5-sector totals per country.
    """
    sector_col = 'ipcc_code_1996_for_standard_report'
    if sector_col not in df.columns:
        raise KeyError(f"Column '{sector_col}' not found in EDGAR sheet.")

    raw_totals = df.groupby(['Country_code_A3', 'Name'])[year_col].sum().rename('raw_edgar_total_Gg')

    df_work = df.copy()
    df_work['Subsector'] = df_work[sector_col].apply(map_ipcc_1996_to_subsector)
    df_work['Legacy_Sector'] = df_work[sector_col].apply(map_ipcc_to_legacy_5sector)

    # Separate bunkers (AIR, SEA)
    bunker_mask = df_work['Country_code_A3'].isin(EXCLUDE_AGGREGATES)
    bunker_raw = df_work[bunker_mask].groupby(['Country_code_A3', 'Name'], as_index=False)[year_col].sum()
    bunker_raw = bunker_raw.rename(columns={year_col: 'raw_edgar_total_Gg'})

    # Country rows excluding AIR, SEA and excluding IPCC 5, 7, 1C
    country_mapped = df_work[~bunker_mask].dropna(subset=['Subsector']).copy()
    sub_piv = country_mapped.groupby(
        ['Country_code_A3', 'Name', 'Subsector'], as_index=False
    )[year_col].sum().pivot(
        index=['Country_code_A3', 'Name'], columns='Subsector', values=year_col
    ).fillna(0.0)

    # Filter out any entity whose modeled sum is <= 0
    modeled_sum = sub_piv.sum(axis=1)
    sub_piv = sub_piv[modeled_sum > 0].copy()

    # Legacy 5-sector pivot
    legacy_mapped = df_work[~bunker_mask].dropna(subset=['Legacy_Sector']).copy()
    legacy_piv = legacy_mapped.groupby(
        ['Country_code_A3', 'Name', 'Legacy_Sector'], as_index=False
    )[year_col].sum().pivot(
        index=['Country_code_A3', 'Name'], columns='Legacy_Sector', values=year_col
    ).fillna(0.0).reindex(columns=LEGACY_MACRO_SECTORS, fill_value=0.0)
    legacy_piv = legacy_piv.reindex(sub_piv.index, fill_value=0.0)

    # Build reconciliation DataFrame
    recon = pd.DataFrame(index=sub_piv.index)
    recon['modeled_subsector_total_Gg'] = sub_piv.sum(axis=1)
    recon = recon.join(raw_totals)
    recon['excluded_sectors_other_Gg'] = recon['raw_edgar_total_Gg'] - recon['modeled_subsector_total_Gg']
    recon = recon.reset_index()

    return sub_piv, bunker_raw, recon, legacy_piv


def apply_feature_selection_rule(
    sub_piv: pd.DataFrame
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Protocol feature rule:
    Keep a sub-sector as its own feature ONLY if >= 20% of countries have a share >= 1%;
    merge all others into 'Other'.
    """
    row_sums = sub_piv.sum(axis=1)
    shares_18 = sub_piv.div(row_sums, axis=0)

    coverage = (shares_18 >= KEEP_MIN_SHARE_THRESHOLD).mean(axis=0)
    kept_features = sorted([col for col, frac in coverage.items() if frac >= KEEP_MIN_COUNTRY_FRACTION])
    merged_features = sorted([col for col, frac in coverage.items() if frac < KEEP_MIN_COUNTRY_FRACTION])

    piv_final = sub_piv[kept_features].copy()
    if merged_features:
        piv_final[MERGE_TARGET_NAME] = sub_piv[merged_features].sum(axis=1)

    report = {
        'rule': f"Keep sub-sector if >= {KEEP_MIN_COUNTRY_FRACTION*100:.0f}% of countries have share >= {KEEP_MIN_SHARE_THRESHOLD*100:.0f}%; merge others into '{MERGE_TARGET_NAME}'",
        'candidate_countries_evaluated': int(len(sub_piv)),
        'original_subsectors_count': int(len(sub_piv.columns)),
        'kept_features_count': int(len(kept_features)),
        'merged_features_count': int(len(merged_features)),
        'kept_features': kept_features,
        'merged_into_other': merged_features,
        'final_feature_columns': list(piv_final.columns),
        'coverage_pct_at_1pct_share': {
            col: float(coverage[col] * 100.0) for col in sorted(coverage.index, key=lambda c: coverage[c], reverse=True)
        }
    }
    return piv_final, report


def apply_entity_exclusion_rule(
    piv_merged: pd.DataFrame,
    bunker_df: pd.DataFrame
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Protocol entity rule:
    Exclude AIR, SEA, and any entity with < 6 non-zero kept sub-sector features after merging.
    """
    excluded_records = []

    # Log bunkers first
    for _, brow in bunker_df.iterrows():
        excluded_records.append({
            'Country_code_A3': str(brow['Country_code_A3']),
            'Name': str(brow['Name']),
            'category': 'International Bunker Aggregate',
            'non_zero_kept_features_count': 0,
            'exclusion_reason': f"Non-sovereign international bunker aggregate ({brow['Country_code_A3']}) excluded per protocol"
        })

    nz_counts = (piv_merged > 0).sum(axis=1)
    retained_mask = nz_counts >= MIN_NONZERO_KEPT_FEATURES
    retained_df = piv_merged[retained_mask].copy()
    excluded_sub = piv_merged[~retained_mask].copy()

    for (code, name), row in excluded_sub.iterrows():
        nz = int((row > 0).sum())
        active_cols = [c for c in piv_merged.columns if row[c] > 0]
        excluded_records.append({
            'Country_code_A3': code,
            'Name': name,
            'category': 'Micro-Entity (< 6 non-zero kept sub-sectors)',
            'non_zero_kept_features_count': nz,
            'exclusion_reason': f"Reporting fewer than {MIN_NONZERO_KEPT_FEATURES} non-zero kept sub-sector features ({nz} active: {', '.join(active_cols)})"
        })

    excluded_df = pd.DataFrame(excluded_records)
    return retained_df, excluded_df


def multiplicative_zero_replacement(
    props_df: pd.DataFrame,
    eps: float = DEFAULT_ZERO_EPSILON
) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """
    Compositional multiplicative zero replacement (Martin-Fernandez et al., 2003):
      r_j = eps                              if x_j == 0
      r_j = x_j * (1 - n_zeros * eps)        if x_j > 0
    Preserves strictly all pairwise ratios between non-zero components and exact sum = 1.0.
    """
    zero_counts_per_feature = {col: int((props_df[col] == 0).sum()) for col in props_df.columns}
    vals = props_df.values.astype(float).copy()

    for i in range(vals.shape[0]):
        row = vals[i]
        z_mask = (row == 0.0)
        n_zeros = int(z_mask.sum())
        if n_zeros > 0:
            if n_zeros * eps >= 1.0:
                raise ValueError(f"Zero replacement overflow at row {i}: n_zeros={n_zeros}, eps={eps}")
            row[z_mask] = eps
            row[~z_mask] = row[~z_mask] * (1.0 - n_zeros * eps)

    replaced_df = pd.DataFrame(vals, index=props_df.index, columns=props_df.columns)
    return replaced_df, zero_counts_per_feature


def compute_clr_and_ilr(replaced_props_df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Computes:
    - CLR: clr(x)_i = ln(x_i) - (1/D) * sum(ln(x_j))
    - ILR (Helmert orthonormal contrast matrix of shape (D-1, D)):
      Sanity check coordinate system — shares identical pairwise Euclidean distances with CLR.
    """
    log_x = np.log(replaced_props_df.values)
    log_geom_mean = log_x.mean(axis=1, keepdims=True)
    clr_vals = log_x - log_geom_mean
    clr_df = pd.DataFrame(clr_vals, index=replaced_props_df.index, columns=replaced_props_df.columns)

    # Helmert contrast matrix for D features
    D = replaced_props_df.shape[1]
    Psi = np.zeros((D - 1, D))
    for i in range(1, D):
        Psi[i - 1, :i] = 1.0 / np.sqrt(i * (i + 1))
        Psi[i - 1, i] = -np.sqrt(i / (i + 1))

    ilr_vals = np.dot(log_x, Psi.T)
    ilr_cols = [f"ILR_{i+1}" for i in range(D - 1)]
    ilr_df = pd.DataFrame(ilr_vals, index=replaced_props_df.index, columns=ilr_cols)

    return clr_df, ilr_df


def run_pipeline(save_outputs: bool = True) -> Dict[str, Any]:
    """Executes Step 1 data engineering and compositional preprocessing pipeline."""
    print("=" * 85)
    print("STEP 1: RICHER EDGAR SUB-SECTOR PIPELINE & MULTIPLICATIVE ZERO REPLACEMENT")
    print("=" * 85)

    # 1. Provenance
    print("[1/7] Verifying EDGAR workbook metadata...")
    meta = verify_edgar_metadata(WORKBOOK_FILENAME)
    print(f"      Workbook: {meta['workbook_filename']} | Sheet: {meta['sheet_name']}")
    print(f"      Units: {meta['units']} | Metric: {meta['gwp_metric']}")

    # 2. Load raw workbook
    print(f"\n[2/7] Loading raw sheet and mapping 18 IPCC 1996 sub-sectors for {PRIMARY_YEAR}...")
    raw_df = load_raw_edgar_data(WORKBOOK_FILENAME)
    year_col = f"Y_{PRIMARY_YEAR}"
    sub_piv, bunker_df, recon_df, legacy_piv = aggregate_subsectors(raw_df, year_col=year_col)
    print(f"      Total candidate entities (excl. AIR/SEA): {len(sub_piv)}")
    print(f"      Excluded bunkers: {bunker_df['Country_code_A3'].tolist()}")

    # 3. Feature Selection Rule (>= 20% at >= 1%)
    print(f"\n[3/7] Applying feature rule (keep sub-sector iff >= 20% countries have share >= 1%)...")
    piv_merged, feat_report = apply_feature_selection_rule(sub_piv)
    feature_cols = feat_report['final_feature_columns']
    print(f"      Kept sub-sectors ({feat_report['kept_features_count']}): {feat_report['kept_features']}")
    print(f"      Merged into '{MERGE_TARGET_NAME}' ({feat_report['merged_features_count']}): {feat_report['merged_into_other']}")

    # 4. Entity Filtering Rule (< 6 non-zero kept features)
    print(f"\n[4/7] Applying entity rule (exclude AIR, SEA, and entities with < {MIN_NONZERO_KEPT_FEATURES} non-zero kept features)...")
    retained_emissions, excluded_entities_df = apply_entity_exclusion_rule(piv_merged, bunker_df)
    print(f"      Excluded entities total: {len(excluded_entities_df)} ({len(bunker_df)} bunkers + {len(excluded_entities_df) - len(bunker_df)} < 6 sub-sectors)")
    print(f"      Retained clean cohort for clustering: {len(retained_emissions)} sovereign entities")

    # 5. Proportions & Multiplicative Zero Replacement
    print(f"\n[5/7] Computing simplex proportions & multiplicative zero replacement (eps={DEFAULT_ZERO_EPSILON:.1e})...")
    raw_props = retained_emissions.div(retained_emissions.sum(axis=1), axis=0)
    replaced_props, zero_counts_per_feature = multiplicative_zero_replacement(raw_props, eps=DEFAULT_ZERO_EPSILON)
    total_zeros_replaced = sum(zero_counts_per_feature.values())
    countries_with_any_zero = int((raw_props == 0).any(axis=1).sum())
    print(f"      Countries with >= 1 zero replaced: {countries_with_any_zero} / {len(retained_emissions)} (total cells replaced: {total_zeros_replaced})")
    for feat, cnt in zero_counts_per_feature.items():
        if cnt > 0:
            print(f"        - {feat:36s}: {cnt} zero cells replaced")

    feat_report['zero_replacement_counts_per_feature'] = zero_counts_per_feature
    feat_report['countries_with_replaced_zeros'] = countries_with_any_zero

    # 6. CLR & ILR transformation
    print("\n[6/7] Computing CLR (primary) and ILR (sanity check) coordinates...")
    clr_df, ilr_df = compute_clr_and_ilr(replaced_props)
    # Verify Euclidean distance isometry between CLR and ILR
    d_clr = np.linalg.norm(clr_df.values[0] - clr_df.values[1])
    d_ilr = np.linalg.norm(ilr_df.values[0] - ilr_df.values[1])
    print(f"      Pairwise distance isometry check (row 0 vs 1): d_CLR={d_clr:.10f}, d_ILR={d_ilr:.10f}")

    # Legacy 5-sector shares on identical 213 retained countries (for Step 7 baseline)
    legacy_retained = legacy_piv.loc[retained_emissions.index]
    legacy_props = legacy_retained.div(legacy_retained.sum(axis=1), axis=0)

    # 7. Temporal stability 5-year average (2019-2023)
    print(f"\n[7/7] Computing 5-year average baseline ({TEMPORAL_WINDOW[0]}-{TEMPORAL_WINDOW[-1]}) for temporal stability...")
    stab_cols = [f"Y_{y}" for y in TEMPORAL_WINDOW]
    raw_df_stab = raw_df.copy()
    raw_df_stab['Y_stability_avg'] = raw_df_stab[stab_cols].mean(axis=1)
    sub_piv_avg, _, _, _ = aggregate_subsectors(raw_df_stab, year_col='Y_stability_avg')

    # Apply identical feature columns & entity index
    piv_avg_merged = pd.DataFrame(index=retained_emissions.index)
    for col in feat_report['kept_features']:
        piv_avg_merged[col] = sub_piv_avg.loc[retained_emissions.index, col]
    if feat_report['merged_into_other']:
        piv_avg_merged[MERGE_TARGET_NAME] = sub_piv_avg.loc[retained_emissions.index, feat_report['merged_into_other']].sum(axis=1)

    raw_props_avg = piv_avg_merged.div(piv_avg_merged.sum(axis=1), axis=0)
    replaced_props_avg, _ = multiplicative_zero_replacement(raw_props_avg, eps=DEFAULT_ZERO_EPSILON)
    clr_avg_df, _ = compute_clr_and_ilr(replaced_props_avg)

    # Reconciliation scoped to retained + excluded summary
    recon_retained = recon_df[recon_df['Country_code_A3'].isin(retained_emissions.index.get_level_values(0))].copy()

    if save_outputs:
        save_json_deterministic(feat_report, 'feature_selection_report.json')
        save_csv_deterministic(excluded_entities_df, 'excluded_entities.csv', index=False)
        save_csv_deterministic(bunker_df, 'excluded_aggregates.csv', index=False)
        save_csv_deterministic(recon_df, 'emissions_reconciliation.csv', index=False)

        # Save all-candidate raw emissions (223 entities) for Step 4 zero/entity inclusion sensitivity
        save_csv_deterministic(piv_merged, 'subsector_emissions_all_candidates_df.csv')

        save_csv_deterministic(retained_emissions, 'macro_sector_emissions_df.csv')
        save_csv_deterministic(raw_props, 'raw_proportions_df.csv')
        save_csv_deterministic(replaced_props, 'proportions_df.csv')
        save_csv_deterministic(clr_df, 'clr_transformed_df.csv')
        save_csv_deterministic(ilr_df, 'ilr_transformed_df.csv')
        save_csv_deterministic(legacy_props, 'legacy_5sector_proportions.csv')

        save_csv_deterministic(piv_avg_merged, 'macro_sector_emissions_2019_2023_df.csv')
        save_csv_deterministic(replaced_props_avg, 'proportions_2019_2023_df.csv')
        save_csv_deterministic(clr_avg_df, 'clr_transformed_2019_2023_df.csv')

        summary = {
            'target_year': PRIMARY_YEAR,
            'stability_window': f"{TEMPORAL_WINDOW[0]}-{TEMPORAL_WINDOW[-1]}",
            'total_candidate_entities': int(len(sub_piv)),
            'total_clustered_countries': int(len(retained_emissions)),
            'excluded_aggregates_count': int(len(bunker_df)),
            'excluded_entities_total_count': int(len(excluded_entities_df)),
            'kept_features_count': int(len(feature_cols)),
            'feature_columns': feature_cols,
            'zero_replacement_method': 'multiplicative_replacement',
            'zero_replacement_epsilon': DEFAULT_ZERO_EPSILON,
            'countries_with_replaced_zeros': countries_with_any_zero,
            'zero_replacement_counts_per_feature': zero_counts_per_feature,
            'china_reconciliation': recon_retained[recon_retained['Country_code_A3'] == 'CHN'].to_dict(orient='records')[0]
        }
        save_json_deterministic(summary, 'pipeline_execution_summary.json')

        print("\n[+] Step 1 artifacts exported (10-decimal determinism):")
        print("    - feature_selection_report.json")
        print("    - excluded_entities.csv & excluded_aggregates.csv")
        print("    - emissions_reconciliation.csv")
        print("    - proportions_df.csv & raw_proportions_df.csv")
        print("    - clr_transformed_df.csv & ilr_transformed_df.csv")
        print("    - legacy_5sector_proportions.csv")
        print("    - clr_transformed_2019_2023_df.csv")
        print("    - pipeline_execution_summary.json")

    print("=" * 85)
    return {
        'feature_report': feat_report,
        'retained_emissions': retained_emissions,
        'replaced_props': replaced_props,
        'clr_df': clr_df,
        'ilr_df': ilr_df
    }


if __name__ == '__main__':
    run_pipeline()
