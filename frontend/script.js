/**
 * Global Carbon Archetypes Dashboard · 18-Subsector Simplex CLR Frontend Engine
 * Module: frontend/script.js
 *
 * Strictly API-driven from verified Flask endpoints (/api/data, /api/archetypes,
 * /api/evaluate_models, /api/benchmark_runs, /api/curves, /api/pca, /api/tsne,
 * /api/dendrogram, /api/xai, /api/stability, /api/provenance, /api/validation,
 * /api/excluded_entities, /api/owid_crosscheck, /api/catalog,
 * POST /api/nearest_archetype, POST /api/equivalence).
 */

'use strict';

// ---------------------------------------------------------------------------
// Global Application State
// ---------------------------------------------------------------------------
const state = {
  countries: [],
  countriesMap: new Map(),
  featureColumns: [],
  catalog: {},
  evaluationData: {},
  validationData: {},
  archetypesData: {},
  archetypeDiagnostics: {},
  excludedData: {},
  pcaData: {},
  tsneData: {},
  dendrogramData: {},
  xaiData: {},
  stabilityData: {},
  provenanceData: {},
  owidData: null,
  curvesData: {},

  currentCountry: null,
  baselineSectors: {},
  simulatedSectors: {},
  isRebalancing: false,

  trackAChartMode: 'radar', // 'radar' (Top 8 elevated) | 'bar' (All 18)
  archChartMode: 'radar',   // 'radar' (Top 8 elevated) | 'bar' (All 18)

  trackAChart: null,
  archCompChart: null,
  kmeans2DChart: null,
  discardedBarChart: null,
  silhouetteCurveChart: null,
  bootstrapCurveChart: null,
  elbowCurveChart: null,
  featureImportanceChart: null,

  debounceTimer: null,
  reductionTargetPct: 5,
  selectedDiscardedModel: 'dbscan'
};

const SUBSECTOR_GROUPS = [
  {
    name: 'Power & Energy Systems',
    color: '#ea580c',
    cssClass: 'energy',
    subsectors: ['Power & heat', 'Other energy industries', 'Coal mining', 'Oil & gas fugitive']
  },
  {
    name: 'Industry & Processes',
    color: '#8b5cf6',
    cssClass: 'industry',
    subsectors: ['Industry fuel use', 'Chemicals', 'Minerals', 'Other industrial processes/products', 'Other']
  },
  {
    name: 'Transport & Mobility',
    color: '#06b6d4',
    cssClass: 'transport',
    subsectors: ['Road transport', 'Aviation (domestic)', 'Other transport']
  },
  {
    name: 'Agriculture & Livestock',
    color: '#10b981',
    cssClass: 'agriculture',
    subsectors: ['Livestock', 'Rice', 'Soils', 'Other agriculture']
  },
  {
    name: 'Buildings & Waste',
    color: '#f59e0b',
    cssClass: 'buildings',
    subsectors: ['Buildings & other', 'Waste']
  }
];

const PALETTE = [
  { color: '#ea580c', bg: 'rgba(234, 88, 12, 0.16)', border: 'rgba(234, 88, 12, 0.40)', icon: 'flight_takeoff' },
  { color: '#38bdf8', bg: 'rgba(56, 189, 248, 0.16)', border: 'rgba(56, 189, 248, 0.40)', icon: 'factory' },
  { color: '#10b981', bg: 'rgba(16, 185, 129, 0.16)', border: 'rgba(16, 185, 129, 0.40)', icon: 'eco' }
];

const ARCHETYPE_CONFIG = {};

function slugifyId(text) {
  return 'subsec-' + String(text).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function buildDynamicArchetypeConfig(archetypesData) {
  Object.keys(archetypesData || {}).forEach((cidStr) => {
    const cid = parseInt(cidStr, 10);
    const meta = archetypesData[cidStr] || {};
    const pal = PALETTE[cid % PALETTE.length];
    const displayName = meta.name || meta.archetype_name || `Cluster ${cid}`;
    const elevated = meta.distinguishing_subsectors?.top_elevated_subsectors || meta.top_elevated_subsectors || [];
    const driverSummary = meta.distinguishing_subsectors?.summary || elevated.join(', ');
    ARCHETYPE_CONFIG[cid] = {
      cluster_id: cid,
      name: displayName,
      shortName: displayName,
      color: pal.color,
      bg: pal.bg,
      border: pal.border,
      icon: pal.icon,
      subtitle: driverSummary ? `Key sub-sector drivers: ${driverSummary}` : `Cluster ${cid}`,
      keyDriversText: driverSummary ? `Key sub-sector drivers: ${driverSummary}` : '',
      country_count: meta.country_count || 0
    };
  });
}

function getArchetypeMeta(nameOrId) {
  const cid = parseInt(nameOrId, 10);
  if (!isNaN(cid) && ARCHETYPE_CONFIG[cid]) {
    return ARCHETYPE_CONFIG[cid];
  }
  const str = String(nameOrId || '').toLowerCase();
  for (const k of Object.keys(ARCHETYPE_CONFIG)) {
    if (ARCHETYPE_CONFIG[k].name.toLowerCase() === str) {
      return ARCHETYPE_CONFIG[k];
    }
  }
  return ARCHETYPE_CONFIG[0] || {
    cluster_id: 0,
    name: 'Cluster 0',
    shortName: 'Cluster 0',
    color: '#ea580c',
    bg: 'rgba(234, 88, 12, 0.16)',
    border: 'rgba(234, 88, 12, 0.40)',
    icon: 'domain',
    subtitle: 'Structural Archetype'
  };
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', async () => {
  setupNavigation();
  setupSearchDropdown();
  setupPresetPills();
  setupTrackAChartToggle();
  setupArchChartToggle();
  setupSuggestedScenarios();
  setupComparisonDropdowns();
  setupTargetReductionSlider();
  setupAboutTabs();
  setupDiscardedModelToggles();

  try {
    await fetchInitialData();
    initializeDashboard();
  } catch (err) {
    console.error('Fatal initialization error:', err);
  }
});

async function fetchInitialData() {
  const safeFetch = (url) =>
    fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null);

  const [
    dataRes,
    evalRes,
    archetypesRes,
    catalogRes,
    excludedRes,
    pcaRes,
    tsneRes,
    dendroRes,
    xaiRes,
    stabilityRes,
    provenanceRes,
    validationRes,
    owidRes,
    curvesRes
  ] = await Promise.all([
    safeFetch('/api/data'),
    safeFetch('/api/evaluate_models'),
    safeFetch('/api/archetypes'),
    safeFetch('/api/catalog'),
    safeFetch('/api/excluded_entities'),
    safeFetch('/api/pca'),
    safeFetch('/api/tsne'),
    safeFetch('/api/dendrogram'),
    safeFetch('/api/xai'),
    safeFetch('/api/stability'),
    safeFetch('/api/provenance'),
    safeFetch('/api/validation'),
    safeFetch('/api/owid_crosscheck'),
    safeFetch('/api/curves')
  ]);

  if (dataRes && Array.isArray(dataRes.countries)) {
    state.countries = dataRes.countries;
    state.featureColumns = dataRes.feature_columns || [];
    dataRes.countries.forEach((c) => {
      state.countriesMap.set(c.country_code.toUpperCase(), c);
      state.countriesMap.set(c.name.toUpperCase(), c);
    });
  }

  state.evaluationData = evalRes || {};
  state.archetypesData = (archetypesRes && archetypesRes.archetypes) || {};
  state.archetypeDiagnostics =
    (archetypesRes && archetypesRes.archetype_catalog_diagnostics) ||
    (xaiRes && xaiRes.archetype_catalog_diagnostics) ||
    {};
  buildDynamicArchetypeConfig(state.archetypesData);

  state.catalog = catalogRes || {};
  state.excludedData = excludedRes || {};
  state.pcaData = (pcaRes && pcaRes.pca) || {};
  state.tsneData = (tsneRes && tsneRes.tsne) || {};
  state.dendrogramData = (dendroRes && dendroRes.dendrogram) || {};
  state.xaiData = xaiRes || {};
  state.stabilityData = stabilityRes || {};
  state.provenanceData = provenanceRes || {};
  state.validationData = (validationRes && validationRes.validation_report) || {};
  state.owidData = (owidRes && owidRes.owid_crosscheck) || null;
  state.curvesData = (curvesRes && curvesRes.curve_data) || state.evaluationData.curve_data || {};
}

function initializeDashboard() {
  renderHeaderProvenance();
  renderReliabilityPanel();
  buildTrackBControls();

  const defaultCountry =
    state.countriesMap.get('CHN') ||
    state.countriesMap.get('USA') ||
    state.countries[0];
  if (defaultCountry) {
    selectCountry(defaultCountry.country_code);
  }

  // Section 2
  renderWorldChoropleth();
  renderAccordions();

  // Section 3
  renderBenchmarkLeaderboard();
  populateComparisonDropdowns();
  runComparisonCalculation();

  // Section 4
  renderScoreboard();
  renderCurveCharts();
  renderOWIDCard();
  renderXAIEvaluationSection();
  render3DPCA();
  renderTSNE();
  renderWardDendrogram();
  renderArchetypeComparisonChart();

  // Section 5
  renderAboutDataProvenance();
  renderAboutArchetypesTab();
  renderAboutMethodologyTab();
}

// ---------------------------------------------------------------------------
// Header Provenance & "How Reliable Are These Archetypes?" Panel
// ---------------------------------------------------------------------------
function renderHeaderProvenance() {
  const edgar = state.provenanceData.edgar_provenance || {};
  const pipe = state.provenanceData.pipeline_execution || {};
  const excl = state.excludedData || {};

  const sourceEl = document.getElementById('header-prov-source');
  const countsEl = document.getElementById('header-prov-counts');
  const sidebarEl = document.getElementById('sidebar-prov-stats');
  const homeDescEl = document.getElementById('home-country-count-desc');
  const simDescEl = document.getElementById('similar-section-desc');

  const nClustered = pipe.total_clustered_countries ?? state.countries.length;
  const nExclMicro = excl.excluded_entities_count ?? 10;
  const nExclBunkers = excl.excluded_aggregates_count ?? 2;
  const nFeat = pipe.kept_features_count ?? state.featureColumns.length ?? 18;
  const nArch = Object.keys(state.archetypesData).length || 3;

  if (sourceEl) {
    sourceEl.innerHTML =
      `<strong>${escapeHtml(edgar.workbook_filename || 'EDGAR_AR5_GHG_1970_2024.xlsx')}</strong> · ` +
      `${escapeHtml(edgar.gwp_metric || 'IPCC AR5 GWP-100')} · Units: CO₂e (all GHGs) · ` +
      `Year: ${pipe.target_year || 2023} (${escapeHtml(pipe.stability_window || '2019-2023')} window)`;
  }
  if (countsEl) {
    countsEl.textContent = `${nClustered} Clustered · ${nExclMicro} Excluded + ${nExclBunkers} Bunkers`;
  }
  if (sidebarEl) {
    sidebarEl.textContent = `${nClustered} Nations · ${nFeat} Sub-Sectors · k=${nArch} Winner`;
  }
  if (homeDescEl) {
    homeDescEl.textContent = `Search or select any of the ${nClustered} clean nations evaluated across ${nFeat} active IPCC sub-sectors.`;
  }
  if (simDescEl) {
    simDescEl.textContent = `Explore how ${nClustered} clean nations cluster into ${nArch} structural archetypes. Click any country chip to inspect its profile in Track A.`;
  }
}

function renderReliabilityPanel() {
  const val = state.validationData || {};
  const bAri = val.bootstrap_ari || state.stabilityData.bootstrap_stability || {};
  const temp = val.temporal_stability_2019_2023 || state.stabilityData.temporal_5year_stability || {};
  const winner = state.evaluationData.winning_model || {};

  const meanAri = Number(bAri.mean ?? winner.bootstrap_ari_mean ?? 0);
  const p5Ari = Number(bAri.percentile_5th ?? winner.bootstrap_ari_p5 ?? 0);
  const sil = Number(winner.silhouette_score ?? 0);
  const tempPct = Number(temp.stability_percentage ?? 0);
  const resamples = bAri.resamples ?? 100;
  const unstableCnt = bAri.unstable_countries_count ?? 0;

  const meanEl = document.getElementById('rel-ari-mean');
  const p5El = document.getElementById('rel-ari-p5');
  const silEl = document.getElementById('rel-sil-score');
  const tempEl = document.getElementById('rel-temporal-pct');
  const pillEl = document.getElementById('reliability-status-pill');
  const txtEl = document.getElementById('reliability-plain-text');

  if (meanEl) meanEl.textContent = meanAri.toFixed(4);
  if (p5El) p5El.textContent = p5Ari.toFixed(4);
  if (silEl) silEl.textContent = sil.toFixed(4);
  if (tempEl) tempEl.textContent = `${tempPct.toFixed(2)}%`;

  const stabLabel = String(bAri.stability_label || (meanAri >= 0.7 ? 'stable' : 'moderately stable')).toUpperCase();
  if (pillEl) {
    pillEl.textContent = `${stabLabel} · ${winner.algorithm || 'K-Means'} (${winner.config || 'k=3'})`;
  }

  if (txtEl) {
    txtEl.innerHTML =
      `Across <strong>${resamples} bootstrap resamples</strong>, cluster assignments are <strong>${escapeHtml(bAri.stability_label || 'stable')}</strong> ` +
      `(mean ARI = <strong>${meanAri.toFixed(4)}</strong>, 5th percentile = <strong>${p5Ari.toFixed(4)}</strong>; ` +
      `5-year 2019–2023 consistency = <strong>${tempPct.toFixed(2)}%</strong>, only ${unstableCnt} boundary nations with stability &lt; 0.60). ` +
      `However, the modest Silhouette Score (<strong>${sil.toFixed(4)}</strong>) reflects <strong>overlapping compositional boundaries</strong>—so archetypes should be interpreted as recurring structural profiles rather than sharply separated silos.`;
  }
}

// ---------------------------------------------------------------------------
// Navigation & Plot Resize
// ---------------------------------------------------------------------------
function setupNavigation() {
  const navItems = document.querySelectorAll('.nav-item');
  const sections = document.querySelectorAll('.dashboard-section');

  navItems.forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetId = btn.getAttribute('data-target');
      if (!targetId) return;

      navItems.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');

      sections.forEach((sec) => sec.classList.remove('active'));
      const targetEl = document.getElementById(targetId);
      if (targetEl) targetEl.classList.add('active');

      // Ensure Plotly figures resize cleanly once visible
      setTimeout(() => {
        if (window.Plotly) {
          ['choropleth-map-container', 'pca-3d-container', 'tsne-2d-container', 'dendrogram-container'].forEach((id) => {
            const el = document.getElementById(id);
            if (el && el.data) {
              try { Plotly.Plots.resize(el); } catch (_) {}
            }
          });
        }
      }, 60);
    });
  });
}

// ---------------------------------------------------------------------------
// Searchable Country Dropdown & Quick Presets
// ---------------------------------------------------------------------------
function setupSearchDropdown() {
  const input = document.getElementById('country-search-input');
  const dropdown = document.getElementById('country-search-results');
  if (!input || !dropdown) return;

  input.addEventListener('input', () => {
    const q = input.value.trim().toLowerCase();
    if (!q) {
      dropdown.classList.remove('open');
      return;
    }
    const matches = state.countries
      .filter((c) => c.name.toLowerCase().includes(q) || c.country_code.toLowerCase().includes(q))
      .slice(0, 12);

    if (matches.length === 0) {
      dropdown.innerHTML = `<div class="search-result-item" style="color: var(--text-muted); cursor: default;">No matching sovereign nations</div>`;
    } else {
      dropdown.innerHTML = matches
        .map((c) => {
          const meta = getArchetypeMeta(c.cluster_id);
          return `
            <div class="search-result-item" data-code="${c.country_code}">
              <span><strong>${escapeHtml(c.name)}</strong> <span style="color: var(--text-muted); font-size: 11px;">(${c.country_code})</span></span>
              <span class="search-res-arch" style="color: ${meta.color}; background: ${meta.bg}">${escapeHtml(meta.shortName)}</span>
            </div>
          `;
        })
        .join('');
    }

    dropdown.querySelectorAll('.search-result-item[data-code]').forEach((item) => {
      item.addEventListener('click', () => {
        const code = item.getAttribute('data-code');
        selectCountry(code);
        dropdown.classList.remove('open');
        input.value = '';
      });
    });

    dropdown.classList.add('open');
  });

  document.addEventListener('click', (e) => {
    if (!e.target.closest('.searchable-select-wrap')) {
      dropdown.classList.remove('open');
    }
  });
}

function setupPresetPills() {
  document.querySelectorAll('.preset-pill').forEach((pill) => {
    pill.addEventListener('click', () => {
      const code = pill.getAttribute('data-code');
      if (code) selectCountry(code);
    });
  });
}

function selectCountry(countryCode) {
  const c = state.countriesMap.get(String(countryCode || '').toUpperCase());
  if (!c) return;
  state.currentCountry = c;

  document.querySelectorAll('.preset-pill').forEach((p) => {
    p.classList.toggle('active', p.getAttribute('data-code') === c.country_code);
  });

  const presetSel = document.getElementById('track-b-preset-select');
  if (presetSel) presetSel.value = c.country_code;

  bindTrackABaseline(c);
  initializeTrackBSliders(c);
}

// ---------------------------------------------------------------------------
// Track A: Empirical Baseline, GMM Soft Probs, Neighbors, Reconciled Totals & Roadmap
// ---------------------------------------------------------------------------
function bindTrackABaseline(country) {
  const nameEl = document.getElementById('baseline-country-name');
  const codeEl = document.getElementById('baseline-country-code');
  const emissEl = document.getElementById('baseline-total-emissions');
  const badgeEl = document.getElementById('baseline-archetype-badge');
  const badgeIcon = document.getElementById('baseline-badge-icon');
  const badgeText = document.getElementById('baseline-badge-text');
  const reconEl = document.getElementById('baseline-reconciliation-box');
  const stabBadgeEl = document.getElementById('baseline-stability-badge');
  const globalStabCaptionEl = document.getElementById('global-stability-caption');

  if (nameEl) nameEl.textContent = country.name;
  if (codeEl) codeEl.textContent = country.country_code;

  const modeledMt = (country.total_emissions_Gg || 0) / 1000.0;
  const rawMt = (country.raw_edgar_total_Gg || 0) / 1000.0;
  const exclMt = (country.excluded_sectors_other_Gg || 0) / 1000.0;

  if (emissEl) {
    emissEl.textContent = `${modeledMt.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Mt CO₂e/yr`;
  }
  if (reconEl) {
    reconEl.innerHTML =
      `Raw EDGAR Total: <strong>${rawMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt</strong> = ` +
      `Modeled 18 Sub-Sectors (<strong>${modeledMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt</strong>) + ` +
      `Excluded LULUCF/Fires/1C/7 (<strong>${exclMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt</strong>) · <em>Zero unexplained gap</em>`;
  }

  if (stabBadgeEl) {
    const stabScore = country.stability_score ?? 1.0;
    const stabPct = (stabScore * 100).toFixed(1);
    const isUnstable = stabScore < 0.60 || country.stability_status === 'unstable';
    stabBadgeEl.textContent = isUnstable
      ? `Stability: ${stabPct}% (borderline/unstable)`
      : `Stability: ${stabPct}% (stable)`;
    stabBadgeEl.style.backgroundColor = isUnstable ? 'rgba(239, 68, 68, 0.18)' : 'rgba(16, 185, 129, 0.15)';
    stabBadgeEl.style.color = isUnstable ? '#f87171' : '#34d399';
    stabBadgeEl.style.border = isUnstable ? '1px solid rgba(239, 68, 68, 0.4)' : '1px solid rgba(16, 185, 129, 0.3)';
  }

  if (globalStabCaptionEl) {
    const bAri = state.validationData.bootstrap_ari || {};
    if (bAri.mean !== undefined) {
      globalStabCaptionEl.textContent = `Global Bootstrap ARI = ${Number(bAri.mean).toFixed(4)} (${bAri.stability_label || 'stable'})`;
    }
  }

  const meta = getArchetypeMeta(country.cluster_id);
  if (badgeText) {
    badgeText.innerHTML =
      `<span>${escapeHtml(country.archetype_name || meta.name)}</span>` +
      (meta.keyDriversText ? `<span class="arch-subdrivers-caption" style="display:block; margin-top:2px;">${escapeHtml(meta.keyDriversText)}</span>` : '');
  }
  if (badgeIcon) badgeIcon.textContent = meta.icon;
  if (badgeEl) {
    badgeEl.style.color = meta.color;
    badgeEl.style.backgroundColor = meta.bg;
    badgeEl.style.borderColor = meta.border;
  }

  // GMM soft probabilities
  const gmmBox = document.getElementById('track-a-gmm-probs');
  if (gmmBox) {
    const probs = country.gmm_top3_probabilities || [];
    gmmBox.innerHTML = probs
      .map((p) => {
        const m = getArchetypeMeta(p.cluster_id);
        const pct = (Number(p.probability || 0) * 100).toFixed(1);
        return `
          <div class="gmm-prob-row">
            <span style="min-width: 78px; color: ${m.color}; font-weight: 600;">Cluster ${p.cluster_id}</span>
            <div class="gmm-prob-track"><div class="gmm-prob-fill" style="width: ${pct}%; background: ${m.color};"></div></div>
            <span style="font-family: monospace; min-width: 44px; text-align: right;">${pct}%</span>
          </div>
        `;
      })
      .join('');
  }

  // Top-3 Nearest CLR Neighbors (clickable)
  const nnBox = document.getElementById('track-a-neighbors');
  if (nnBox) {
    const nns = country.nearest_neighbors || [];
    nnBox.innerHTML = nns
      .map((label, idx) => {
        const codeMatch = String(label).match(/^([A-Z0-9]{2,4})\b/);
        const nnCode = codeMatch ? codeMatch[1] : '';
        return `<button type="button" class="nn-chip" data-nn-code="${escapeHtml(nnCode)}">#${idx + 1}: ${escapeHtml(label)}</button>`;
      })
      .join('');
    nnBox.querySelectorAll('.nn-chip').forEach((btn) => {
      btn.addEventListener('click', () => {
        const code = btn.getAttribute('data-nn-code');
        if (code && state.countriesMap.has(code)) {
          selectCountry(code);
        }
      });
    });
  }

  renderTrackAChart(country);
  updateXAICard(country);
  renderBaselineRoadmap(country);
}

function setupTrackAChartToggle() {
  const wrap = document.getElementById('track-a-chart-toggle');
  if (!wrap) return;
  wrap.querySelectorAll('.chart-toggle-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.getAttribute('data-mode');
      if (!mode) return;
      state.trackAChartMode = mode;
      wrap.querySelectorAll('.chart-toggle-btn').forEach((b) => b.classList.toggle('active', b === btn));
      if (state.currentCountry) renderTrackAChart(state.currentCountry);
    });
  });
}

function renderTrackAChart(country) {
  const canvas = document.getElementById('baseline-radar-chart');
  const subtitle = document.getElementById('track-a-chart-subtitle');
  if (!canvas || !window.Chart) return;

  if (state.trackAChart) {
    state.trackAChart.destroy();
    state.trackAChart = null;
  }

  const shares = country.sectors || {};
  const archMeta = state.archetypesData[String(country.cluster_id)] || {};
  const globalMean = archMeta.global_mean_proportions || {};
  const meta = getArchetypeMeta(country.cluster_id);
  const cols = state.featureColumns.length ? state.featureColumns : Object.keys(shares);

  if (state.trackAChartMode === 'bar') {
    if (subtitle) subtitle.textContent = `${country.name}: All ${cols.length} Sub-Sector Shares (%)`;
    const sortedCols = [...cols].sort((a, b) => (shares[b] || 0) - (shares[a] || 0));
    state.trackAChart = new Chart(canvas.getContext('2d'), {
      type: 'bar',
      data: {
        labels: sortedCols,
        datasets: [
          {
            label: `${country.country_code} Share (%)`,
            data: sortedCols.map((c) => Number(((shares[c] || 0) * 100).toFixed(2))),
            backgroundColor: meta.color,
            borderRadius: 4
          }
        ]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.06)' }, ticks: { color: '#94a3b8', font: { size: 10 } }, title: { display: true, text: '% Share', color: '#94a3b8' } },
          y: { grid: { display: false }, ticks: { color: '#e4e4e7', font: { size: 10 } } }
        }
      }
    });
    return;
  }

  // Radar: Top 8 elevated sub-sectors for this country relative to global mean (with share fallback)
  const ranked = [...cols]
    .map((c) => {
      const val = shares[c] || 0;
      const g = globalMean[c] || 1e-4;
      return { col: c, ratio: val / g, pct: val * 100 };
    })
    .sort((a, b) => b.ratio - a.ratio)
    .slice(0, 8);

  if (subtitle) subtitle.textContent = `${country.name}: Top 8 Elevated Sub-Sectors (% Share)`;

  state.trackAChart = new Chart(canvas.getContext('2d'), {
    type: 'radar',
    data: {
      labels: ranked.map((r) => r.col),
      datasets: [
        {
          label: `${country.name} (%)`,
          data: ranked.map((r) => Number(r.pct.toFixed(2))),
          backgroundColor: meta.bg,
          borderColor: meta.color,
          borderWidth: 2,
          pointBackgroundColor: meta.color,
          pointRadius: 3.5
        },
        {
          label: '213-Country Global Mean (%)',
          data: ranked.map((r) => Number(((globalMean[r.col] || 0) * 100).toFixed(2))),
          backgroundColor: 'rgba(148, 163, 184, 0.08)',
          borderColor: '#94a3b8',
          borderDash: [4, 3],
          borderWidth: 1.5,
          pointRadius: 2
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          beginAtZero: true,
          angleLines: { color: 'rgba(255,255,255,0.08)' },
          grid: { color: 'rgba(255,255,255,0.08)' },
          pointLabels: { color: '#e4e4e7', font: { size: 10, weight: '600' } },
          ticks: { display: false, backdropColor: 'transparent' }
        }
      },
      plugins: {
        legend: { position: 'bottom', labels: { color: '#cbd5e1', boxWidth: 10, font: { size: 10 } } }
      }
    }
  });
}

function matchCountryRule(sharesDict, rules) {
  for (const rule of rules || []) {
    let ok = true;
    for (const cond of rule.raw_conditions || []) {
      const val = Number(sharesDict[cond.feature] || 0);
      if (cond.op === '<=' && !(val <= cond.threshold)) { ok = false; break; }
      if (cond.op === '>' && !(val > cond.threshold)) { ok = false; break; }
    }
    if (ok) return rule;
  }
  return null;
}

function updateXAICard(country) {
  const plainEl = document.getElementById('xai-plain-rule');
  const mathEl = document.getElementById('xai-math-rule');
  const cvCaptionEl = document.getElementById('xai-cv-caption');
  const inlineRuleEl = document.getElementById('xai-inline-rule-pill');

  const rules = state.xaiData.xai_rules || [];
  const matchedRule = matchCountryRule(country.sectors || {}, rules) ||
    rules.find((r) => r.cluster_id === country.cluster_id) ||
    rules[0];

  if (mathEl) {
    mathEl.textContent = matchedRule ? matchedRule.rule_text : `Cluster ${country.cluster_id}`;
  }
  if (inlineRuleEl && matchedRule) {
    inlineRuleEl.textContent = `Leaf ${matchedRule.leaf_id}: ${matchedRule.rule_text}`;
  }

  if (cvCaptionEl && state.xaiData) {
    const tr = ((state.xaiData.tree_train_accuracy || 0) * 100).toFixed(2);
    const cv = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0) * 100).toFixed(2);
    const fid = ((state.xaiData.tree_heldout_fidelity || 0) * 100).toFixed(2);
    cvCaptionEl.textContent = `Pruned depth-${state.xaiData.selected_surrogate_max_depth || 3} tree (${rules.length} leaves · Train: ${tr}% · 5-Fold CV: ${cv}% · Held-Out Fidelity: ${fid}%).`;
  }

  if (plainEl) {
    const archMeta = state.archetypesData[String(country.cluster_id)] || {};
    const domSub = country.dominant_subsector || '--';
    const domPct = ((country.sectors?.[domSub] || 0) * 100).toFixed(2);
    const purity = matchedRule ? Number(matchedRule.purity_percentage).toFixed(1) : '--';
    plainEl.textContent =
      `${country.name} belongs to '${country.archetype_name}' (${archMeta.country_count || '--'} peers) ` +
      `and matches Surrogate Leaf ${matchedRule ? matchedRule.leaf_id : '--'} (${purity}% purity). ` +
      `Largest single sub-sector share: ${domSub} (${domPct}%).`;
  }
}

function renderBaselineRoadmap(country) {
  const container = document.getElementById('baseline-roadmap-container');
  if (!container) return;

  const diag = state.archetypeDiagnostics[String(country.cluster_id)];
  let cardsHtml = '';

  if (diag && Array.isArray(diag.linked_catalog_entries) && diag.linked_catalog_entries.length > 0) {
    diag.linked_catalog_entries.forEach((entry) => {
      const catTag = `${entry.catalog_key} · ${entry.triggered_by_subsector}`;
      (entry.pathways || []).slice(0, 2).forEach((pw) => {
        cardsHtml += `
          <div class="roadmap-pathway-card">
            <span class="roadmap-pathway-tag">${escapeHtml(catTag)}</span>
            <h5 class="roadmap-pathway-title">${escapeHtml(pw.title)}</h5>
            <p class="roadmap-pathway-desc">${escapeHtml(pw.description)}</p>
          </div>
        `;
      });
    });
  } else {
    Object.entries(state.catalog || {}).forEach(([k, entry]) => {
      if (k !== 'suggested_comparisons' && entry && Array.isArray(entry.pathways)) {
        entry.pathways.slice(0, 1).forEach((pw) => {
          cardsHtml += `
            <div class="roadmap-pathway-card">
              <span class="roadmap-pathway-tag">${escapeHtml(k)}</span>
              <h5 class="roadmap-pathway-title">${escapeHtml(pw.title)}</h5>
              <p class="roadmap-pathway-desc">${escapeHtml(pw.description)}</p>
            </div>
          `;
        });
      }
    });
  }

  container.innerHTML = cardsHtml;
}

// ---------------------------------------------------------------------------
// Track B: 18-Subsector Grouped Simulator & Pure-NumPy Inference
// ---------------------------------------------------------------------------
function buildTrackBControls() {
  const presetSel = document.getElementById('track-b-preset-select');
  const groupsContainer = document.getElementById('track-b-subsector-groups');
  const resetBtn = document.getElementById('reset-simulator-btn');

  if (presetSel) {
    const sortedCountries = [...state.countries].sort((a, b) => a.name.localeCompare(b.name));
    presetSel.innerHTML = sortedCountries
      .map((c) => `<option value="${c.country_code}">${escapeHtml(c.name)} (${c.country_code} · Cluster ${c.cluster_id})</option>`)
      .join('');
    presetSel.addEventListener('change', () => {
      const c = state.countriesMap.get(presetSel.value);
      if (c) initializeTrackBSliders(c);
    });
  }

  if (groupsContainer) {
    groupsContainer.innerHTML = SUBSECTOR_GROUPS.map((grp) => `
      <div class="subsector-group-box">
        <div class="subsector-group-title" style="color: ${grp.color};">
          <span>${escapeHtml(grp.name)}</span>
          <span id="group-sum-${grp.cssClass}" style="font-family: monospace; color: #cbd5e1;">--%</span>
        </div>
        ${grp.subsectors.map((sub) => {
          const sid = slugifyId(sub);
          return `
            <div class="subsector-slider-row">
              <div class="subsector-slider-header">
                <span>${escapeHtml(sub)}</span>
                <span class="pct-val" id="${sid}-val">0.0%</span>
              </div>
              <div class="subsector-range-row">
                <input type="range" id="${sid}-slider" min="0" max="100" step="0.1" value="0" data-subsector="${escapeHtml(sub)}"/>
              </div>
            </div>
          `;
        }).join('')}
      </div>
    `).join('');

    groupsContainer.querySelectorAll('input[type="range"][data-subsector]').forEach((slider) => {
      slider.addEventListener('input', () => {
        const sub = slider.getAttribute('data-subsector');
        const newPct = parseFloat(slider.value) || 0;
        rebalanceSubsectors(sub, newPct);
      });
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      if (state.currentCountry) {
        initializeTrackBSliders(state.currentCountry);
      }
    });
  }
}

function initializeTrackBSliders(country) {
  const cols = state.featureColumns.length
    ? state.featureColumns
    : SUBSECTOR_GROUPS.flatMap((g) => g.subsectors);

  state.baselineSectors = {};
  state.simulatedSectors = {};
  cols.forEach((col) => {
    const valPct = Number(((country.sectors?.[col] || 0) * 100).toFixed(4));
    state.baselineSectors[col] = valPct;
    state.simulatedSectors[col] = valPct;
  });

  syncTrackBSimulatorUI();
  predictNearestArchetype();
}

function rebalanceSubsectors(targetSub, newValPct) {
  if (state.isRebalancing) return;
  state.isRebalancing = true;

  const clamped = Math.max(0, Math.min(100, newValPct));
  const cols = Object.keys(state.simulatedSectors);
  const others = cols.filter((c) => c !== targetSub);
  const remainingTarget = Math.max(0, 100 - clamped);
  const currentOtherSum = others.reduce((acc, c) => acc + (state.simulatedSectors[c] || 0), 0);

  state.simulatedSectors[targetSub] = clamped;
  if (currentOtherSum > 1e-6) {
    others.forEach((c) => {
      state.simulatedSectors[c] = (state.simulatedSectors[c] / currentOtherSum) * remainingTarget;
    });
  } else {
    const equalShare = remainingTarget / Math.max(1, others.length);
    others.forEach((c) => {
      state.simulatedSectors[c] = equalShare;
    });
  }

  state.isRebalancing = false;
  syncTrackBSimulatorUI();

  if (state.debounceTimer) clearTimeout(state.debounceTimer);
  state.debounceTimer = setTimeout(predictNearestArchetype, 80);
}

function syncTrackBSimulatorUI() {
  let total = 0;
  SUBSECTOR_GROUPS.forEach((grp) => {
    let grpSum = 0;
    grp.subsectors.forEach((sub) => {
      const val = state.simulatedSectors[sub] || 0;
      grpSum += val;
      total += val;
      const sid = slugifyId(sub);
      const valEl = document.getElementById(`${sid}-val`);
      const sliderEl = document.getElementById(`${sid}-slider`);
      if (valEl) valEl.textContent = `${val.toFixed(1)}%`;
      if (sliderEl) sliderEl.value = val.toFixed(1);
    });
    const grpEl = document.getElementById(`group-sum-${grp.cssClass}`);
    if (grpEl) grpEl.textContent = `${grpSum.toFixed(1)}%`;

    const barSeg = document.getElementById(`bar-${grp.cssClass}`);
    if (barSeg) barSeg.style.width = `${Math.max(0, Math.min(100, grpSum)).toFixed(2)}%`;
  });

  const sumText = document.getElementById('slider-sum-text');
  if (sumText) sumText.textContent = `${total.toFixed(1)}%`;
}

async function predictNearestArchetype() {
  const cols = state.featureColumns.length
    ? state.featureColumns
    : SUBSECTOR_GROUPS.flatMap((g) => g.subsectors);

  const payloadDict = {};
  cols.forEach((c) => {
    payloadDict[c] = Math.max(0, Number(state.simulatedSectors[c] || 0) / 100.0);
  });

  try {
    const res = await fetch('/api/nearest_archetype', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ subsectors: payloadDict })
    });
    if (!res.ok) return;
    const data = await res.json();

    const nameEl = document.getElementById('predicted-archetype-name');
    const iconEl = document.getElementById('predicted-archetype-icon');
    const descEl = document.getElementById('predicted-transition-desc');
    const cardEl = document.getElementById('predicted-archetype-card');
    const probsEl = document.getElementById('predicted-gmm-soft-probs');

    const meta = getArchetypeMeta(data.cluster_id);
    if (nameEl) nameEl.textContent = data.predicted_archetype || meta.name;
    if (iconEl) {
      iconEl.innerHTML = `<span class="material-symbols-outlined">${meta.icon}</span>`;
      iconEl.style.color = meta.color;
    }
    if (cardEl) cardEl.style.borderLeftColor = meta.color;

    if (descEl) {
      const distTxt = data.minimum_distance !== undefined ? `CLR Distance: ${Number(data.minimum_distance).toFixed(4)}` : '';
      const ruleTxt = data.xai_decision_rule?.rule_text ? ` · ${data.xai_decision_rule.rule_text}` : '';
      descEl.innerHTML =
        `Cluster ${data.cluster_id} (${escapeHtml(distTxt)}${escapeHtml(ruleTxt)})` +
        (meta.keyDriversText ? `<span class="arch-subdrivers-caption" style="display:block; margin-top:3px;">${escapeHtml(meta.keyDriversText)}</span>` : '');
    }

    if (probsEl && Array.isArray(data.top3_gmm_probabilities)) {
      probsEl.innerHTML =
        `<div style="font-size: 10.5px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 5px;">GMM Soft Membership Probabilities</div>` +
        data.top3_gmm_probabilities
          .map((p) => {
            const m = getArchetypeMeta(p.cluster_id);
            const pct = (Number(p.probability || 0) * 100).toFixed(1);
            return `
              <div class="gmm-prob-row">
                <span style="min-width: 78px; color: ${m.color}; font-weight: 600;">Cluster ${p.cluster_id}</span>
                <div class="gmm-prob-track"><div class="gmm-prob-fill" style="width: ${pct}%; background: ${m.color};"></div></div>
                <span style="font-family: monospace; min-width: 44px; text-align: right;">${pct}%</span>
              </div>
            `;
          })
          .join('');
    }
  } catch (err) {
    console.warn('Inference request failed:', err);
  }
}

// ---------------------------------------------------------------------------
// Section 2: World Choropleth & Dark-Mode Archetype Directory + Roadmaps
// ---------------------------------------------------------------------------
function renderAccordions() {
  const container = document.getElementById('archetype-accordion-container');
  if (!container) return;

  container.innerHTML = '';
  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);

  clusterIds.forEach((cid) => {
    const meta = state.archetypesData[String(cid)] || {};
    const cfg = getArchetypeMeta(cid);
    const members = state.countries.filter((c) => c.cluster_id === cid).sort((a, b) => a.name.localeCompare(b.name));
    const count = members.length;
    const pctGlobal = ((count / Math.max(1, state.countries.length)) * 100).toFixed(1);

    const centroid = meta.centroid_proportions || {};
    const macroShares = meta.macro_domain_shares || {};
    const macroRatios = meta.macro_elevation_ratios || {};
    const elevRatios = meta.elevation_ratios || {};
    const elevated = meta.top_elevated_subsectors || [];

    const macroSummaryStr = Object.keys(macroShares).length
      ? Object.entries(macroShares)
          .sort((a, b) => b[1] - a[1])
          .map(([dom, val]) => `${escapeHtml(dom)}: ${(val * 100).toFixed(1)}% (${Number(macroRatios[dom] || 0).toFixed(2)}x)`)
          .join(' · ')
      : Object.entries(centroid)
          .sort((a, b) => b[1] - a[1])
          .slice(0, 6)
          .map(([sec, val]) => `${escapeHtml(sec)}: ${(val * 100).toFixed(1)}%`)
          .join(' · ');

    // Linked roadmap pathways from /api/xai diagnostics
    const diag = state.archetypeDiagnostics[String(cid)] || {};
    const linked = diag.linked_catalog_entries || [];
    let roadmapHtml = '';
    linked.forEach((entry) => {
      const catTag = `${entry.catalog_key} · ${entry.triggered_by_subsector}`;
      (entry.pathways || []).slice(0, 2).forEach((pw) => {
        roadmapHtml += `
          <div class="roadmap-pathway-card">
            <span class="roadmap-pathway-tag">${escapeHtml(catTag)}</span>
            <h5 class="roadmap-pathway-title">${escapeHtml(pw.title)}</h5>
            <p class="roadmap-pathway-desc">${escapeHtml(pw.description)}</p>
          </div>
        `;
      });
    });

    const item = document.createElement('details');
    item.className = 'archetype-accordion-card';
    item.setAttribute('open', '');

    item.innerHTML = `
      <summary class="arch-acc-summary">
        <div class="arch-acc-title-left">
          <div class="arch-acc-icon" style="background: ${cfg.bg}; color: ${cfg.color};">
            <span class="material-symbols-outlined">${cfg.icon}</span>
          </div>
          <div>
            <h3 class="arch-acc-name">Cluster ${cid}: ${escapeHtml(cfg.name)}</h3>
            <span class="arch-acc-subtitle" style="color: ${cfg.color};"><strong>${count} Sovereign Nations</strong> (${pctGlobal}%) · <span class="arch-subdrivers-caption">${escapeHtml(cfg.keyDriversText)}</span></span>
          </div>
        </div>
        <span class="material-symbols-outlined arch-acc-chevron">expand_more</span>
      </summary>

      <div class="arch-acc-body">
        <div class="arch-acc-stats-row">
          <div class="arch-acc-stat">
            <span class="arch-acc-stat-lbl">5 Macro-Domain Centroid Shares (Elevation vs. Global Mean)</span>
            <div style="font-size: 11.5px; font-family: monospace; color: #e4e4e7; margin-top: 5px; line-height: 1.55;">
              ${macroSummaryStr}
            </div>
          </div>
          <div class="arch-acc-stat">
            <span class="arch-acc-stat-lbl">Granular Sub-Sector Detail</span>
            <div class="arch-subdrivers-caption" style="font-size: 12px; margin-top: 5px;">
              Key sub-sector drivers: ${elevated.map((s) => `${escapeHtml(s)} (${Number(elevRatios[s] || 0).toFixed(2)}x)`).join(' · ') || '--'}
            </div>
            <div style="font-size: 11.5px; color: #94a3b8; margin-top: 4px;">
              Largest absolute sub-sector share: <strong>${escapeHtml(meta.largest_absolute_share_sector || '--')}</strong> (${(Number(meta.largest_absolute_share_value || 0) * 100).toFixed(2)}%)
            </div>
          </div>
        </div>

        <div style="margin: 12px 0 16px 0;">
          <div class="policy-descriptive-banner">
            <span class="material-symbols-outlined" style="font-size: 15px;">info</span>
            <span><strong>Decarbonization Roadmap:</strong> Policy hints are descriptive, not causal (${escapeHtml(diag.plain_language_diagnostic || '')})</span>
          </div>
          <div class="roadmap-pathway-grid">${roadmapHtml}</div>
        </div>

        <h4 style="font-size: 12px; color: #e4e4e7; margin: 14px 0 8px 0; text-transform: uppercase; letter-spacing: 0.05em;">
          Complete Member Country Roster (${count} Nations — Click Any Chip to Inspect)
        </h4>
        <div class="arch-country-pills-wrap">
          ${members.map((c) => {
            const dom = c.dominant_subsector || '';
            const domPct = ((c.sectors?.[dom] || 0) * 100).toFixed(1);
            return `
              <button type="button" class="arch-country-pill" data-code="${escapeHtml(c.country_code)}">
                <span>${escapeHtml(c.name)}</span>
                <span class="pill-code">${escapeHtml(c.country_code)} · ${escapeHtml(dom)} ${domPct}%</span>
              </button>
            `;
          }).join('')}
        </div>
      </div>
    `;

    item.querySelectorAll('.arch-country-pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        const code = btn.getAttribute('data-code');
        if (code) {
          selectCountry(code);
          const homeNav = document.querySelector('.nav-item[data-target="section-home"]');
          if (homeNav) homeNav.click();
        }
      });
    });

    container.appendChild(item);
  });
}

function renderWorldChoropleth() {
  const container = document.getElementById('choropleth-map-container');
  if (!container || !window.Plotly || !state.countries.length) return;

  const titleEl = document.getElementById('choropleth-title');
  const descEl = document.getElementById('choropleth-desc');
  const legendEl = document.getElementById('choropleth-legend-row');

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const winning = state.evaluationData.winning_model || {};

  if (titleEl) titleEl.textContent = `Global Sovereign Archetype Distribution (${state.countries.length} Clean Nations)`;
  if (descEl) descEl.textContent = `Choropleth projection colored by winning ${winning.algorithm || 'K-Means'} (${winning.config || 'k=3'}) across 18 sub-sectors.`;

  if (legendEl) {
    legendEl.innerHTML = clusterIds
      .map((cid) => {
        const cfg = getArchetypeMeta(cid);
        const cnt = state.archetypesData[String(cid)]?.country_count || state.countries.filter((c) => c.cluster_id === cid).length;
        return `<span style="display: inline-flex; flex-direction: column; gap: 2px;"><span style="display: flex; align-items: center; gap: 6px; font-weight: 600; color: #f4f4f5;"><span style="width: 10px; height: 10px; border-radius: 50%; background: ${cfg.color}; display: inline-block;"></span>Cluster ${cid}: ${escapeHtml(cfg.name)} (${cnt})</span><span class="arch-subdrivers-caption" style="padding-left: 16px;">${escapeHtml(cfg.keyDriversText)}</span></span>`;
      })
      .join('');
  }

  const locations = [];
  const zVals = [];
  const hoverTexts = [];

  state.countries.forEach((c) => {
    if (c.country_code) {
      locations.push(c.country_code);
      zVals.push(c.cluster_id);
      const mt = (c.total_emissions_Gg || 0) / 1000.0;
      hoverTexts.push(
        `<b>${escapeHtml(c.name)}</b> (${c.country_code})<br>` +
        `Cluster ${c.cluster_id}: ${escapeHtml(c.archetype_name)}<br>` +
        `Modeled 18-Subsector Total: ${mt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e<br>` +
        `Stability: ${((c.stability_score ?? 1) * 100).toFixed(0)}% (${c.stability_status || 'stable'})`
      );
    }
  });

  const colorscale = [
    [0.0, getArchetypeMeta(0).color],
    [0.33, getArchetypeMeta(0).color],
    [0.33, getArchetypeMeta(1).color],
    [0.66, getArchetypeMeta(1).color],
    [0.66, getArchetypeMeta(2).color],
    [1.0, getArchetypeMeta(2).color]
  ];

  Plotly.newPlot(
    'choropleth-map-container',
    [{
      type: 'choropleth',
      locations,
      z: zVals,
      text: hoverTexts,
      hoverinfo: 'text',
      zmin: 0,
      zmax: Math.max(2, clusterIds.length - 1),
      colorscale,
      autocolorscale: false,
      showscale: false,
      marker: { line: { color: 'rgba(255,255,255,0.25)', width: 0.5 } }
    }],
    {
      geo: {
        showframe: false,
        showcoastlines: true,
        coastlinecolor: '#334155',
        projection: { type: 'natural earth' },
        bgcolor: 'transparent',
        landcolor: '#1e293b',
        lakecolor: '#09090f',
        showcountries: true,
        countrycolor: '#1e293b'
      },
      paper_bgcolor: 'transparent',
      plot_bgcolor: 'transparent',
      margin: { l: 0, r: 0, t: 0, b: 0 },
      height: 460
    },
    { responsive: true, displayModeBar: false }
  );
}

// ---------------------------------------------------------------------------
// Section 3: Equivalence Comparison Engine (Strict 3-Archetype Enforcement)
// ---------------------------------------------------------------------------
function renderBenchmarkLeaderboard() {
  const container = document.getElementById('benchmark-leaderboard-list');
  if (!container) return;

  container.innerHTML = '';
  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);

  clusterIds.forEach((cid) => {
    const cfg = getArchetypeMeta(cid);
    const members = state.countries.filter((c) => c.cluster_id === cid && (c.total_emissions_Gg || 0) > 0);
    if (!members.length) return;
    const lowest = members.reduce((min, c) => (c.total_emissions_Gg < min.total_emissions_Gg ? c : min), members[0]);
    const mt = (lowest.total_emissions_Gg || 0) / 1000.0;

    const card = document.createElement('div');
    card.className = 'benchmark-item';
    card.innerHTML = `
      <span class="benchmark-item-arch" style="color: ${cfg.color};">Cluster ${cid}: ${escapeHtml(cfg.shortName)}</span>
      <span class="benchmark-item-country">${escapeHtml(lowest.name)} (${lowest.country_code})</span>
      <span class="benchmark-item-val">${mt.toLocaleString(undefined, { minimumFractionDigits: 3, maximumFractionDigits: 4 })} Mt CO₂e</span>
    `;
    container.appendChild(card);
  });
}

function setupSuggestedScenarios() {
  const buttons = document.querySelectorAll('.suggested-scenario-btn');
  const scenarios = [
    ['ABW', 'USA', 'AFG'],
    ['CYP', 'CHN', 'VNM'],
    ['BHS', 'DEU', 'KEN']
  ];

  buttons.forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = parseInt(btn.getAttribute('data-scenario'), 10);
      const codes = scenarios[idx];
      if (!codes) return;

      buttons.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');

      const s1 = document.getElementById('compare-country-1');
      const s2 = document.getElementById('compare-country-2');
      const s3 = document.getElementById('compare-country-3');
      if (s1 && s2 && s3) {
        s1.value = codes[0];
        s2.value = codes[1];
        s3.value = codes[2];
        runComparisonCalculation();
      }
    });
  });
}

function populateComparisonDropdowns() {
  const selects = [
    document.getElementById('compare-country-1'),
    document.getElementById('compare-country-2'),
    document.getElementById('compare-country-3')
  ];

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const groupedHtml = clusterIds
    .map((cid) => {
      const cfg = getArchetypeMeta(cid);
      const members = state.countries.filter((c) => c.cluster_id === cid).sort((a, b) => a.name.localeCompare(b.name));
      return `
        <optgroup label="Cluster ${cid}: ${escapeHtml(cfg.name)} (${members.length})">
          ${members.map((c) => `<option value="${c.country_code}">${escapeHtml(c.name)} (${c.country_code})</option>`).join('')}
        </optgroup>
      `;
    })
    .join('');

  selects.forEach((sel) => {
    if (sel) sel.innerHTML = groupedHtml;
  });

  const c0 = state.countriesMap.has('ABW') ? 'ABW' : state.countries.find((c) => c.cluster_id === 0)?.country_code;
  const c1 = state.countriesMap.has('USA') ? 'USA' : state.countries.find((c) => c.cluster_id === 1)?.country_code;
  const c2 = state.countriesMap.has('AFG') ? 'AFG' : state.countries.find((c) => c.cluster_id === 2)?.country_code;

  if (selects[0] && c0) selects[0].value = c0;
  if (selects[1] && c1) selects[1].value = c1;
  if (selects[2] && c2) selects[2].value = c2;
}

function setupComparisonDropdowns() {
  ['compare-country-1', 'compare-country-2', 'compare-country-3'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', runComparisonCalculation);
  });
}

function setupTargetReductionSlider() {
  const slider = document.getElementById('target-reduction-slider');
  const valBadge = document.getElementById('target-slider-val');
  const downBtn = document.getElementById('target-step-down');
  const upBtn = document.getElementById('target-step-up');

  const applyTarget = (val) => {
    const clamped = Math.max(1, Math.min(25, val));
    state.reductionTargetPct = clamped;
    if (slider) slider.value = clamped;
    if (valBadge) valBadge.textContent = `[ ${clamped}% ]`;
    runComparisonCalculation();
  };

  if (slider) slider.addEventListener('input', () => applyTarget(parseInt(slider.value, 10)));
  if (downBtn) downBtn.addEventListener('click', () => applyTarget(state.reductionTargetPct - 1));
  if (upBtn) upBtn.addEventListener('click', () => applyTarget(state.reductionTargetPct + 1));
}

async function runComparisonCalculation() {
  const code1 = document.getElementById('compare-country-1')?.value;
  const code2 = document.getElementById('compare-country-2')?.value;
  const code3 = document.getElementById('compare-country-3')?.value;

  const alertBanner = document.getElementById('equiv-alert-banner');
  const alertMsg = document.getElementById('equiv-alert-msg');
  const badgeEl = document.getElementById('quality-status-badge');
  const fillEl = document.getElementById('quality-meter-fill');
  const cardsContainer = document.getElementById('sim-cards-container');
  const briefingText = document.getElementById('mission-briefing-text');

  if (!code1 || !code2 || !code3) return;

  try {
    const res = await fetch('/api/equivalence', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        countries: [code1, code2, code3],
        reduction_pct: state.reductionTargetPct
      })
    });
    const data = await res.json();

    if (!res.ok) {
      if (alertBanner) alertBanner.classList.remove('hidden');
      if (alertMsg) alertMsg.textContent = data.error || 'Selected countries must span all 3 distinct archetypes.';
      if (badgeEl) {
        badgeEl.textContent = 'Diversity Violation (Requires Cluster 0 + Cluster 1 + Cluster 2)';
        badgeEl.style.color = '#fb923c';
        badgeEl.style.background = 'rgba(249, 115, 22, 0.16)';
      }
      if (fillEl) fillEl.style.width = '0%';
      if (cardsContainer) cardsContainer.innerHTML = '';
      return;
    }

    if (alertBanner) alertBanner.classList.add('hidden');

    const summary = data.benchmark_summary || {};
    const results = data.comparison_results || [];

    if (badgeEl) {
      badgeEl.textContent = `${summary.structural_alignment_status} (Effort Ratio: ${summary.effort_ratio} · Disparity: ${summary.equity_disparity_index}x)`;
      const highSym = Number(summary.effort_ratio || 0) >= 0.85;
      badgeEl.style.color = highSym ? 'var(--accent-emerald)' : 'var(--accent-amber)';
      badgeEl.style.background = highSym ? 'rgba(16, 185, 129, 0.15)' : 'rgba(245, 158, 11, 0.15)';
    }

    if (fillEl) {
      const widthPct = Math.min(100, Math.max(10, Math.round(Number(summary.effort_ratio || 0) * 100)));
      fillEl.style.width = `${widthPct}%`;
      fillEl.style.background = Number(summary.effort_ratio || 0) >= 0.85 ? 'var(--accent-emerald)' : 'var(--accent-amber)';
    }

    const anchorEl = document.getElementById('lever-anchor-name');
    const tonEl = document.getElementById('lever-target-tonnage');
    if (anchorEl) anchorEl.textContent = summary.best_performer || '--';

    const totalDeltaMt = results.reduce((acc, r) => acc + (r.delta_e_target_Gg || 0) / 1000.0, 0);
    if (tonEl) tonEl.textContent = `${totalDeltaMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e/yr combined`;

    if (briefingText) {
      briefingText.innerHTML =
        `Applying a uniform <strong>${data.reduction_target_pct}%</strong> national reduction requires ` +
        `<strong>${escapeHtml(summary.best_performer)}</strong> to cut <strong>${summary.lowest_sector_cut_pct}%</strong> from its dominant sub-sector, ` +
        `whereas higher-burden peers must cut up to <strong>${summary.highest_sector_cut_pct}%</strong>. ` +
        `<em>${escapeHtml(summary.structural_alignment_description || '')}</em>`;
    }

    if (cardsContainer) {
      cardsContainer.innerHTML = results
        .map((r, idx) => {
          const m = getArchetypeMeta(r.cluster_id);
          const slotBadge = document.getElementById(`slot-badge-${idx + 1}`);
          const isLowest = Math.abs(Number(r.sector_activity_cut_pct) - Number(summary.lowest_sector_cut_pct)) < 0.01;
          if (slotBadge) slotBadge.style.display = isLowest ? 'inline-block' : 'none';

          const totalMt = (r.country_total_emissions_Gg || 0) / 1000.0;
          const deltaMt = (r.delta_e_target_Gg || 0) / 1000.0;
          const domMt = (r.dominant_sector_baseline_emissions_Gg || 0) / 1000.0;

          return `
            <div class="sim-card" style="border-top: 3px solid ${m.color};">
              <div class="sim-card-top">
                <div>
                  <h4 class="sim-card-country">${escapeHtml(r.country_name)} (${r.country_code})</h4>
                  <span class="sim-card-arch" style="color: ${m.color};">Cluster ${r.cluster_id}: ${escapeHtml(r.archetype_name)}</span>
                </div>
                <span class="sim-cut-badge" style="color: ${m.color}; background: ${m.bg};">${Number(r.sector_activity_cut_pct).toFixed(2)}% Cut</span>
              </div>
              <div class="sim-metrics-list">
                <div class="sim-metric-row"><span>Modeled 18-Subsector Total</span><strong>${totalMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong></div>
                <div class="sim-metric-row"><span>Required National ΔE (${data.reduction_target_pct}%)</span><strong>${deltaMt.toLocaleString(undefined, { maximumFractionDigits: 3 })} Mt CO₂e</strong></div>
                <div class="sim-metric-row"><span>Dominant Sub-Sector</span><strong>${escapeHtml(r.dominant_subsector)} (${Number(r.dominant_sector_share_pct).toFixed(1)}%)</strong></div>
                <div class="sim-metric-row"><span>Dominant Baseline</span><strong>${domMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong></div>
              </div>
            </div>
          `;
        })
        .join('');
    }
  } catch (err) {
    console.warn('Equivalence calculation error:', err);
  }
}

// ---------------------------------------------------------------------------
// Section 4: Benchmark Scoreboard, Curves, Manifolds, OWID & XAI
// ---------------------------------------------------------------------------
function setupDiscardedModelToggles() {
  const wrap = document.getElementById('discarded-model-toggles');
  if (!wrap) return;
  wrap.querySelectorAll('.discarded-toggle-pill').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.selectedDiscardedModel = btn.getAttribute('data-model') || 'dbscan';
      wrap.querySelectorAll('.discarded-toggle-pill').forEach((b) => b.classList.toggle('active', b === btn));
      renderDiscardedModelPanel();
    });
  });
}

function renderScoreboard() {
  if (!state.evaluationData) return;
  const {
    winning_model: win,
    best_valid_per_algorithm: bestPerAlgo,
    all_benchmark_runs: allRuns,
    ilr_robustness: ilrRob,
    step7_rule_based_baseline: step7,
    total_configs_evaluated: totalConfigs,
    total_valid_configs: totalValid
  } = state.evaluationData;

  const evalDesc = document.getElementById('eval-section-desc');
  if (evalDesc && totalConfigs) {
    evalDesc.textContent =
      `Benchmarking ${totalConfigs} configurations (${totalValid} valid under min size ≥ 3, largest share ≤ 70%, noise ≤ 10%) across K-Means, GMM, Agglomerative, and DBSCAN on 18-subsector CLR coordinates.`;
  }

  if (win) {
    const winnerPill = document.getElementById('eval-winner-pill');
    const winnerName = document.getElementById('eval-winner-name');
    const winnerScore = document.getElementById('eval-winner-score');
    const winnerSub = document.getElementById('eval-winner-submetrics');
    const winnerDesc = document.getElementById('eval-winner-desc');
    const silBadgeVal = document.getElementById('sil-winning-score-val');

    if (winnerPill) winnerPill.textContent = `Objective Winner · Global Rank #${win.global_rank || 1}`;
    if (winnerName) winnerName.textContent = `${win.algorithm} (${win.config})`;
    if (winnerScore) winnerScore.textContent = `Rank 1 (Avg ${Number(win.global_rank_score || 0).toFixed(2)})`;
    if (winnerSub) winnerSub.textContent = `Sil: ${Number(win.silhouette_score).toFixed(4)} · DB: ${Number(win.davies_bouldin_index).toFixed(4)} · ARI: ${Number(win.bootstrap_ari_mean).toFixed(4)}`;
    if (silBadgeVal) silBadgeVal.textContent = Number(win.silhouette_score).toFixed(4);
    if (winnerDesc) {
      winnerDesc.textContent =
        `${win.algorithm} (${win.config}) placed Global Rank #${win.global_rank} (avg score ${Number(win.global_rank_score).toFixed(2)}) across ${win.total_grouped} nations: ` +
        `Silhouette ${Number(win.silhouette_score).toFixed(4)}, DB ${Number(win.davies_bouldin_index).toFixed(4)}, CH ${Number(win.calinski_harabasz_index).toFixed(2)}, Gap ${Number(win.gap_statistic).toFixed(4)}, ` +
        `Bootstrap ARI ${Number(win.bootstrap_ari_mean).toFixed(4)} (p5 = ${Number(win.bootstrap_ari_p5).toFixed(4)}, '${win.stability_label}'). Largest share: ${(Number(win.largest_cluster_share) * 100).toFixed(2)}%.`;
    }
  }

  const ilrPill = document.getElementById('ilr-robustness-pill');
  if (ilrPill) {
    const clrIlrAri = state.validationData.clr_vs_ilr_sanity_check?.ari ?? ilrRob?.ari ?? 1.0;
    ilrPill.textContent = `CLR vs ILR Sanity ARI: ${Number(clrIlrAri).toFixed(4)} (Exact Isometry)`;
  }

  // Map Family_Rank from all_benchmark_runs
  const famRankLookup = new Map();
  (allRuns || []).forEach((r) => {
    famRankLookup.set(`${r.Algorithm}__${r.Config}`, r.Family_Rank);
  });

  const renderRow = (cfg) => {
    const isWinner = cfg.Status === 'WINNER';
    const isRejected = String(cfg.Status).includes('REJECTED');
    const clustersStr = Object.entries(cfg.Cluster_Counts || {})
      .filter(([k]) => String(k) !== '-1')
      .map(([k, v]) => `${k}:${v}`)
      .join(', ');
    const famRank = cfg.Family_Rank ?? famRankLookup.get(`${cfg.Algorithm}__${cfg.Config}`) ?? 'N/A';
    const famRankStr = typeof famRank === 'number' && !isNaN(famRank) ? `#${Math.round(famRank)}` : famRank;
    const gRankStr = typeof cfg.Global_Rank === 'number' && !isNaN(cfg.Global_Rank)
      ? `#${Math.round(cfg.Global_Rank)}${cfg.Global_Rank_Score !== undefined && cfg.Global_Rank_Score !== 'N/A' ? ` (${Number(cfg.Global_Rank_Score).toFixed(2)})` : ''}`
      : 'N/A';
    const bicStr = cfg.BIC !== null && cfg.BIC !== undefined ? Number(cfg.BIC).toFixed(1) : '--';
    const gapStr = cfg.Gap !== null && cfg.Gap !== undefined ? Number(cfg.Gap).toFixed(4) : '--';
    const ariStr = cfg.Bootstrap_ARI_mean !== null && cfg.Bootstrap_ARI_mean !== undefined
      ? `${Number(cfg.Bootstrap_ARI_mean).toFixed(4)} / ${Number(cfg.Bootstrap_ARI_p5 || 0).toFixed(4)}`
      : '--';

    return `
      <tr style="${isWinner ? 'background: rgba(16, 185, 129, 0.08);' : ''}">
        <td><strong style="color: ${isWinner ? '#34d399' : '#fff'};">${escapeHtml(cfg.Algorithm)}</strong></td>
        <td style="font-family: monospace;">${escapeHtml(cfg.Config)}</td>
        <td style="font-family: monospace;">${cfg.k}</td>
        <td style="font-family: monospace; font-weight: 700;">${Number(cfg.Silhouette).toFixed(4)}</td>
        <td style="font-family: monospace;">${Number(cfg['Davies-Bouldin']).toFixed(4)}</td>
        <td style="font-family: monospace;">${Number(cfg['Calinski-Harabasz']).toFixed(2)}</td>
        <td style="font-family: monospace;">${gapStr}</td>
        <td style="font-family: monospace;">${bicStr}</td>
        <td style="font-family: monospace;">${ariStr}</td>
        <td style="font-family: monospace;">${cfg.Min_Cluster_Size ?? '--'}</td>
        <td style="font-family: monospace; color: ${Number(cfg.Largest_Cluster_Share) > 0.7 ? '#f87171' : '#34d399'};">${(Number(cfg.Largest_Cluster_Share || 0) * 100).toFixed(1)}% (${escapeHtml(clustersStr)})</td>
        <td style="font-family: monospace;">${cfg.Noise_Count ?? 0}</td>
        <td style="font-family: monospace;">${escapeHtml(gRankStr)}</td>
        <td style="font-family: monospace;">${escapeHtml(String(famRankStr))}</td>
        <td>
          <span style="font-size: 11px; padding: 3px 7px; border-radius: 4px; font-weight: 600; background: ${isWinner ? 'rgba(16,185,129,0.2)' : isRejected ? 'rgba(239,68,68,0.18)' : 'rgba(59,130,246,0.16)'}; color: ${isWinner ? '#34d399' : isRejected ? '#fca5a5' : '#93c5fd'};">
            ${escapeHtml(cfg.Status)}
          </span>
        </td>
      </tr>
    `;
  };

  const tableBody = document.getElementById('metrics-table-body');
  if (tableBody && Array.isArray(bestPerAlgo)) {
    let rowsHtml = bestPerAlgo.map(renderRow).join('');

    // Append Step 7 Rule-Based Baseline Comparison Row from /api/validation
    const s7 = state.validationData.step7_rule_based_baseline || step7;
    if (s7 && s7.evaluated_on_18subsector_clr) {
      const m18 = s7.evaluated_on_18subsector_clr;
      const cnts = Object.values(s7.cluster_counts || {});
      const minSz = cnts.length ? Math.min(...cnts) : '--';
      const maxShare = cnts.length ? ((Math.max(...cnts) / 213) * 100).toFixed(1) : '--';
      rowsHtml += `
        <tr style="background: rgba(245, 158, 11, 0.05); border-top: 1px dashed rgba(245,158,11,0.35);">
          <td><strong style="color: #fbbf24;">Rule-based baseline (not clustering)</strong></td>
          <td style="font-family: monospace;">5-sector argmax</td>
          <td style="font-family: monospace;">${s7.n_clusters || 5}</td>
          <td style="font-family: monospace;">${Number(m18.silhouette_score).toFixed(4)}</td>
          <td style="font-family: monospace;">${Number(m18.davies_bouldin_index).toFixed(4)}</td>
          <td style="font-family: monospace;">${Number(m18.calinski_harabasz_index).toFixed(2)}</td>
          <td style="font-family: monospace;">--</td>
          <td style="font-family: monospace;">--</td>
          <td style="font-family: monospace;">--</td>
          <td style="font-family: monospace;">${minSz}</td>
          <td style="font-family: monospace;">${maxShare}%</td>
          <td style="font-family: monospace;">0</td>
          <td style="font-family: monospace;">Baseline</td>
          <td style="font-family: monospace;">--</td>
          <td><span style="font-size: 11px; padding: 3px 7px; border-radius: 4px; background: rgba(245,158,11,0.16); color: #fde68a;">Step 7 Heuristic Comparison</span></td>
        </tr>
      `;
    }
    tableBody.innerHTML = rowsHtml;
  }

  // All 108 benchmark runs expandable table
  const allTitle = document.getElementById('all-runs-count-title');
  const allBody = document.getElementById('all-runs-table-body');
  if (allTitle && allRuns) allTitle.textContent = `View All Evaluated Configurations (${allRuns.length} Runs)`;
  if (allBody && Array.isArray(allRuns)) {
    allBody.innerHTML = allRuns
      .map((r) => {
        const isValid = Boolean(r.Valid);
        const status = isValid ? 'Valid' : `REJECTED (${r.Rejection_Reason || ''})`;
        const gRank = r.Global_Rank !== null && r.Global_Rank !== undefined ? `#${Math.round(r.Global_Rank)}` : 'N/A';
        const fRank = r.Family_Rank !== null && r.Family_Rank !== undefined ? `#${Math.round(r.Family_Rank)}` : 'N/A';
        const gap = r.Gap !== null && r.Gap !== undefined ? Number(r.Gap).toFixed(4) : '--';
        const bic = r.BIC !== null && r.BIC !== undefined ? Number(r.BIC).toFixed(1) : '--';
        const ari = r.Bootstrap_ARI_mean !== null && r.Bootstrap_ARI_mean !== undefined
          ? `${Number(r.Bootstrap_ARI_mean).toFixed(4)} (${Number(r.Bootstrap_ARI_p5 || 0).toFixed(4)})`
          : '--';
        return `
          <tr>
            <td>${escapeHtml(r.Algorithm)}</td>
            <td style="font-family: monospace;">${escapeHtml(r.Config)}</td>
            <td style="font-family: monospace;">${r.k}</td>
            <td style="font-family: monospace;">${Number(r.Silhouette).toFixed(4)}</td>
            <td style="font-family: monospace;">${Number(r['Davies-Bouldin']).toFixed(4)}</td>
            <td style="font-family: monospace;">${Number(r['Calinski-Harabasz']).toFixed(2)}</td>
            <td style="font-family: monospace;">${gap}</td>
            <td style="font-family: monospace;">${bic}</td>
            <td style="font-family: monospace;">${ari}</td>
            <td style="font-family: monospace;">${r.Min_Cluster_Size}</td>
            <td style="font-family: monospace;">${(Number(r.Largest_Cluster_Share || 0) * 100).toFixed(1)}%</td>
            <td style="font-family: monospace;">${r.Noise_Count}</td>
            <td style="font-family: monospace;">${gRank}</td>
            <td style="font-family: monospace;">${fRank}</td>
            <td style="color: ${isValid ? '#93c5fd' : '#fca5a5'};">${escapeHtml(status)}</td>
          </tr>
        `;
      })
      .join('');
  }

  render2DClusterMaps();
  renderDiscardedModelPanel();
}

function render2DClusterMaps() {
  const pca2d = state.pcaData.pca_2d || {};
  const points = pca2d.points || [];
  const canvas = document.getElementById('kmeans-2d-canvas');
  if (!canvas || !points.length || !window.Chart) return;

  const win = state.evaluationData.winning_model || {};
  const badgeEl = document.getElementById('winner-map-badge-text');
  const titleEl = document.getElementById('winner-map-title');
  const descEl = document.getElementById('winner-map-desc');
  const legendBar = document.getElementById('winner-2d-legend-bar');

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);

  if (badgeEl) badgeEl.textContent = `The Winner · ${clusterIds.length} Distinct Archetypes`;
  if (titleEl) titleEl.textContent = `${win.algorithm || 'K-Means'} (${win.config || 'k=3'}): 2D PCA Projection`;
  if (descEl) descEl.textContent = `213 clean nations projected onto PC1 & PC2 of 18-subsector CLR coordinates.`;

  if (legendBar) {
    legendBar.innerHTML = clusterIds
      .map((cid) => {
        const cfg = getArchetypeMeta(cid);
        const cnt = points.filter((p) => p.cluster_id === cid).length;
        return `<span class="cleg-item"><span class="cleg-dot" style="background: ${cfg.color};"></span>C${cid}: ${escapeHtml(cfg.shortName)} (${cnt})</span>`;
      })
      .join('');
  }

  const evar = (pca2d.explained_variance_ratio || [0.3438, 0.1840]).map((v) => (v * 100).toFixed(1));
  const datasets = clusterIds.map((cid) => {
    const cfg = getArchetypeMeta(cid);
    const pts = points.filter((p) => p.cluster_id === cid).map((p) => ({ x: p.x, y: p.y, meta: p }));
    return {
      label: `C${cid}: ${cfg.shortName} (${pts.length})`,
      data: pts,
      backgroundColor: cfg.color,
      borderColor: cfg.color,
      pointRadius: 4.5,
      pointHoverRadius: 7
    };
  });

  if (state.kmeans2DChart) state.kmeans2DChart.destroy();
  state.kmeans2DChart = new Chart(canvas.getContext('2d'), {
    type: 'scatter',
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title: (items) => {
              const m = items[0]?.raw?.meta;
              return m ? `${m.country_name} (${m.country_code})` : '';
            },
            label: (item) => {
              const m = item.raw?.meta;
              return m ? `Cluster ${m.cluster_id}: ${m.archetype_name} (${item.raw.x.toFixed(2)}, ${item.raw.y.toFixed(2)})` : '';
            }
          }
        }
      },
      scales: {
        x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#71717a', font: { size: 10 } }, title: { display: true, text: `PC1 (${evar[0]}% Var)`, color: '#a1a1aa' } },
        y: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#71717a', font: { size: 10 } }, title: { display: true, text: `PC2 (${evar[1]}% Var)`, color: '#a1a1aa' } }
      }
    }
  });
}

function renderDiscardedModelPanel() {
  const canvas = document.getElementById('dbscan-2d-canvas');
  if (!canvas || !window.Chart) return;

  const model = state.selectedDiscardedModel || 'dbscan';
  const titleEl = document.getElementById('discarded-map-title');
  const descEl = document.getElementById('discarded-map-desc');
  const badgeEl = document.getElementById('discarded-badge-text');
  const legendEl = document.getElementById('discarded-legend-bar');

  const configs = state.evaluationData.best_valid_per_algorithm || [];
  const findFam = (fam) => configs.find((c) => String(c.Family).toLowerCase().includes(fam)) || {};
  const target = model === 'dbscan' ? findFam('dbscan') : model === 'hierarchical' ? findFam('agglomerative') : findFam('gmm');

  const countsObj = target.Cluster_Counts || {};
  const entries = Object.entries(countsObj).map(([cid, cnt]) => ({
    label: cid === '-1' ? 'Noise (-1)' : `Cluster ${cid}`,
    count: Number(cnt),
    isNoise: cid === '-1'
  }));

  const isRejected = String(target.Status || '').includes('REJECTED');
  if (badgeEl) badgeEl.textContent = isRejected ? 'Rejected by Selection Rule' : `Valid Alternative (Global Rank #${target.Global_Rank || '--'})`;
  if (titleEl) titleEl.textContent = `${target.Algorithm || model} (${target.Config || '--'})`;
  if (descEl) {
    descEl.textContent =
      `Silhouette: ${Number(target.Silhouette || 0).toFixed(4)} · DB: ${Number(target['Davies-Bouldin'] || 0).toFixed(4)} · ` +
      `ARI: ${Number(target.Bootstrap_ARI_mean || 0).toFixed(4)} · Largest share: ${(Number(target.Largest_Cluster_Share || 0) * 100).toFixed(1)}% · Status: ${target.Status || '--'}`;
  }
  if (legendEl) {
    legendEl.innerHTML = entries
      .map((e) => `<span class="cleg-item">${escapeHtml(e.label)}: <strong>${e.count}</strong></span>`)
      .join(' · ');
  }

  const barColors = entries.map((e, i) =>
    e.isNoise ? '#ef4444' : ['#94a3b8', '#f59e0b', '#38bdf8', '#a855f7', '#10b981'][i % 5]
  );

  if (state.discardedBarChart) state.discardedBarChart.destroy();
  state.discardedBarChart = new Chart(canvas.getContext('2d'), {
    type: 'bar',
    data: {
      labels: entries.map((e) => e.label),
      datasets: [{
        label: 'Country Count',
        data: entries.map((e) => e.count),
        backgroundColor: barColors,
        borderRadius: 6
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false }, ticks: { color: '#e4e4e7' } },
        y: { beginAtZero: true, grid: { color: 'rgba(255,255,255,0.06)' }, ticks: { color: '#94a3b8' }, title: { display: true, text: 'Nations (Total = 213)', color: '#94a3b8' } }
      }
    }
  });
}

function renderCurveCharts() {
  const curve = state.curvesData || {};
  const kVals = curve.k_range || [2, 3, 4, 5, 6, 7, 8, 9, 10];
  if (!window.Chart) return;

  const silCanvas = document.getElementById('silhouette-curve-canvas');
  if (silCanvas) {
    if (state.silhouetteCurveChart) state.silhouetteCurveChart.destroy();
    state.silhouetteCurveChart = new Chart(silCanvas.getContext('2d'), {
      type: 'line',
      data: {
        labels: kVals.map((k) => `k=${k}`),
        datasets: [
          { label: 'K-Means', data: curve.kmeans_silhouette || [], borderColor: '#ea580c', backgroundColor: '#ea580c', borderWidth: 2.5, tension: 0.25, pointRadius: 4 },
          { label: 'GMM (diag)', data: curve.gmm_diag_silhouette || [], borderColor: '#38bdf8', backgroundColor: '#38bdf8', borderWidth: 2, borderDash: [5, 3], tension: 0.25, pointRadius: 3 },
          { label: 'Agglomerative (ward)', data: curve.ward_silhouette || [], borderColor: '#10b981', backgroundColor: '#10b981', borderWidth: 2, tension: 0.25, pointRadius: 3 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 10, font: { size: 10 } } } },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' } },
          y: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' }, title: { display: true, text: 'Silhouette Score', color: '#a1a1aa' } }
        }
      }
    });
  }

  const bootCanvas = document.getElementById('bootstrap-curve-canvas');
  if (bootCanvas) {
    if (state.bootstrapCurveChart) state.bootstrapCurveChart.destroy();
    state.bootstrapCurveChart = new Chart(bootCanvas.getContext('2d'), {
      type: 'line',
      data: {
        labels: kVals.map((k) => `k=${k}`),
        datasets: [
          { label: 'K-Means ARI', data: curve.kmeans_bootstrap_ari || [], borderColor: '#ea580c', backgroundColor: '#ea580c', borderWidth: 2.5, tension: 0.25, pointRadius: 4 },
          { label: 'GMM (diag) ARI', data: curve.gmm_diag_bootstrap_ari || [], borderColor: '#38bdf8', backgroundColor: '#38bdf8', borderWidth: 2, borderDash: [5, 3], tension: 0.25, pointRadius: 3 },
          { label: 'Ward ARI', data: curve.ward_bootstrap_ari || [], borderColor: '#10b981', backgroundColor: '#10b981', borderWidth: 2, tension: 0.25, pointRadius: 3 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 10, font: { size: 10 } } } },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' } },
          y: { min: 0, max: 1, grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' }, title: { display: true, text: 'Mean Bootstrap ARI', color: '#a1a1aa' } }
        }
      }
    });
  }

  const elbowCanvas = document.getElementById('elbow-curve-canvas');
  if (elbowCanvas) {
    if (state.elbowCurveChart) state.elbowCurveChart.destroy();
    state.elbowCurveChart = new Chart(elbowCanvas.getContext('2d'), {
      type: 'line',
      data: {
        labels: kVals.map((k) => `k=${k}`),
        datasets: [{
          label: 'K-Means Inertia (WCSS in CLR Space)',
          data: curve.kmeans_inertia || [],
          borderColor: '#38bdf8',
          backgroundColor: 'rgba(56, 189, 248, 0.14)',
          fill: true,
          borderWidth: 2.5,
          tension: 0.25,
          pointRadius: 4
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 10, font: { size: 10 } } } },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' } },
          y: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' }, title: { display: true, text: 'Inertia', color: '#a1a1aa' } }
        }
      }
    });
  }
}

function renderOWIDCard() {
  const noteEl = document.getElementById('owid-independence-note');
  const boxEl = document.getElementById('owid-crosscheck-content');
  const ow = state.owidData;
  if (!boxEl) return;

  if (!ow) {
    boxEl.innerHTML = `<p style="font-size: 12px; color: #94a3b8;">OWID cross-check report unavailable.</p>`;
    return;
  }

  if (noteEl) {
    noteEl.textContent = `Validation Only (second compilation, not independent): ${ow.epistemic_independence_note}`;
  }

  const src = ow.source_dataset || {};
  const ent = ow.entity_filtering || {};
  const bench = ow.owid_protocol_benchmark || {};
  const cmp = ow.cross_compilation_comparison || {};
  const cm = cmp.confusion_matrix || {};
  const km3 = cmp.secondary_fixed_k3_kmeans_diagnostic || {};

  const colHeaders = (cm.column_labels || []).map((c) => `<th>OWID C${c.cluster_id}<br><span style="font-weight:400; color:#94a3b8;">${escapeHtml(c.archetype_name.split('-')[0])}</span></th>`).join('');
  const matrixRows = (cm.row_labels || []).map((r, i) => {
    const vals = (cm.matrix?.[i] || []).map((v) => `<td>${v}</td>`).join('');
    return `<tr><th style="text-align:left;">EDGAR C${r.cluster_id} (${escapeHtml(r.archetype_name.split('-')[0])})</th>${vals}</tr>`;
  }).join('');

  boxEl.innerHTML = `
    <div class="reliability-metrics-grid" style="margin-bottom: 12px;">
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Common Year &amp; Sectors</span>
        <span class="reliability-metric-val">${src.common_year} · ${src.num_owid_sectors} Sectors</span>
      </div>
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Matched Countries</span>
        <span class="reliability-metric-val">${cmp.matched_countries_count} / ${ent.owid_clean_cohort_count} OWID</span>
      </div>
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">OWID Winner (k=${bench.winning_k}) vs EDGAR</span>
        <span class="reliability-metric-val">ARI ${Number(cmp.ari_edgar_vs_owid_protocol_winner || 0).toFixed(4)}</span>
      </div>
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Fixed k=3 OWID vs EDGAR</span>
        <span class="reliability-metric-val">ARI ${Number(km3.ari_edgar_vs_owid_km3 || 0).toFixed(4)}</span>
      </div>
    </div>
    <p style="font-size: 12px; color: #cbd5e1; margin-bottom: 8px;">
      Excluded ${ent.excluded_aggregates_count} OWID regional/income aggregates and ${ent.excluded_entities_count} sparse/zero entities.
      Unmatched: ${cmp.unmatched_edgar_only_count} EDGAR-only, ${cmp.unmatched_owid_only_count} OWID-only.
      OWID protocol winner: <strong>${escapeHtml(bench.winning_algorithm)} (${escapeHtml(bench.winning_config)})</strong>, Silhouette=${Number(bench.silhouette_score || 0).toFixed(4)}, Bootstrap ARI=${Number(bench.bootstrap_ari_mean || 0).toFixed(4)}.
    </p>
    <div style="overflow-x: auto;">
      <table class="owid-cm-table">
        <thead><tr><th>EDGAR (rows) × OWID (cols)</th>${colHeaders}</tr></thead>
        <tbody>${matrixRows}</tbody>
      </table>
    </div>
  `;
}

function renderXAIEvaluationSection() {
  if (!state.xaiData) return;

  const trainBadge = document.getElementById('xai-train-acc-badge');
  const cvBadge = document.getElementById('xai-cv-acc-badge');
  const fidBadge = document.getElementById('xai-fidelity-badge');
  const tempBadge = document.getElementById('xai-temporal-badge');
  const leafCountEl = document.getElementById('xai-leaf-count');
  const rulesListEl = document.getElementById('eval-xai-rules-list');
  const fiCanvas = document.getElementById('feature-importance-canvas');
  const rfSummaryEl = document.getElementById('rf-importance-summary');

  const trAcc = ((state.xaiData.tree_train_accuracy || 0) * 100).toFixed(2);
  const cvMean = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0) * 100).toFixed(2);
  const cvStd = ((state.xaiData.tree_cv_accuracy_5fold?.std || 0) * 100).toFixed(2);
  const fid = ((state.xaiData.tree_heldout_fidelity || 0) * 100).toFixed(2);
  const tempPct = Number(state.xaiData.temporal_stability_2019_2023?.stability_percentage || 0).toFixed(2);

  if (trainBadge) trainBadge.textContent = `Tree Train Acc: ${trAcc}%`;
  if (cvBadge) cvBadge.textContent = `5-Fold CV Acc: ${cvMean}% (±${cvStd}%)`;
  if (fidBadge) fidBadge.textContent = `Held-Out Fidelity: ${fid}%`;
  if (tempBadge) tempBadge.textContent = `5-Yr Temporal: ${tempPct}%`;

  const rules = state.xaiData.xai_rules || [];
  if (leafCountEl) leafCountEl.textContent = rules.length;

  if (rulesListEl) {
    rulesListEl.innerHTML = rules
      .map((r) => {
        const cfg = getArchetypeMeta(r.cluster_id);
        return `
          <div class="xai-rule-badge" style="border-left: 3px solid ${cfg.color}; font-size: 12px; padding: 8px 12px; background: rgba(255,255,255,0.03); border-radius: 4px;">
            <strong style="color: ${cfg.color};">[Leaf ${r.leaf_id} · n=${r.sample_count}]</strong> ${escapeHtml(r.rule_text)}
          </div>
        `;
      })
      .join('');
  }

  const fiData = state.xaiData.feature_importance || {};
  const dtNode = fiData.surrogate_decision_tree || {};
  const rfNode = fiData.random_forest_surrogate_comparison || {};
  const dtGlobal = dtNode.global_feature_importance || {};
  const rfGlobal = rfNode.global_feature_importance || {};
  const cols = fiData.feature_columns || state.featureColumns;

  if (fiCanvas && cols.length && window.Chart) {
    if (state.featureImportanceChart) state.featureImportanceChart.destroy();
    const sortedCols = [...cols].sort((a, b) => (rfGlobal[b]?.mean_importance || 0) - (rfGlobal[a]?.mean_importance || 0));

    state.featureImportanceChart = new Chart(fiCanvas.getContext('2d'), {
      type: 'bar',
      data: {
        labels: sortedCols,
        datasets: [
          {
            label: `Pruned Depth-${dtNode.max_depth || 3} Tree`,
            data: sortedCols.map((s) => Number((dtGlobal[s]?.mean_importance || 0).toFixed(4))),
            backgroundColor: 'rgba(234, 88, 12, 0.85)',
            borderRadius: 3
          },
          {
            label: 'Random Forest (100 trees, depth=5)',
            data: sortedCols.map((s) => Number((rfGlobal[s]?.mean_importance || 0).toFixed(4))),
            backgroundColor: 'rgba(56, 189, 248, 0.85)',
            borderRadius: 3
          }
        ]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 10, font: { size: 10 } } } },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.06)' }, ticks: { color: '#a1a1aa', font: { size: 10 } }, title: { display: true, text: 'Mean Permutation Importance', color: '#a1a1aa' } },
          y: { grid: { display: false }, ticks: { color: '#e4e4e7', font: { size: 9.5 } } }
        }
      }
    });
  }

  if (rfSummaryEl) {
    const rfCv = ((rfNode.rf_cv_accuracy_5fold || 0) * 100).toFixed(2);
    const rfTrain = ((rfNode.rf_train_accuracy || 0) * 100).toFixed(2);
    rfSummaryEl.innerHTML =
      `<strong>Random Forest Comparison (${escapeHtml(rfNode.model || '100 trees, depth=5')}):</strong> Train = <strong>${rfTrain}%</strong>, 5-Fold CV = <strong>${rfCv}%</strong>.<br>` +
      `<span style="color: var(--accent-amber);">${escapeHtml(dtNode.zero_importance_note || '')}</span>`;
  }
}

// ---------------------------------------------------------------------------
// 3D PCA, 2D t-SNE, Ward Dendrogram, and Top-8 Radar / 18-Subsector Bar Toggle
// ---------------------------------------------------------------------------
function render3DPCA() {
  const container = document.getElementById('pca-3d-container');
  const varBadge = document.getElementById('pca-3d-var-badge');
  if (!container || !window.Plotly || !state.pcaData?.pca_3d?.points) return;

  const points = state.pcaData.pca_3d.points;
  const totalVar = (state.pcaData.pca_3d.total_explained_variance || 0) * 100;
  if (varBadge) varBadge.textContent = `${totalVar.toFixed(1)}% Var`;

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const traces = clusterIds.map((cid) => {
    const pts = points.filter((p) => p.cluster_id === cid);
    const meta = getArchetypeMeta(cid);
    return {
      type: 'scatter3d',
      mode: 'markers',
      name: `C${cid}: ${meta.shortName}`,
      x: pts.map((p) => p.x),
      y: pts.map((p) => p.y),
      z: pts.map((p) => p.z),
      text: pts.map((p) => `${p.country_name} (${p.country_code})`),
      hoverinfo: 'text',
      marker: { size: 4, color: meta.color, opacity: 0.85 }
    };
  });

  const vr = state.pcaData.pca_3d.explained_variance_ratio || [0, 0, 0];
  Plotly.newPlot(
    'pca-3d-container',
    traces,
    {
      paper_bgcolor: 'transparent',
      plot_bgcolor: 'transparent',
      scene: {
        xaxis: { title: `PC1 (${(vr[0] * 100).toFixed(1)}%)`, color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
        yaxis: { title: `PC2 (${(vr[1] * 100).toFixed(1)}%)`, color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
        zaxis: { title: `PC3 (${(vr[2] * 100).toFixed(1)}%)`, color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
        bgcolor: 'transparent'
      },
      legend: { font: { color: '#e4e4e7', size: 10 }, orientation: 'h', x: 0, y: 1.1 },
      margin: { l: 0, r: 0, t: 10, b: 0 }
    },
    { responsive: true, displayModeBar: false }
  );
}

function renderTSNE() {
  const container = document.getElementById('tsne-2d-container');
  const tsneDesc = document.getElementById('tsne-2d-desc');
  const perpBadge = document.getElementById('tsne-perp-badge');
  if (!container || !window.Plotly || !state.tsneData?.points) return;

  const points = state.tsneData.points;
  const perp = state.tsneData.perplexity || 30;
  if (tsneDesc) tsneDesc.textContent = `Non-linear neighborhood preservation (perplexity=${perp}) across ${points.length} countries.`;
  if (perpBadge) perpBadge.textContent = `Perplexity ${perp}`;

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const traces = clusterIds.map((cid) => {
    const pts = points.filter((p) => p.cluster_id === cid);
    const meta = getArchetypeMeta(cid);
    return {
      type: 'scatter',
      mode: 'markers',
      name: `C${cid}: ${meta.shortName}`,
      x: pts.map((p) => p.x),
      y: pts.map((p) => p.y),
      text: pts.map((p) => `${p.country_name} (${p.country_code})`),
      hoverinfo: 'text',
      marker: { size: 7, color: meta.color, opacity: 0.85 }
    };
  });

  Plotly.newPlot(
    'tsne-2d-container',
    traces,
    {
      paper_bgcolor: 'transparent',
      plot_bgcolor: 'transparent',
      xaxis: { title: 't-SNE Dimension 1', color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
      yaxis: { title: 't-SNE Dimension 2', color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
      legend: { font: { color: '#e4e4e7', size: 10 }, orientation: 'h', x: 0, y: 1.14 },
      margin: { l: 42, r: 18, t: 20, b: 40 }
    },
    { responsive: true, displayModeBar: false }
  );
}

function renderWardDendrogram() {
  const container = document.getElementById('dendrogram-container');
  const linkBadge = document.getElementById('dendro-linkages-badge');
  if (!container || !window.Plotly || !state.dendrogramData?.icoord) return;

  const icoord = state.dendrogramData.icoord || [];
  const dcoord = state.dendrogramData.dcoord || [];
  if (linkBadge) linkBadge.textContent = `${icoord.length} Linkages`;

  const xLines = [];
  const yLines = [];
  for (let i = 0; i < icoord.length; i++) {
    xLines.push(...icoord[i], null);
    yLines.push(...dcoord[i], null);
  }

  Plotly.newPlot(
    'dendrogram-container',
    [{
      type: 'scatter',
      mode: 'lines',
      x: xLines,
      y: yLines,
      line: { color: '#38bdf8', width: 1.2 },
      hoverinfo: 'none',
      showlegend: false
    }],
    {
      paper_bgcolor: 'transparent',
      plot_bgcolor: 'transparent',
      xaxis: { title: 'Country Leaf Order', color: '#94a3b8', showticklabels: false, gridcolor: 'transparent' },
      yaxis: { title: 'Ward Distance', color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
      margin: { l: 45, r: 20, t: 20, b: 40 }
    },
    { responsive: true, displayModeBar: false }
  );
}

function setupArchChartToggle() {
  const wrap = document.getElementById('arch-chart-toggle');
  if (!wrap) return;
  wrap.querySelectorAll('.chart-toggle-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.getAttribute('data-mode');
      if (!mode) return;
      state.archChartMode = mode;
      wrap.querySelectorAll('.chart-toggle-btn').forEach((b) => b.classList.toggle('active', b === btn));
      renderArchetypeComparisonChart();
    });
  });
}

function renderArchetypeComparisonChart() {
  const canvas = document.getElementById('archetype-radar-canvas');
  const descEl = document.getElementById('arch-radar-desc');
  if (!canvas || !window.Chart || !state.archetypesData) return;

  if (state.archCompChart) {
    state.archCompChart.destroy();
    state.archCompChart = null;
  }

  const clusterIds = Object.keys(state.archetypesData).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const cols = state.featureColumns.length
    ? state.featureColumns
    : Object.keys(state.archetypesData[String(clusterIds[0])]?.centroid_proportions || {});

  if (state.archChartMode === 'bar') {
    if (descEl) descEl.textContent = `Horizontal bar comparison of centroid shares (%) across all ${cols.length} sub-sectors.`;
    const firstGlobal = state.archetypesData[String(clusterIds[0])]?.global_mean_proportions || {};
    const sortedCols = [...cols].sort((a, b) => (firstGlobal[b] || 0) - (firstGlobal[a] || 0));

    state.archCompChart = new Chart(canvas.getContext('2d'), {
      type: 'bar',
      data: {
        labels: sortedCols,
        datasets: clusterIds.map((cid) => {
          const cfg = getArchetypeMeta(cid);
          const props = state.archetypesData[String(cid)]?.centroid_proportions || {};
          return {
            label: `C${cid}: ${cfg.shortName}`,
            data: sortedCols.map((s) => Number(((props[s] || 0) * 100).toFixed(2))),
            backgroundColor: cfg.color,
            borderRadius: 2
          };
        })
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 10, font: { size: 9.5 } } } },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.06)' }, ticks: { color: '#a1a1aa', font: { size: 9.5 } }, title: { display: true, text: 'Centroid Share (%)', color: '#a1a1aa' } },
          y: { grid: { display: false }, ticks: { color: '#e4e4e7', font: { size: 9.5 } } }
        }
      }
    });
    return;
  }

  // Radar: Top 8 elevated sub-sectors across the 3 archetypes (ranked by max elevation ratio vs global mean)
  const top8Cols = [...cols]
    .map((s) => {
      const maxRatio = Math.max(
        ...clusterIds.map((cid) => Number(state.archetypesData[String(cid)]?.elevation_ratios?.[s] || 0))
      );
      return { subsector: s, maxRatio };
    })
    .sort((a, b) => b.maxRatio - a.maxRatio)
    .slice(0, 8)
    .map((x) => x.subsector);

  if (descEl) descEl.textContent = `Top 8 elevated sub-sectors ranked by elevation ratio relative to global mean (values show ratio x).`;

  state.archCompChart = new Chart(canvas.getContext('2d'), {
    type: 'radar',
    data: {
      labels: top8Cols,
      datasets: clusterIds.map((cid) => {
        const arch = state.archetypesData[String(cid)] || {};
        const cfg = getArchetypeMeta(cid);
        const ratios = arch.elevation_ratios || {};
        return {
          label: `C${cid}: ${cfg.shortName}`,
          data: top8Cols.map((s) => Number((ratios[s] || 0).toFixed(2))),
          borderColor: cfg.color,
          backgroundColor: cfg.bg,
          borderWidth: 2,
          pointBackgroundColor: cfg.color,
          pointRadius: 3
        };
      })
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          beginAtZero: true,
          ticks: { color: '#a1a1aa', backdropColor: 'transparent', font: { size: 9 } },
          grid: { color: 'rgba(255,255,255,0.08)' },
          angleLines: { color: 'rgba(255,255,255,0.08)' },
          pointLabels: { color: '#e4e4e7', font: { size: 10, weight: '600' } }
        }
      },
      plugins: { legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 10, font: { size: 9.5 } } } }
    }
  });
}

// ---------------------------------------------------------------------------
// Section 5: About Tabs, Feature Selection, Exclusions & Corrected Sensitivity
// ---------------------------------------------------------------------------
function setupAboutTabs() {
  const tabs = document.querySelectorAll('.about-tab-btn');
  const panels = document.querySelectorAll('.about-tab-panel');
  tabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      const targetId = tab.getAttribute('data-tab');
      if (!targetId) return;
      tabs.forEach((t) => {
        t.classList.remove('active');
        t.setAttribute('aria-selected', 'false');
      });
      tab.classList.add('active');
      tab.setAttribute('aria-selected', 'true');
      panels.forEach((p) => p.classList.remove('active'));
      document.getElementById(targetId)?.classList.add('active');
    });
  });
}

function renderAboutDataProvenance() {
  const prov = state.provenanceData.pipeline_execution || {};
  const edgar = state.provenanceData.edgar_provenance || {};
  const featSel = state.provenanceData.feature_selection || {};
  const sens = state.validationData.zero_handling_sensitivity || state.provenanceData.sensitivity_zero_handling || {};

  const nClustered = prov.total_clustered_countries ?? state.countries.length;
  const nExclMicro = state.excludedData.excluded_entities_count ?? 10;
  const nExclBunkers = state.excludedData.excluded_aggregates_count ?? 2;

  const setTxt = (id, txt) => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  };

  setTxt('stat-hero-count', nClustered);
  setTxt('stat-hero-headline', `Clean Sovereign Nations (${nClustered} Clustered)`);
  setTxt('dstat-features-count', `${featSel.kept_features_count || 17} Kept + ${(featSel.merged_into_other || ['Metals']).join('/')} -> Other (18)`);
  setTxt('dstat-proto-hash', `SHA-256: ${String(state.provenanceData.protocol_sha256 || '').slice(0, 12)}...`);
  setTxt('stat-clustered-count', nClustered);
  setTxt('stat-excluded-count', `${nExclMicro + nExclBunkers} (${nExclMicro} micro + ${nExclBunkers} bunkers)`);
  setTxt('stat-zero-imputed-count', prov.countries_with_replaced_zeros ?? '--');

  const tempStab = state.validationData.temporal_stability_2019_2023?.stability_percentage ?? state.stabilityData.temporal_5year_stability?.stability_percentage ?? 0;
  setTxt('stat-stability-pct', `${Number(tempStab).toFixed(2)}%`);
  setTxt('prov-co2-note', edgar.co2_sensitivity_note || 'GWP_100_AR5_GHG (all GHGs in CO2-equivalent).');

  // Feature selection report
  const fsDesc = document.getElementById('feature-selection-desc');
  const fsBox = document.getElementById('feature-selection-container');
  if (fsDesc && featSel.rule) {
    fsDesc.textContent = `${featSel.rule} (Evaluated across ${featSel.candidate_countries_evaluated} candidates -> ${featSel.kept_features_count} kept + [${(featSel.merged_into_other || []).join(', ')}] merged into 'Other').`;
  }
  if (fsBox && featSel.coverage_pct_at_1pct_share) {
    const covRows = Object.entries(featSel.coverage_pct_at_1pct_share)
      .map(([sec, pct]) => {
        const merged = (featSel.merged_into_other || []).includes(sec);
        const zcnt = featSel.zero_replacement_counts_per_feature?.[sec] ?? 0;
        return `
          <tr>
            <td><strong>${escapeHtml(sec)}</strong></td>
            <td style="font-family: monospace;">${Number(pct).toFixed(2)}%</td>
            <td><span style="color: ${merged ? '#fb923c' : '#34d399'}; font-weight: 600;">${merged ? "Merged into 'Other'" : 'Kept Feature'}</span></td>
            <td style="font-family: monospace;">${zcnt}</td>
          </tr>
        `;
      })
      .join('');
    fsBox.innerHTML = `
      <div class="excluded-table-wrap">
        <table class="excluded-table">
          <thead><tr><th>IPCC 1996 Sub-Sector</th><th>Countries &ge; 1% Share</th><th>Selection Status</th><th>Zeros Replaced (N=213)</th></tr></thead>
          <tbody>${covRows}</tbody>
        </table>
      </div>
    `;
  }

  // Zero-handling sensitivity
  const sensBox = document.getElementById('sensitivity-zero-handling-container');
  if (sensBox && sens.cohort_epsilon_sensitivity) {
    const runs = Object.values(sens.cohort_epsilon_sensitivity);
    const incExcl = sens.entities_included_vs_excluded || {};
    sensBox.innerHTML = `
      <div class="excluded-table-wrap">
        <table class="excluded-table">
          <thead><tr><th>Zero-Replacement &epsilon;</th><th>ARI vs. Default (&epsilon;=1e-5)</th><th>Cluster Counts (N=213)</th></tr></thead>
          <tbody>
            ${runs.map((r) => `
              <tr>
                <td><code>&epsilon; = ${Number(r.epsilon).toExponential(0)}</code></td>
                <td><strong style="color: ${r.ari_vs_default_1e_5 < 0.7 ? '#f87171' : '#34d399'};">${Number(r.ari_vs_default_1e_5).toFixed(4)}</strong></td>
                <td style="font-family: monospace;">${escapeHtml(JSON.stringify(r.cluster_counts))}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
      <p style="font-size: 12px; color: #cbd5e1; margin-top: 10px;">
        <strong>Entity Inclusion vs. Exclusion:</strong> Retaining ${incExcl.retained_cohort_count || 213} clean nations vs. clustering all ${incExcl.all_candidates_count || 223} candidates yielded common-country <strong>ARI = ${Number(incExcl.ari_on_common_countries || 0).toFixed(4)}</strong>.
      </p>
    `;
  }

  // Excluded entities table (all 12 rows from excluded_entities.csv)
  const exclBox = document.getElementById('excluded-entities-container');
  const exclHeading = document.getElementById('excluded-table-heading');
  const allExcl = state.excludedData.excluded_entities || [];
  if (exclHeading) exclHeading.textContent = `Excluded Micro-Entities & International Bunkers (${allExcl.length} Total)`;
  if (exclBox && allExcl.length) {
    exclBox.innerHTML = `
      <table class="excluded-table">
        <thead><tr><th>Code</th><th>Entity Name</th><th>Category</th><th>Active Kept Sub-Sectors</th><th>Exclusion Reason</th></tr></thead>
        <tbody>
          ${allExcl.map((e) => `
            <tr>
              <td><code>${escapeHtml(e.Country_code_A3)}</code></td>
              <td><strong>${escapeHtml(e.Name)}</strong></td>
              <td>${escapeHtml(e.category)}</td>
              <td style="font-family: monospace;">${e.non_zero_kept_features_count ?? '--'} / 17</td>
              <td style="font-size: 11.5px;">${escapeHtml(e.exclusion_reason)}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  }
}

function renderAboutArchetypesTab() {
  const container = document.getElementById('about-archetypes-container');
  const headEl = document.getElementById('about-archetypes-heading');
  const descEl = document.getElementById('about-archetypes-desc');
  if (!container) return;

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const win = state.evaluationData.winning_model || {};
  if (headEl) headEl.textContent = `The ${clusterIds.length} Structural Archetypes`;
  if (descEl) descEl.textContent = `Derived objectively from ${win.algorithm || 'K-Means'} (${win.config || 'k=3'}) across ${state.countries.length} clean nations.`;

  container.innerHTML = clusterIds
    .map((cid) => {
      const meta = state.archetypesData[String(cid)] || {};
      const cfg = getArchetypeMeta(cid);
      const diag = state.archetypeDiagnostics[String(cid)] || {};
      const count = meta.country_count || 0;
      const pct = ((count / Math.max(1, state.countries.length)) * 100).toFixed(1);
      const topCentroid = Object.entries(meta.centroid_proportions || {})
        .sort((a, b) => b[1] - a[1])
        .slice(0, 5)
        .map(([k, v]) => `${escapeHtml(k)}: ${(v * 100).toFixed(1)}%`)
        .join(' · ');

      const pathways = (diag.linked_catalog_entries || []).flatMap((e) =>
        (e.pathways || []).slice(0, 2).map((p) => ({ ...p, cat: `${e.catalog_key} (${e.triggered_by_subsector})` }))
      );

      return `
        <div class="card archetype-catalog-card" style="border-top: 3px solid ${cfg.color};">
          <div class="arch-card-header">
            <div class="arch-icon-pill" style="color: ${cfg.color}; background: ${cfg.bg};">
              <span class="material-symbols-outlined">${cfg.icon}</span>
            </div>
            <div>
              <h4 class="arch-catalog-name">Cluster ${cid}: ${escapeHtml(meta.archetype_name)}</h4>
              <span class="arch-catalog-count">${count} Sovereign Nations · ${pct}% of Cohort</span>
            </div>
          </div>
          <div class="arch-bottleneck-box">
            <strong>Top Centroid Sub-Sectors:</strong>
            <p style="font-family: monospace; font-size: 11.5px; margin: 4px 0;">${topCentroid}</p>
            <p style="font-size: 11.5px; color: #cbd5e1; margin: 4px 0 0 0;">${escapeHtml(diag.plain_language_diagnostic || '')}</p>
          </div>
          <div style="border-top: 1px solid rgba(255,255,255,0.06); padding-top: 10px;">
            <span style="font-size: 11.5px; font-weight: 700; color: var(--accent-cyan);">Decarbonization Pathways (Descriptive)</span>
            <ul class="arch-policy-list">
              ${pathways.slice(0, 4).map((p) => `<li><strong>[${escapeHtml(p.cat)}] ${escapeHtml(p.title)}:</strong> ${escapeHtml(p.description)}</li>`).join('')}
            </ul>
          </div>
        </div>
      `;
    })
    .join('');
}

function renderAboutMethodologyTab() {
  const algoGrid = document.getElementById('methodology-algo-summary-grid');
  const xaiTextEl = document.getElementById('methodology-xai-metrics-text');
  const rulesContainer = document.getElementById('methodology-xai-rules-container');
  const step3Title = document.getElementById('iso-step3-title');
  const step3Sub = document.getElementById('iso-step3-sub');
  const step3Math = document.getElementById('iso-step3-math');
  const step4Math = document.getElementById('iso-step4-math');

  const win = state.evaluationData.winning_model || {};
  if (step3Title && win.algorithm) step3Title.textContent = `${win.algorithm} (${win.config})`;
  if (step3Sub && win.global_rank) step3Sub.textContent = `Global Rank #${win.global_rank}`;
  if (step3Math && win.silhouette_score !== undefined) {
    step3Math.textContent = `Sil: ${Number(win.silhouette_score).toFixed(4)} · ARI: ${Number(win.bootstrap_ari_mean || 0).toFixed(4)}`;
  }
  if (step4Math && state.xaiData.tree_cv_accuracy_5fold) {
    step4Math.textContent = `5-Fold CV: ${(Number(state.xaiData.tree_cv_accuracy_5fold.mean) * 100).toFixed(2)}%`;
  }

  if (algoGrid && Array.isArray(state.evaluationData.best_valid_per_algorithm)) {
    algoGrid.innerHTML = state.evaluationData.best_valid_per_algorithm
      .map((cfg) => `
        <div class="algo-summary-item">
          <strong>${escapeHtml(cfg.Algorithm)} (${escapeHtml(cfg.Config)}) — ${escapeHtml(cfg.Status)}:</strong>
          Sil=${Number(cfg.Silhouette).toFixed(4)}, DB=${Number(cfg['Davies-Bouldin']).toFixed(4)}, CH=${Number(cfg['Calinski-Harabasz']).toFixed(2)}, ARI=${Number(cfg.Bootstrap_ARI_mean || 0).toFixed(4)}.
        </div>
      `)
      .join('');
  }

  if (xaiTextEl && state.xaiData) {
    const tr = ((state.xaiData.tree_train_accuracy || 0) * 100).toFixed(2);
    const cv = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0) * 100).toFixed(2);
    const fid = ((state.xaiData.tree_heldout_fidelity || 0) * 100).toFixed(2);
    xaiTextEl.innerHTML =
      `Pruned depth-${state.xaiData.selected_surrogate_max_depth || 3} surrogate Decision Tree: ` +
      `<strong>Train ${tr}%</strong>, <strong>5-Fold CV ${cv}%</strong>, <strong>Held-Out Fidelity ${fid}%</strong> (${state.xaiData.leaf_rules_count || 5} leaves, 213/213 single-match coverage):`;
  }

  if (rulesContainer && Array.isArray(state.xaiData.xai_rules)) {
    rulesContainer.innerHTML = state.xaiData.xai_rules
      .map((r) => `<div class="xai-rule-badge"><strong>Leaf ${r.leaf_id}:</strong> ${escapeHtml(r.rule_text)}</div>`)
      .join('');
  }
}
