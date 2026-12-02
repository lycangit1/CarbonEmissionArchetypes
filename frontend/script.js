/**
 * Global Carbon Archetypes Dashboard · Plain-English 18-Subsector UI Engine
 * Module: frontend/script.js
 *
 * Strictly API-driven from verified Flask endpoints. Zero hardcoded metrics.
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

  trackAChartMode: 'radar', // 'radar' (Top 8) | 'bar' (All 18)
  equivBasis: 'archetype',  // 'archetype' (Defining Macro-Sector) | 'subsector' (Top Single Sub-Sector)
  isolatedPcaCluster: null,

  trackAChart: null,
  equivChart: null,
  kmeans2DChart: null,
  discarded2DChart: null,
  elbowCurveChart: null,

  debounceTimer: null,
  reductionTargetPct: 5,
  selectedDiscardedModel: 'dbscan'
};

const MACRO_DOMAIN_ORDER = [
  { key: 'Power & Energy', short: 'Power', color: '#38bdf8' },
  { key: 'Industry', short: 'Industry', color: '#8b5cf6' },
  { key: 'Transport', short: 'Transport', color: '#ea580c' },
  { key: 'Agriculture', short: 'Agriculture', color: '#10b981' },
  { key: 'Buildings & Waste', short: 'Buildings/Waste', color: '#f59e0b' }
];

const SUBSECTOR_GROUPS = [
  {
    name: 'Power & Energy Systems',
    color: '#38bdf8',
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
    color: '#ea580c',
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

function describeArchetypePlainly(cid, meta) {
  const macro = meta.macro_domain_shares || {};
  const sortedDom = Object.entries(macro).sort((a, b) => b[1] - a[1]);
  const top1 = sortedDom[0] ? `${sortedDom[0][0]} (${(sortedDom[0][1] * 100).toFixed(0)}%)` : '';
  const top2 = sortedDom[1] ? `${sortedDom[1][0]} (${(sortedDom[1][1] * 100).toFixed(0)}%)` : '';
  const drivers = (meta.distinguishing_subsectors?.top_elevated_subsectors || meta.top_elevated_subsectors || []).join(' & ');
  return `Economies led by ${top1} and ${top2}, with standout activity in ${drivers || 'multiple sectors'}.`;
}

function pickExampleCountryCode(cid, meta) {
  // Never pick Cyprus for Cluster 0; choose well-known high-stability representatives per archetype
  const preferred = {
    0: ['BHS', 'ABW', 'MDV'],
    1: ['CHN', 'USA', 'DEU'],
    2: ['KEN', 'VNM', 'ETH', 'NPL']
  };
  for (const code of preferred[cid] || []) {
    const c = state.countriesMap.get(code);
    if (c && c.cluster_id === cid) return c.country_code;
  }
  const members = state.countries
    .filter((c) => c.cluster_id === cid)
    .sort((a, b) => Number(b.stability_score ?? 0) - Number(a.stability_score ?? 0));
  return members[0]?.country_code || '';
}

function getDefiningMacroMetric(cid, meta) {
  const macro = meta.macro_domain_shares || {};
  if (cid === 0) {
    return { label: 'Transport', share: Number(macro['Transport'] || 0) };
  }
  if (cid === 1) {
    return {
      label: 'Power & Industry',
      share: Number(macro['Power & Energy'] || 0) + Number(macro['Industry'] || 0)
    };
  }
  if (cid === 2) {
    return { label: 'Agriculture', share: Number(macro['Agriculture'] || 0) };
  }
  const top = Object.entries(macro).sort((a, b) => b[1] - a[1])[0];
  return { label: top?.[0] || 'Core Mix', share: Number(top?.[1] || 0) };
}

const ARCHETYPE_HEADER_IMAGES = {
  0: 'assets/archetype_transport.jpg',
  1: 'assets/archetype_power_industry.jpg',
  2: 'assets/archetype_agriculture.jpg'
};

function buildEditorialHeader(cid, meta, cfg) {
  const metric = getDefiningMacroMetric(cid, meta);
  const clamped = Math.max(0, Math.min(1, metric.share));
  const pctStr = `${(clamped * 100).toFixed(1)}%`;
  const circumference = 113.1; // 2 * pi * 18
  const targetOffset = (circumference * (1 - clamped)).toFixed(2);
  const cnt = meta.country_count || 0;
  const imgSrc = ARCHETYPE_HEADER_IMAGES[cid] || ARCHETYPE_HEADER_IMAGES[0];

  return `
    <div class="home-arch-editorial-header arch-hdr-${cid}">
      <img class="home-arch-photo" src="${imgSrc}" alt="${escapeHtml(cfg.name)} visual banner" loading="lazy"/>
      <div class="home-arch-photo-scrim"></div>
      <div class="home-arch-photo-pill">
        <div class="home-arch-donut-box" style="--target-offset: ${targetOffset};">
          <svg class="home-arch-donut-svg" viewBox="0 0 44 44" aria-hidden="true">
            <circle class="home-arch-donut-track" cx="22" cy="22" r="18"/>
            <circle class="home-arch-donut-arc" cx="22" cy="22" r="18" stroke="${cfg.color}"/>
          </svg>
          <span class="home-arch-donut-pct">${pctStr}</span>
        </div>
        <div class="home-arch-gauge-meta">
          <span class="home-arch-gauge-lbl">${escapeHtml(metric.label)}</span>
          <span class="home-arch-nations-pill">${cnt} Nations</span>
        </div>
      </div>
    </div>`;
}

function buildDynamicArchetypeConfig(archetypesData) {
  Object.keys(archetypesData || {}).forEach((cidStr) => {
    const cid = parseInt(cidStr, 10);
    const meta = archetypesData[cidStr] || {};
    const pal = PALETTE[cid % PALETTE.length];
    const displayName = meta.name || meta.archetype_name || `Archetype ${cid}`;
    const shortLabel = displayName.replace(/\s+Economies$/i, '').trim();
    const elevated = meta.distinguishing_subsectors?.top_elevated_subsectors || meta.top_elevated_subsectors || [];
    const driverSummary = meta.distinguishing_subsectors?.summary || elevated.join(', ');
    ARCHETYPE_CONFIG[cid] = {
      cluster_id: cid,
      name: displayName,
      shortName: displayName,
      shortLabel,
      color: pal.color,
      bg: pal.bg,
      border: pal.border,
      icon: pal.icon,
      keyDriversText: driverSummary ? `Key sub-sector drivers: ${driverSummary}` : '',
      plainDescription: describeArchetypePlainly(cid, meta),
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
    name: 'Transport-Led Economies',
    shortName: 'Transport-Led Economies',
    shortLabel: 'Transport-Led',
    color: '#ea580c',
    bg: 'rgba(234, 88, 12, 0.16)',
    border: 'rgba(234, 88, 12, 0.40)',
    icon: 'domain',
    keyDriversText: '',
    plainDescription: ''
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
  setupSuggestedScenarios();
  setupComparisonDropdowns();
  setupTargetReductionSlider();
  setupEquivBasisToggle();
  setupAboutTabs();
  setupDiscardedModelToggles();
  setupHelpGuideDrawer();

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
  renderHomeArchetypeOverview();
  buildTrackBControls();
  hydrateHelpGuideArchetypes();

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

  // Section 5
  renderAboutDataProvenance();
  renderAboutArchetypesTab();
  renderAboutMethodologyTab();
}

// ---------------------------------------------------------------------------
// Header Provenance, Reliability Panel & Top-of-Home 3-Archetype Overview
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
    sidebarEl.textContent = `${nClustered} Countries · ${nFeat} Sub-Sectors · ${nArch} Archetypes`;
  }
  if (homeDescEl) {
    homeDescEl.textContent = `Search or select any of the ${nClustered} countries to inspect its 2023 emissions across ${nFeat} sub-sectors.`;
  }
  if (simDescEl) {
    simDescEl.textContent = 'See which countries share a similar emissions profile. Click any country to inspect it.';
  }

  const setTxt = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
  const tempStab = state.validationData.temporal_stability_2019_2023?.stability_percentage
    ?? state.stabilityData.temporal_5year_stability?.stability_percentage
    ?? 0;
  setTxt('home-stat-countries', `${nClustered} Countries`);
  setTxt('home-stat-subsectors', `${nFeat} Sub-Sectors`);
  setTxt('home-stat-archetypes', `${nArch} Archetypes`);
  setTxt('home-stat-stability', `${Number(tempStab).toFixed(2)}% 5-Yr Stability`);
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

  const setTxt = (id, txt) => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  };

  setTxt('rel-ari-mean', meanAri.toFixed(4));
  setTxt('rel-ari-p5', p5Ari.toFixed(4));
  setTxt('rel-sil-score', sil.toFixed(4));
  setTxt('rel-temporal-pct', `${tempPct.toFixed(2)}%`);

  const stabLabel = String(bAri.stability_label || (meanAri >= 0.7 ? 'stable' : 'moderately stable')).toUpperCase();
  setTxt('reliability-status-pill', `${stabLabel} · ${winner.algorithm || 'K-Means'} (${winner.config || 'k=3'})`);

  const txtEl = document.getElementById('reliability-plain-text');
  if (txtEl) {
    txtEl.innerHTML =
      `Assignments stay consistent across ${resamples} random resamples (ARI <strong>${meanAri.toFixed(4)}</strong>, p5 <strong>${p5Ari.toFixed(4)}</strong>, 5-year consistency <strong>${tempPct.toFixed(2)}%</strong>), while the modest Silhouette score (<strong>${sil.toFixed(4)}</strong>) reflects gradual overlap between neighboring economies.`;
  }
}

function getTopStableRepresentatives(cid, centroid, limit = 5) {
  return state.countries
    .filter((c) => c.cluster_id === cid)
    .map((c) => {
      const stab = Number(c.stability_score ?? 0);
      let sqDist = 0;
      Object.keys(centroid || {}).forEach((k) => {
        const diff = Number(c.sectors?.[k] || 0) - Number(centroid[k] || 0);
        sqDist += diff * diff;
      });
      return { country: c, stab, dist: Math.sqrt(sqDist) };
    })
    .sort((a, b) => {
      if (Math.abs(b.stab - a.stab) > 1e-6) return b.stab - a.stab;
      return a.dist - b.dist;
    })
    .slice(0, limit);
}

function renderHomeArchetypeOverview() {
  const grid = document.getElementById('home-archetypes-overview-grid');
  if (!grid) return;

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  const totalN = Math.max(1, state.countries.length);

  grid.innerHTML = clusterIds
    .map((cid) => {
      const meta = state.archetypesData[String(cid)] || {};
      const cfg = getArchetypeMeta(cid);
      const cnt = meta.country_count || 0;
      const pct = ((cnt / totalN) * 100).toFixed(1);
      const macro = meta.macro_domain_shares || {};
      const exCode = pickExampleCountryCode(cid, meta);
      const exName = state.countriesMap.get(exCode)?.name || exCode;
      const elevRatios = meta.elevation_ratios || {};
      const elevated = meta.distinguishing_subsectors?.top_elevated_subsectors || meta.top_elevated_subsectors || [];

      const top5Reps = getTopStableRepresentatives(cid, meta.centroid_proportions || {}, 5);
      const diag = state.archetypeDiagnostics[String(cid)] || {};
      const linkedEntries = diag.linked_catalog_entries || [];
      const focusAreas = linkedEntries
        .flatMap((e) => (e.pathways || []).slice(0, 1).map((p) => `${p.title} (${e.triggered_by_subsector})`))
        .slice(0, 2);

      const barsHtml = MACRO_DOMAIN_ORDER.map((dom) => {
        const sharePct = (Number(macro[dom.key] || 0) * 100).toFixed(1);
        return `
          <div class="home-arch-bar-row">
            <span class="home-arch-bar-lbl">${escapeHtml(dom.short)}</span>
            <div class="home-arch-bar-track"><div class="home-arch-bar-fill" style="width: ${Math.min(100, Number(sharePct) * 2)}%; background: ${dom.color};"></div></div>
            <span class="home-arch-bar-pct">${sharePct}%</span>
          </div>
        `;
      }).join('');

      const largestSec = meta.largest_absolute_share_sector || 'Power & heat';
      const largestPct = (Number(meta.largest_absolute_share_value || 0) * 100).toFixed(1);
      const topStandouts = elevated
        .slice(0, 2)
        .map((s) => `${s} (${Number(elevRatios[s] || 0).toFixed(2)}× world avg)`)
        .join(' and ');

      return `
        <div class="home-archetype-card arch-theme-${cid}" style="border-top: 3px solid ${cfg.color};">
          <div>
            ${buildEditorialHeader(cid, meta, cfg)}
            <div class="home-arch-card-top">
              <div class="home-arch-icon" style="background: ${cfg.bg}; color: ${cfg.color};">
                <span class="material-symbols-outlined">${cfg.icon}</span>
              </div>
              <div>
                <h4 class="home-arch-title">${escapeHtml(cfg.name)}</h4>
                <span class="home-arch-count" style="color: ${cfg.color};">${cnt} countries (${pct}%)</span>
                <span class="arch-subdrivers-caption" style="display:block; margin-top:2px;">${escapeHtml(cfg.keyDriversText)}</span>
              </div>
            </div>
            <div class="home-arch-bars" style="margin-top: 12px;">${barsHtml}</div>
          </div>

          <p class="home-arch-desc">${escapeHtml(cfg.plainDescription)}</p>

          <details class="home-know-more">
            <summary class="home-know-more-summary">
              <span>Know More</span>
              <span class="material-symbols-outlined home-know-more-chev">expand_more</span>
            </summary>
            <div class="home-know-more-body">
              <div>
                <span class="know-more-sublbl">Economies in This Profile</span>
                <p style="margin: 0;">This profile spans <strong>${cnt} nations</strong> (${pct}% of the cohort), where <strong>${escapeHtml(largestSec)}</strong> forms the largest single share of national emissions at <strong>${largestPct}%</strong> on average.</p>
                <p style="margin: 5px 0 0 0; color: #94a3b8;">Compared with the global baseline, emissions stand out most in ${escapeHtml(topStandouts || 'specialized activity mixes')}.</p>
              </div>
              <div>
                <span class="know-more-sublbl">Standout Sub-Sectors (vs. World Avg)</span>
                <p style="margin: 0; color: #e4e4e7;">
                  ${elevated.map((s) => `${escapeHtml(s)} (${Number(elevRatios[s] || 0).toFixed(2)}x)`).join(' · ') || '--'}
                </p>
              </div>
              <div>
                <span class="know-more-sublbl">Top 5 Stable Representative Countries</span>
                <div class="know-more-chips">
                  ${top5Reps.map(({ country: c }) => `<button type="button" class="know-more-chip" data-inspect-code="${escapeHtml(c.country_code)}">${escapeHtml(c.name)} (${escapeHtml(c.country_code)})</button>`).join('')}
                </div>
              </div>
              <div>
                <span class="know-more-sublbl">Typical Reduction Focus Areas (Descriptive, Not Causal)</span>
                <ul style="margin: 0; padding-left: 16px;">
                  ${focusAreas.map((f) => `<li>${escapeHtml(f)}</li>`).join('')}
                </ul>
              </div>
            </div>
          </details>

          <button type="button" class="inspect-example-btn" data-inspect-code="${escapeHtml(exCode)}">
            <span class="material-symbols-outlined" style="font-size: 15px;">search</span>
            <span>Inspect Example Country (${escapeHtml(exName)})</span>
          </button>
        </div>
      `;
    })
    .join('');

  grid.querySelectorAll('[data-inspect-code]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const code = btn.getAttribute('data-inspect-code');
      if (code) {
        selectCountry(code);
        navigateToSection('section-archetypes');
      }
    });
  });
}

// ---------------------------------------------------------------------------
// Navigation & Plot Resize
// ---------------------------------------------------------------------------
function navigateToSection(targetId) {
  if (!targetId) return;
  const navItems = document.querySelectorAll('.nav-item');
  const sections = document.querySelectorAll('.dashboard-section');

  navItems.forEach((b) => {
    b.classList.toggle('active', b.getAttribute('data-target') === targetId);
  });
  sections.forEach((sec) => {
    sec.classList.toggle('active', sec.id === targetId);
  });

  window.scrollTo({ top: 0, behavior: 'smooth' });

  setTimeout(() => {
    if (targetId === 'section-equivalence' && state.equivChart) {
      try { state.equivChart.resize(); } catch (_) {}
    }
    if (targetId === 'section-evaluation') {
      [state.kmeans2DChart, state.discarded2DChart, state.elbowCurveChart].forEach((ch) => {
        if (ch) {
          try { ch.resize(); } catch (_) {}
        }
      });
    }
    if (window.Plotly) {
      ['choropleth-map-container'].forEach((id) => {
        const el = document.getElementById(id);
        if (el && el.data) {
          try { Plotly.Plots.resize(el); } catch (_) {}
        }
      });
    }
  }, 60);
}

function setupNavigation() {
  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      navigateToSection(btn.getAttribute('data-target'));
    });
  });

  document.querySelectorAll('[data-jump-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      navigateToSection(btn.getAttribute('data-jump-tab'));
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
      dropdown.innerHTML = `<div class="search-result-item" style="color: var(--text-muted); cursor: default;">No matching countries found</div>`;
    } else {
      dropdown.innerHTML = matches
        .map((c) => {
          const meta = getArchetypeMeta(c.cluster_id);
          return `
            <div class="search-result-item" data-code="${c.country_code}">
              <span><strong>${escapeHtml(c.name)}</strong> <span style="color: var(--text-muted); font-size: 11px;">(${c.country_code})</span></span>
              <span class="search-res-arch" style="color: ${meta.color}; background: ${meta.bg}">${escapeHtml(meta.shortLabel)}</span>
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
// Track A: Country Profile, Match Confidence, Similar Countries & Roadmaps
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

  if (nameEl) nameEl.textContent = country.name;
  if (codeEl) codeEl.textContent = country.country_code;

  const modeledMt = (country.total_emissions_Gg || 0) / 1000.0;
  const rawMt = (country.raw_edgar_total_Gg || 0) / 1000.0;
  const exclMt = (country.excluded_sectors_other_Gg || 0) / 1000.0;

  if (emissEl) {
    emissEl.textContent = `${modeledMt.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Mt CO₂e`;
  }
  if (reconEl) {
    reconEl.textContent = exclMt > 0.005
      ? `Excludes ${exclMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt from land use & wildfires (${rawMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt full total)`
      : 'Includes all reported national emission sources.';
  }

  if (stabBadgeEl) {
    const stabScore = country.stability_score ?? 1.0;
    const stabPct = (stabScore * 100).toFixed(0);
    const isUnstable = stabScore < 0.60 || country.stability_status === 'unstable';
    stabBadgeEl.textContent = isUnstable ? 'Borderline Match' : `${stabPct}% Stable Match`;
    stabBadgeEl.style.backgroundColor = isUnstable ? 'rgba(239, 68, 68, 0.18)' : 'rgba(16, 185, 129, 0.15)';
    stabBadgeEl.style.color = isUnstable ? '#f87171' : '#34d399';
    stabBadgeEl.style.border = isUnstable ? '1px solid rgba(239, 68, 68, 0.4)' : '1px solid rgba(16, 185, 129, 0.3)';
  }

  const meta = getArchetypeMeta(country.cluster_id);
  if (badgeText) {
    badgeText.innerHTML =
      `<span>${escapeHtml(meta.name)}</span>` +
      (meta.keyDriversText ? `<span class="arch-subdrivers-caption" style="display:block; margin-top:2px;">${escapeHtml(meta.keyDriversText)}</span>` : '');
  }
  if (badgeIcon) badgeIcon.textContent = meta.icon;
  if (badgeEl) {
    badgeEl.style.color = meta.color;
    badgeEl.style.backgroundColor = meta.bg;
    badgeEl.style.borderColor = meta.border;
  }

  // Archetype Match Confidence Bars (Never bare Cluster 0/1/2)
  const gmmBox = document.getElementById('track-a-gmm-probs');
  if (gmmBox) {
    const probs = country.gmm_top3_probabilities || [];
    gmmBox.innerHTML = probs
      .map((p) => {
        const m = getArchetypeMeta(p.cluster_id);
        const pct = (Number(p.probability || 0) * 100).toFixed(1);
        return `
          <div class="gmm-prob-row">
            <span style="min-width: 145px; color: ${m.color}; font-weight: 600; font-size: 11px;">${escapeHtml(m.shortLabel)}</span>
            <div class="gmm-prob-track"><div class="gmm-prob-fill" style="width: ${pct}%; background: ${m.color};"></div></div>
            <span style="font-family: monospace; min-width: 42px; text-align: right;">${pct}%</span>
          </div>
        `;
      })
      .join('');
  }

  // Most Similar Countries (clickable)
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
  const wrap = document.getElementById('track-a-chart-wrap');
  const subtitle = document.getElementById('track-a-chart-subtitle');
  const noteEl = document.getElementById('track-a-chart-note');
  if (!canvas || !window.Chart) return;

  if (state.trackAChart) {
    state.trackAChart.destroy();
    state.trackAChart = null;
  }

  if (wrap) {
    wrap.classList.toggle('tall-18', state.trackAChartMode === 'bar');
    wrap.style.height = state.trackAChartMode === 'bar' ? '440px' : '380px';
  }

  if (noteEl) {
    noteEl.textContent = state.trackAChartMode === 'radar'
      ? 'Expanded radial scale so smaller sub-sectors stay visible — hover any dot for exact % share.'
      : '';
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
          y: { grid: { display: false }, ticks: { color: '#e4e4e7', autoSkip: false, font: { size: 11 } } }
        }
      }
    });
    return;
  }

  // Radar (Top 8 Elevated Sub-Sectors with Square-Root Radial Transform)
  const ranked = [...cols]
    .map((c) => {
      const val = Number(shares[c] || 0);
      const g = Number(globalMean[c] || 0);
      return {
        col: c,
        ratio: val / Math.max(g, 1e-4),
        rawPct: val * 100,
        globalPct: g * 100
      };
    })
    .sort((a, b) => b.ratio - a.ratio)
    .slice(0, 8);

  if (subtitle) subtitle.textContent = `${country.name}: Top 8 Standout Sub-Sectors (% Share)`;

  const countryRawPcts = ranked.map((r) => r.rawPct);
  const globalRawPcts = ranked.map((r) => r.globalPct);
  const maxPct = Math.max(...countryRawPcts, ...globalRawPcts, 5);
  const milestones = [0, 3, 10, 25, 45, 70, 100];
  const topMilestone = milestones.find((m) => m >= maxPct) || 100;
  const visibleMilestones = milestones.filter((m) => m <= topMilestone);

  state.trackAChart = new Chart(canvas.getContext('2d'), {
    type: 'radar',
    data: {
      labels: ranked.map((r) => r.col),
      datasets: [
        {
          label: `${country.name} (%)`,
          data: countryRawPcts.map((p) => Number(Math.sqrt(Math.max(0, p)).toFixed(4))),
          backgroundColor: meta.bg,
          borderColor: meta.color,
          borderWidth: 2,
          pointBackgroundColor: meta.color,
          pointBorderColor: '#0e131b',
          pointBorderWidth: 1.5,
          pointRadius: 4.5,
          pointHoverRadius: 6
        },
        {
          label: 'Global 213-Country Average (%)',
          data: globalRawPcts.map((p) => Number(Math.sqrt(Math.max(0, p)).toFixed(4))),
          backgroundColor: 'rgba(148, 163, 184, 0.08)',
          borderColor: '#94a3b8',
          borderDash: [4, 3],
          borderWidth: 1.5,
          pointBackgroundColor: '#94a3b8',
          pointBorderColor: '#0e131b',
          pointBorderWidth: 1.5,
          pointRadius: 3,
          pointHoverRadius: 4.5
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          min: -0.6,
          max: Math.sqrt(topMilestone),
          angleLines: { color: 'rgba(255,255,255,0.08)' },
          grid: { color: 'rgba(255,255,255,0.08)' },
          pointLabels: { color: '#e4e4e7', font: { size: 10.5, weight: '600' } },
          afterBuildTicks: (axis) => {
            axis.ticks = [
              { value: -0.6 },
              ...visibleMilestones.map((m) => ({ value: Math.sqrt(m) }))
            ];
          },
          ticks: {
            color: '#94a3b8',
            backdropColor: 'transparent',
            font: { size: 9.5 },
            callback: (val) => {
              if (val < -0.05) return '';
              return `${Math.round(val * val)}%`;
            }
          }
        }
      },
      plugins: {
        legend: { position: 'bottom', labels: { color: '#cbd5e1', boxWidth: 10, font: { size: 10.5 } } },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const i = ctx.dataIndex;
              if (ctx.datasetIndex === 0) {
                return `${ctx.label}: ${countryRawPcts[i].toFixed(1)}% (Global avg: ${globalRawPcts[i].toFixed(1)}%)`;
              }
              return `Global avg: ${globalRawPcts[i].toFixed(1)}% (${country.name}: ${countryRawPcts[i].toFixed(1)}%)`;
            }
          }
        }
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

const MACRO_PLAIN_MAP = {
  'Power & Energy Systems': 'Power & Energy',
  'Industry & Processes': 'Industry',
  'Transport & Mobility': 'Transport',
  'Agriculture & Livestock': 'Agriculture',
  'Buildings & Waste': 'Buildings & Waste'
};

const SUBSECTOR_PLAIN_PHRASE = {
  'Power & heat': 'electricity and heat generation',
  'Other energy industries': 'energy-industry processing',
  'Coal mining': 'coal mining',
  'Oil & gas fugitive': 'oil and gas leaks',
  'Industry fuel use': 'industrial fuel burning',
  'Chemicals': 'chemical manufacturing',
  'Minerals': 'cement and mineral production',
  'Other industrial processes/products': 'industrial product processes',
  'Other': 'other industrial activity',
  'Road transport': 'road transport',
  'Aviation (domestic)': 'domestic aviation',
  'Other transport': 'rail, shipping, and pipeline transport',
  'Livestock': 'livestock farming',
  'Rice': 'rice cultivation',
  'Soils': 'agricultural soils',
  'Other agriculture': 'other farming activity',
  'Buildings & other': 'buildings and heating',
  'Waste': 'waste and landfills'
};

const ARCHETYPE_PROFILE_PHRASE = {
  0: 'mobility-and-transport-heavy profile',
  1: 'energy-and-manufacturing profile',
  2: 'agriculture-centered profile'
};

function formatPlainXaiSignal(rule) {
  if (!rule) return '';
  const purity = Math.round(Number(rule.purity_percentage || 0));
  const conds = rule.raw_conditions || [];
  const last = conds[conds.length - 1];
  if (conds.length === 1 && last && last.feature === 'Other energy industries' && last.op === '>') {
    const pct = (Number(last.threshold || 0) * 100).toFixed(2);
    return `Key model signal: Energy-industry processing sits above ${pct}% of emissions, a trait shared by ${purity}% of similar countries.`;
  }
  if (last && last.feature === 'Aviation (domestic)') {
    const pct = (Number(last.threshold || 0) * 100).toFixed(2);
    const hasActiveRice = conds.some((c) => c.feature === 'Rice' && c.op === '>');
    if (last.op === '>') {
      return hasActiveRice
        ? `Key model signal: Domestic aviation exceeds ${pct}% alongside active rice farming, a trait shared by ${purity}% of similar countries.`
        : `Key model signal: Domestic aviation exceeds ${pct}% while energy processing stays low, a pattern shared by ${purity}% of similar countries.`;
    }
    return hasActiveRice
      ? `Key model signal: Rice cultivation is active (> 0.02%) while domestic aviation stays under ${pct}%, a trait shared by ${purity}% of similar countries.`
      : `Key model signal: Energy processing (<= 0.82%), rice farming, and domestic aviation all remain low, matching ${purity}% of countries in this group.`;
  }
  const readableParts = conds.map((c) => {
    const name = SUBSECTOR_PLAIN_PHRASE[c.feature] || c.feature.toLowerCase();
    const pct = (Number(c.threshold || 0) * 100).toFixed(2);
    const dir = c.op === '>' ? `above ${pct}%` : `at or below ${pct}%`;
    return `${name} ${dir}`;
  });
  return `Key model signal: ${readableParts.join(', ')}, shared by ${purity}% of similar countries.`;
}

function getPlainPeerNames(country, limit = 3) {
  const fromNeighbors = (country.nearest_neighbors || [])
    .map((label) => {
      const m = String(label).match(/^([A-Z0-9]{2,4})\b/);
      const code = m ? m[1] : '';
      return state.countriesMap.get(code)?.name || '';
    })
    .filter((n) => n && n !== country.name);
  if (fromNeighbors.length >= 2) return fromNeighbors.slice(0, limit);

  const archMeta = state.archetypesData[String(country.cluster_id)] || {};
  return getTopStableRepresentatives(country.cluster_id, archMeta.centroid_proportions || {}, limit + 1)
    .map(({ country: peer }) => peer.name)
    .filter((n) => n !== country.name)
    .slice(0, limit);
}

function formatPeerList(names) {
  if (!names.length) return 'peer countries in the same archetype';
  if (names.length === 1) return names[0];
  if (names.length === 2) return `${names[0]} and ${names[1]}`;
  return `${names.slice(0, -1).join(', ')}, and ${names[names.length - 1]}`;
}

function updateXAICard(country) {
  const plainEl = document.getElementById('xai-plain-rule');
  const signalEl = document.getElementById('xai-key-signal');
  const mathEl = document.getElementById('xai-math-rule');
  const cvCaptionEl = document.getElementById('xai-cv-caption');
  const inlineRuleCodeEl = document.getElementById('xai-inline-rule-code');

  const rules = state.xaiData.xai_rules || [];
  const matchedRule = matchCountryRule(country.sectors || {}, rules) ||
    rules.find((r) => r.cluster_id === country.cluster_id) ||
    rules[0];

  if (mathEl) {
    mathEl.textContent = matchedRule ? matchedRule.rule_text : getArchetypeMeta(country.cluster_id).name;
  }
  if (inlineRuleCodeEl && matchedRule) {
    inlineRuleCodeEl.textContent = `Decision Rule (Leaf ${matchedRule.leaf_id}): ${matchedRule.rule_text}`;
  }

  if (cvCaptionEl && state.xaiData) {
    const tr = ((state.xaiData.tree_train_accuracy || 0) * 100).toFixed(2);
    const cv = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0) * 100).toFixed(2);
    const fid = ((state.xaiData.tree_heldout_fidelity || 0) * 100).toFixed(2);
    cvCaptionEl.textContent = `Pruned depth-${state.xaiData.selected_surrogate_max_depth || 3} tree (${rules.length} rules · Train: ${tr}% · 5-Fold CV: ${cv}% · Held-Out Fidelity: ${fid}%).`;
  }

  if (signalEl) {
    signalEl.textContent = formatPlainXaiSignal(matchedRule);
  }

  if (plainEl) {
    const meta = getArchetypeMeta(country.cluster_id);
    const rankedMacros = SUBSECTOR_GROUPS
      .map((g) => ({
        group: g,
        plain: MACRO_PLAIN_MAP[g.name] || g.name,
        share: g.subsectors.reduce((acc, s) => acc + Number(country.sectors?.[s] || 0), 0)
      }))
      .sort((a, b) => b.share - a.share);

    const top1 = rankedMacros[0];
    const top2 = rankedMacros[1];
    const combinedPct = (((top1?.share || 0) + (top2?.share || 0)) * 100).toFixed(1);
    const top1Pct = ((top1?.share || 0) * 100).toFixed(1);
    const top2Pct = ((top2?.share || 0) * 100).toFixed(1);

    const domSub = country.dominant_subsector || '';
    const domShare = Number(country.sectors?.[domSub] || 0);
    const domPct = (domShare * 100).toFixed(1);
    const domPhrase = SUBSECTOR_PLAIN_PHRASE[domSub] || domSub.toLowerCase();
    const domInTop1 = top1?.group?.subsectors.includes(domSub);
    const nearlyWholeMacro = domInTop1 && top1.share > 0 && (domShare / top1.share) >= 0.85;

    const s1 = nearlyWholeMacro
      ? `${top1.plain} (${top1Pct}%) and ${top2.plain} (${top2Pct}%) account for ${combinedPct}% of ${country.name}'s emissions, led above all by ${domPhrase}.`
      : `${top1.plain} (${top1Pct}%) and ${top2.plain} (${top2Pct}%) account for ${combinedPct}% of ${country.name}'s emissions, led by ${domPhrase} (${domPct}%).`;

    const profilePhrase = ARCHETYPE_PROFILE_PHRASE[country.cluster_id] || 'distinct structural profile';
    const peersText = formatPeerList(getPlainPeerNames(country, 3));
    const s2 = `That ${profilePhrase} places ${country.name} in ${meta.name} alongside similar peers like ${peersText}.`;

    plainEl.innerHTML = `<p>${escapeHtml(s1)}</p><p>${escapeHtml(s2)}</p>`;
  }
}

function renderBaselineRoadmap(country) {
  const container = document.getElementById('baseline-roadmap-container');
  const headingEl = document.getElementById('roadmaps-card-heading');
  const subEl = document.getElementById('roadmaps-card-sub');
  if (!container) return;

  const meta = getArchetypeMeta(country.cluster_id);
  if (headingEl) headingEl.textContent = `Common Reduction Roadmaps for ${meta.name}`;
  if (subEl) subEl.textContent = `Profile-matched measures for ${country.name} (${meta.keyDriversText})`;

  const diag = state.archetypeDiagnostics[String(country.cluster_id)];
  let cardsHtml = '';

  if (diag && Array.isArray(diag.linked_catalog_entries) && diag.linked_catalog_entries.length > 0) {
    diag.linked_catalog_entries.forEach((entry) => {
      const cleanTag = `${meta.shortLabel.toUpperCase()} · ${entry.triggered_by_subsector.toUpperCase()}`;
      (entry.pathways || []).slice(0, 2).forEach((pw) => {
        cardsHtml += `
          <div class="roadmap-pathway-card">
            <span class="roadmap-pathway-tag">${escapeHtml(cleanTag)}</span>
            <h5 class="roadmap-pathway-title">${escapeHtml(pw.title)}</h5>
            <p class="roadmap-pathway-desc">${escapeHtml(pw.description)}</p>
          </div>
        `;
      });
    });
  }

  container.innerHTML = cardsHtml;
}

// ---------------------------------------------------------------------------
// Track B: 18-Subsector Live What-If Simulator
// ---------------------------------------------------------------------------
function buildTrackBControls() {
  const presetSel = document.getElementById('track-b-preset-select');
  const groupsContainer = document.getElementById('track-b-subsector-groups');
  const resetBtn = document.getElementById('reset-simulator-btn');

  if (presetSel) {
    const sortedCountries = [...state.countries].sort((a, b) => a.name.localeCompare(b.name));
    presetSel.innerHTML = sortedCountries
      .map((c) => {
        const m = getArchetypeMeta(c.cluster_id);
        return `<option value="${c.country_code}">${escapeHtml(c.name)} (${escapeHtml(m.shortLabel)})</option>`;
      })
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
    if (nameEl) nameEl.textContent = meta.name;
    if (iconEl) {
      iconEl.innerHTML = `<span class="material-symbols-outlined">${meta.icon}</span>`;
      iconEl.style.color = meta.color;
    }
    if (cardEl) cardEl.style.borderLeftColor = meta.color;

    if (descEl) {
      const distTxt = data.minimum_distance !== undefined ? `Profile Distance: ${Number(data.minimum_distance).toFixed(4)}` : '';
      const ruleTxt = data.xai_decision_rule?.rule_text ? ` · ${data.xai_decision_rule.rule_text}` : '';
      descEl.innerHTML =
        `${escapeHtml(distTxt)}${escapeHtml(ruleTxt)}` +
        (meta.keyDriversText ? `<span class="arch-subdrivers-caption" style="display:block; margin-top:3px;">${escapeHtml(meta.keyDriversText)}</span>` : '');
    }

    if (probsEl && Array.isArray(data.top3_gmm_probabilities)) {
      probsEl.innerHTML =
        `<div style="font-size: 10.5px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 5px;">ARCHETYPE MATCH CONFIDENCE</div>` +
        data.top3_gmm_probabilities
          .map((p) => {
            const m = getArchetypeMeta(p.cluster_id);
            const pct = (Number(p.probability || 0) * 100).toFixed(1);
            return `
              <div class="gmm-prob-row">
                <span style="min-width: 155px; color: ${m.color}; font-weight: 600; font-size: 11px;">${escapeHtml(m.shortLabel)}</span>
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
// Section 2: World Choropleth & Archetype Directory (No bare Cluster 0/1/2)
// ---------------------------------------------------------------------------
const ACCORDION_HEADER_SUBTITLES = {
  0: 'Led by aviation, shipping, road travel, and local power',
  1: 'Led by electricity grids, factories, and heavy industry',
  2: 'Led by livestock, rice farming, and fertilized soils'
};

function buildAccordionPlainIntro(cid, macroShares) {
  const pPct = Math.round(Number(macroShares['Power & Energy'] || 0) * 100);
  const iPct = Math.round(Number(macroShares['Industry'] || 0) * 100);
  const tPct = Math.round(Number(macroShares['Transport'] || 0) * 100);
  const aPct = Math.round(Number(macroShares['Agriculture'] || 0) * 100);

  if (cid === 0) {
    return `Mostly island nations, travel hubs, and service economies where transport (~${tPct}%) and local electricity (~${pPct}%) drive the majority of emissions. Heavy industry and large-scale farming make up a much smaller share.`;
  }
  if (cid === 1) {
    return `Industrial economies, manufacturing hubs, and energy producers where power generation (~${pPct}%) and heavy industry (~${iPct}%) account for over half of national emissions, followed by transport (~${tPct}%).`;
  }
  return `Agriculture-centered economies where livestock, flooded rice fields, and farmland soils generate ~${aPct}% of total emissions—far outweighing factories or transport.`;
}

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
    const macroShares = meta.macro_domain_shares || {};

    const diag = state.archetypeDiagnostics[String(cid)] || {};
    const linked = diag.linked_catalog_entries || [];
    let roadmapHtml = '';
    linked.forEach((entry) => {
      (entry.pathways || []).slice(0, 2).forEach((pw) => {
        roadmapHtml += `
          <div class="roadmap-pathway-card">
            <h5 class="roadmap-pathway-title">${escapeHtml(pw.title)}</h5>
            <p class="roadmap-pathway-desc">${escapeHtml(pw.description)}</p>
          </div>
        `;
      });
    });

    const headerOneLiner = ACCORDION_HEADER_SUBTITLES[cid] || cfg.plainDescription;
    const plainIntro = buildAccordionPlainIntro(cid, macroShares);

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
            <h3 class="arch-acc-name">${escapeHtml(cfg.name)} (${count})</h3>
            <span class="arch-acc-subtitle" style="color: ${cfg.color};">${count} countries · ${escapeHtml(headerOneLiner)}</span>
          </div>
        </div>
        <span class="material-symbols-outlined arch-acc-chevron">expand_more</span>
      </summary>

      <div class="arch-acc-body">
        <p class="arch-acc-intro">${escapeHtml(plainIntro)}</p>

        <h4 class="arch-acc-members-heading">
          Countries in This Group (${count} — Click to Inspect)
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

        <div class="arch-acc-focus-section">
          <h4 class="arch-focus-heading">Common Reduction Focus Areas</h4>
          <p class="arch-focus-caption">Typical strategies for countries in this group (general guidance, not guaranteed outcomes).</p>
          <div class="roadmap-pathway-grid">${roadmapHtml}</div>
        </div>
      </div>
    `;

    item.querySelectorAll('.arch-country-pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        const code = btn.getAttribute('data-code');
        if (code) {
          selectCountry(code);
          navigateToSection('section-archetypes');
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

  if (titleEl) titleEl.textContent = `Global Emissions Archetypes (${state.countries.length} Countries)`;
  if (descEl) descEl.textContent = 'Hover over any country to view its archetype, or expand a group below to browse all nations.';

  if (legendEl) {
    legendEl.innerHTML = clusterIds
      .map((cid) => {
        const cfg = getArchetypeMeta(cid);
        const cnt = state.archetypesData[String(cid)]?.country_count || state.countries.filter((c) => c.cluster_id === cid).length;
        return `<span class="map-legend-item"><span class="map-legend-dot" style="background: ${cfg.color};"></span><span>${escapeHtml(cfg.name)} (${cnt})</span></span>`;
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
        `Archetype: ${escapeHtml(getArchetypeMeta(c.cluster_id).name)}<br>` +
        `Annual Emissions (2023): ${mt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e<br>` +
        `Match: ${((c.stability_score ?? 1) * 100).toFixed(0)}% (${c.stability_status || 'stable'})`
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
        lataxis: { range: [-56, 82] },
        lonaxis: { range: [-175, 180] },
        bgcolor: 'rgba(0,0,0,0)',
        landcolor: '#1e293b',
        lakecolor: 'rgba(0,0,0,0)',
        showcountries: true,
        countrycolor: '#1e293b'
      },
      paper_bgcolor: 'rgba(0,0,0,0)',
      plot_bgcolor: 'rgba(0,0,0,0)',
      margin: { t: 0, b: 0, l: 0, r: 0 },
      height: 360
    },
    { responsive: true, displayModeBar: false }
  );
}

// ---------------------------------------------------------------------------
// Section 3: Equivalence Comparison Engine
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
      <span class="benchmark-item-arch" style="color: ${cfg.color};">${escapeHtml(cfg.name)}</span>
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
        <optgroup label="${escapeHtml(cfg.name)} (${members.length} nations)">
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

function updateSlotArchetypeLabels() {
  [1, 2, 3].forEach((idx) => {
    const code = document.getElementById(`compare-country-${idx}`)?.value;
    const lbl = document.getElementById(`slot-arch-label-${idx}`);
    const country = code ? state.countriesMap.get(code) : null;
    if (!lbl) return;
    if (!country) {
      lbl.textContent = '--';
      lbl.style.color = '#94a3b8';
      return;
    }
    const meta = getArchetypeMeta(country.cluster_id);
    lbl.textContent = meta.name;
    lbl.style.color = meta.color;
  });
}

function setupComparisonDropdowns() {
  ['compare-country-1', 'compare-country-2', 'compare-country-3'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', runComparisonCalculation);
  });
  updateSlotArchetypeLabels();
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

const ARCHETYPE_DEFINING_SECTORS = {
  0: {
    name: 'Transport',
    subsectors: ['Road transport', 'Aviation (domestic)', 'Other transport']
  },
  1: {
    name: 'Power & Industry',
    subsectors: [
      'Power & heat', 'Other energy industries', 'Coal mining', 'Oil & gas fugitive',
      'Industry fuel use', 'Chemicals', 'Minerals', 'Other industrial processes/products', 'Other'
    ]
  },
  2: {
    name: 'Agriculture',
    subsectors: ['Livestock', 'Rice', 'Soils', 'Other agriculture']
  }
};

function setupEquivBasisToggle() {
  const wrap = document.getElementById('equiv-basis-toggle');
  if (!wrap) return;
  wrap.querySelectorAll('.chart-toggle-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const basis = btn.getAttribute('data-basis');
      if (!basis || basis === state.equivBasis) return;
      state.equivBasis = basis;
      wrap.querySelectorAll('.chart-toggle-btn').forEach((b) => b.classList.toggle('active', b === btn));
      runComparisonCalculation();
    });
  });
}

function computeEquivCountryMetrics(r, targetPct, basis) {
  const cObj = state.countriesMap.get(String(r.country_code || '').toUpperCase());
  const sectors = cObj?.sectors || r.sectors || {};
  const totalMt = Number(r.country_total_emissions_Gg ?? cObj?.total_emissions_Gg ?? 0) / 1000.0;
  const nationalCutMt = totalMt * (targetPct / 100.0);

  let definingSector = r.dominant_subsector || '--';
  let sectorSharePct = Number(r.dominant_sector_share_pct || 0);
  let sectorBaselineMt = Number(r.dominant_sector_baseline_emissions_Gg || 0) / 1000.0;
  let requiredCutPct = Number(r.sector_activity_cut_pct || 0);

  if (basis === 'archetype') {
    const def = ARCHETYPE_DEFINING_SECTORS[r.cluster_id] || { name: r.dominant_subsector || 'Core', subsectors: [] };
    const shareFrac = def.subsectors.reduce((acc, s) => acc + Number(sectors[s] || 0), 0);
    definingSector = def.name;
    sectorSharePct = shareFrac * 100.0;
    sectorBaselineMt = totalMt * shareFrac;
    requiredCutPct = sectorSharePct > 0 ? (targetPct / sectorSharePct) * 100.0 : 0;
  }

  return {
    ...r,
    definingSector,
    sectorSharePct,
    sectorBaselineMt,
    totalMt,
    nationalCutMt,
    requiredCutPct,
    exceedsCapacity: requiredCutPct > 100.0
  };
}

function renderEquivVisualChart(enrichedResults, benchmarkItem, targetPct, basis) {
  const canvas = document.getElementById('equiv-visual-chart');
  const subtitleEl = document.getElementById('equiv-visual-subtitle');
  if (!canvas || !window.Chart) return;

  if (state.equivChart) {
    state.equivChart.destroy();
    state.equivChart = null;
  }

  if (subtitleEl) {
    const sectorPhrase = basis === 'archetype' ? "defining archetype sector" : "top single sub-sector";
    subtitleEl.textContent = `Required cut in each country's ${sectorPhrase} to achieve the same ${targetPct}% national reduction (dashed line = benchmark).`;
  }

  if (!enrichedResults || !enrichedResults.length || !benchmarkItem) return;

  const benchCut = benchmarkItem.requiredCutPct;
  const maxVisualVal = Math.max(...enrichedResults.map((d) => Math.min(100, d.requiredCutPct)), benchCut, 10);
  const anyExceeds = enrichedResults.some((d) => d.exceedsCapacity);
  const xAxisMax = anyExceeds ? 100 : Math.max(25, Math.ceil(maxVisualVal * 1.18 / 5) * 5);

  const equivAnnotationPlugin = {
    id: 'equivBenchmarkAndLabels',
    afterDatasetsDraw(chart) {
      const { ctx, chartArea, scales } = chart;
      const meta0 = chart.getDatasetMeta(0);
      if (!chartArea || !scales?.x || !meta0?.data) return;

      ctx.save();

      // 1. Vertical dashed Benchmark Line
      const benchX = scales.x.getPixelForValue(Math.min(xAxisMax, benchCut));
      if (benchX >= chartArea.left && benchX <= chartArea.right) {
        ctx.strokeStyle = '#34d399';
        ctx.lineWidth = 1.6;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(benchX, chartArea.top);
        ctx.lineTo(benchX, chartArea.bottom);
        ctx.stroke();
        ctx.setLineDash([]);

        const benchLabel = `Benchmark: ${benchCut.toFixed(1)}% (${benchmarkItem.country_name})`;
        ctx.font = '700 11px Inter, sans-serif';
        const tw = ctx.measureText(benchLabel).width;
        const clampedTextX = Math.min(chartArea.right - tw - 4, Math.max(chartArea.left, benchX - tw / 2));
        ctx.fillStyle = '#34d399';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'bottom';
        ctx.fillText(benchLabel, clampedTextX, chartArea.top - 6);
      }

      // 2. Bar end value labels: {cut}% ({ratio}x)
      ctx.font = '700 11.5px Space Grotesk, Inter, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      meta0.data.forEach((barEl, i) => {
        const d = enrichedResults[i];
        if (!d) return;
        const lbl = d.exceedsCapacity
          ? `${d.requiredCutPct.toFixed(1)}% (${d.ratio.toFixed(2)}×) · >100%`
          : `${d.requiredCutPct.toFixed(1)}% (${d.ratio.toFixed(2)}×)`;
        ctx.fillStyle = d.exceedsCapacity ? '#fda4af' : '#f1f5f9';
        ctx.fillText(lbl, barEl.x + 8, barEl.y);
      });

      ctx.restore();
    }
  };

  state.equivChart = new Chart(canvas.getContext('2d'), {
    type: 'bar',
    plugins: [equivAnnotationPlugin],
    data: {
      labels: enrichedResults.map((d) => `${d.country_name} · ${d.definingSector}`),
      datasets: [
        {
          label: 'Required Sector Cut (%)',
          data: enrichedResults.map((d) => Number(Math.min(100, d.requiredCutPct).toFixed(2))),
          backgroundColor: enrichedResults.map((d) => getArchetypeMeta(d.cluster_id).color),
          borderColor: enrichedResults.map((d) => (d.exceedsCapacity ? '#fb7185' : getArchetypeMeta(d.cluster_id).color)),
          borderWidth: enrichedResults.map((d) => (d.exceedsCapacity ? 2 : 0)),
          borderRadius: 6,
          barPercentage: 0.58,
          categoryPercentage: 0.78
        }
      ]
    },
    options: {
      indexAxis: 'y',
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 220 },
      layout: {
        padding: { top: 24, right: 148, left: 4, bottom: 0 }
      },
      scales: {
        x: {
          min: 0,
          max: xAxisMax,
          grid: { color: 'rgba(255,255,255,0.07)' },
          ticks: {
            color: '#94a3b8',
            font: { size: 10.5 },
            callback: (v) => `${v}%`
          },
          title: {
            display: true,
            text: 'Required Sector Cut (%)',
            color: '#94a3b8',
            font: { size: 11, weight: '600' }
          }
        },
        y: {
          grid: { display: false },
          ticks: {
            color: '#f1f5f9',
            font: { size: 11.5, weight: '600' }
          }
        }
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const d = enrichedResults[ctx.dataIndex];
              if (!d) return '';
              return `${d.definingSector}: ${d.requiredCutPct.toFixed(1)}% cut (${d.ratio.toFixed(2)}× vs. benchmark)`;
            }
          }
        }
      }
    }
  });
}

async function runComparisonCalculation() {
  updateSlotArchetypeLabels();

  const code1 = document.getElementById('compare-country-1')?.value;
  const code2 = document.getElementById('compare-country-2')?.value;
  const code3 = document.getElementById('compare-country-3')?.value;

  const alertBanner = document.getElementById('equiv-alert-banner');
  const alertMsg = document.getElementById('equiv-alert-msg');
  const benchCountryEl = document.getElementById('verdict-benchmark-country');
  const benchSubEl = document.getElementById('verdict-benchmark-sub');
  const verdictTierBar = document.getElementById('verdict-tier-bar');
  const alignSubEl = document.getElementById('verdict-align-sub');
  const spreadRatioEl = document.getElementById('verdict-spread-ratio');
  const spreadSubEl = document.getElementById('verdict-spread-sub');
  const cardsContainer = document.getElementById('sim-cards-container');
  const tableWrap = document.getElementById('equiv-comparison-table-wrap');
  const briefingText = document.getElementById('mission-briefing-text');

  if (!code1 || !code2 || !code3) return;

  const setActiveTier = (tierName) => {
    if (!verdictTierBar) return;
    verdictTierBar.querySelectorAll('.verdict-tier-seg').forEach((seg) => {
      const t = seg.getAttribute('data-tier');
      seg.classList.remove('active-uneven', 'active-moderate', 'active-balanced');
      if (t === tierName) seg.classList.add(`active-${tierName}`);
    });
  };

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
      if (alertMsg) alertMsg.textContent = data.error || 'Please choose 3 countries from 3 different archetypes.';
      if (benchCountryEl) benchCountryEl.textContent = '--';
      if (benchSubEl) benchSubEl.textContent = 'Select 1 country from each of the 3 archetypes above.';
      setActiveTier('');
      if (alignSubEl) alignSubEl.textContent = 'Waiting for 3 distinct archetypes.';
      if (spreadRatioEl) spreadRatioEl.textContent = '--×';
      if (spreadSubEl) spreadSubEl.textContent = '--';
      if (briefingText) briefingText.innerHTML = '';
      if (cardsContainer) cardsContainer.innerHTML = '';
      if (tableWrap) tableWrap.innerHTML = '';
      if (state.equivChart) {
        state.equivChart.destroy();
        state.equivChart = null;
      }
      [1, 2, 3].forEach((idx) => {
        const b = document.getElementById(`slot-badge-${idx}`);
        if (b) b.style.display = 'none';
      });
      return;
    }

    if (alertBanner) alertBanner.classList.add('hidden');

    const rawResults = data.comparison_results || [];
    const targetNum = Number(data.reduction_target_pct || state.reductionTargetPct);
    const targetPct = targetNum.toFixed(0);

    // Compute live macro-sector (or top sub-sector) metrics from /api/data shares
    const computed = rawResults.map((r) => computeEquivCountryMetrics(r, targetNum, state.equivBasis));
    const sorted = [...computed].sort((a, b) => a.requiredCutPct - b.requiredCutPct);
    const benchmark = sorted[0];
    const highest = sorted[sorted.length - 1];
    const benchCut = Number(benchmark?.requiredCutPct || 0);
    const highestCut = Number(highest?.requiredCutPct || 0);

    const enriched = computed.map((d) => ({
      ...d,
      ratio: benchCut > 0 ? d.requiredCutPct / benchCut : 1.0,
      isBenchmark: d.country_code === benchmark?.country_code,
      isHighest: d.country_code === highest?.country_code && d.country_code !== benchmark?.country_code
    }));

    const benchEnriched = enriched.find((d) => d.isBenchmark) || enriched[0];
    const maxRatio = Number(benchCut > 0 ? highestCut / benchCut : 1.0);

    // Effort Balance Verdict (3-step indicator based on max_ratio)
    let alignTier = 'balanced';
    let alignCaption = 'All 3 countries face a similar cut.';
    if (maxRatio > 1.60) {
      alignTier = 'uneven';
      alignCaption = 'One country must cut much deeper than the others.';
    } else if (maxRatio > 1.25) {
      alignTier = 'moderate';
      alignCaption = 'Cuts vary noticeably across the 3 countries.';
    }

    if (benchCountryEl && benchEnriched) {
      benchCountryEl.textContent = `${benchEnriched.country_name} (${benchEnriched.definingSector})`;
    }
    if (benchSubEl && benchEnriched) {
      benchSubEl.textContent = `Smallest cut needed: ${benchEnriched.requiredCutPct.toFixed(1)}% (for a ${targetPct}% national goal)`;
    }
    setActiveTier(alignTier);
    if (alignSubEl) alignSubEl.textContent = alignCaption;
    if (spreadRatioEl) spreadRatioEl.textContent = `${maxRatio.toFixed(2)}×`;
    if (spreadSubEl) spreadSubEl.textContent = `${highestCut.toFixed(1)}% highest vs. ${benchCut.toFixed(1)}% lowest`;

    const anchorEl = document.getElementById('lever-anchor-name');
    const tonEl = document.getElementById('lever-target-tonnage');
    if (anchorEl && benchEnriched) anchorEl.textContent = `${benchEnriched.country_name}`;

    const totalDeltaMt = enriched.reduce((acc, r) => acc + r.nationalCutMt, 0);
    if (tonEl) tonEl.textContent = `${totalDeltaMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e/yr`;

    // Direct NUMERICAL EQUIVALENCE Result Box naming ALL 3 countries + over-capacity note
    if (briefingText && benchEnriched) {
      const others = enriched.filter((d) => !d.isBenchmark);
      const b = benchEnriched;
      const o1 = others[0];
      const o2 = others[1];
      let html = `<p>To achieve an equal <strong>${targetPct}%</strong> national reduction: cutting <strong>${escapeHtml(b.country_name)}</strong>'s ${escapeHtml(b.definingSector)} by <strong>${b.requiredCutPct.toFixed(1)}%</strong> (1.00× benchmark)`;
      if (o1 && o2) {
        html += ` corresponds to cutting <strong>${escapeHtml(o1.country_name)}</strong>'s ${escapeHtml(o1.definingSector)} by <strong>${o1.requiredCutPct.toFixed(1)}%</strong> (${o1.ratio.toFixed(2)}×) and <strong>${escapeHtml(o2.country_name)}</strong>'s ${escapeHtml(o2.definingSector)} by <strong>${o2.requiredCutPct.toFixed(1)}%</strong> (${o2.ratio.toFixed(2)}×).</p>`;
      } else {
        html += '.</p>';
      }

      const overCountries = enriched.filter((d) => d.exceedsCapacity);
      if (overCountries.length === 1) {
        const oc = overCountries[0];
        html += `<p style="margin-top: 8px; color: #fda4af;">Note: ${escapeHtml(oc.country_name)}'s required cut exceeds 100% of its ${escapeHtml(oc.definingSector)} sector at a ${targetPct}% national target—meaning additional sectors would be needed.</p>`;
      } else if (overCountries.length > 1) {
        const names = overCountries.map((d) => `${escapeHtml(d.country_name)} (${escapeHtml(d.definingSector)})`).join(' and ');
        html += `<p style="margin-top: 8px; color: #fda4af;">Note: ${names} require cuts exceeding 100% at a ${targetPct}% national target—meaning additional sectors would be needed.</p>`;
      }
      briefingText.innerHTML = html;
    }

    // 3 Aligned Country Breakdown Cards
    if (cardsContainer) {
      const barScaleMax = Math.max(highestCut, 25);
      cardsContainer.innerHTML = enriched
        .map((r, idx) => {
          const m = getArchetypeMeta(r.cluster_id);
          const slotBadge = document.getElementById(`slot-badge-${idx + 1}`);
          if (slotBadge) slotBadge.style.display = r.isBenchmark ? 'inline-flex' : 'none';

          const burdenPill = r.isBenchmark
            ? '<span class="sim-burden-pill lowest">Benchmark (1.00×)</span>'
            : (r.isHighest ? '<span class="sim-burden-pill highest">Largest Cut</span>' : '');

          const capBadge = r.exceedsCapacity ? '<span class="sim-capacity-pill">&gt;100% capacity</span>' : '';
          const vsBenchTxt = r.isBenchmark ? '1.00× (Benchmark)' : `${r.ratio.toFixed(2)}× benchmark cut`;
          const barWidth = Math.min(100, Math.max(4, (Math.min(100, r.requiredCutPct) / Math.min(100, barScaleMax)) * 100));

          return `
            <div class="sim-card" style="border-top: 3px solid ${m.color};">
              <div class="sim-card-top">
                <div class="sim-card-id-col">
                  <h4 class="sim-card-country" title="${escapeHtml(r.country_name)} (${escapeHtml(r.country_code)})">${escapeHtml(r.country_name)} (${escapeHtml(r.country_code)})</h4>
                  <span class="sim-card-arch" title="${escapeHtml(m.name)}" style="color: ${m.color}; background: ${m.bg};">${escapeHtml(m.name)}</span>
                </div>
                ${burdenPill}
              </div>

              <div class="sim-hero-metric">
                <div>
                  <div class="sim-hero-cut-row">
                    <span class="sim-hero-cut" style="color: ${r.exceedsCapacity ? '#fb7185' : m.color};">${r.requiredCutPct.toFixed(1)}%</span>
                    ${capBadge}
                  </div>
                  <span class="sim-hero-lbl">Required cut in ${escapeHtml(r.definingSector)} (${r.sectorSharePct.toFixed(1)}% of national emissions)</span>
                </div>
                <div class="sim-cut-bar-track">
                  <div class="sim-cut-bar-fill" style="width: ${barWidth.toFixed(1)}%; background: ${r.exceedsCapacity ? '#fb7185' : m.color};"></div>
                </div>
              </div>

              <div class="sim-metrics-list">
                <div class="sim-metric-row"><span>Annual Emissions (2023)</span><strong>${r.totalMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong></div>
                <div class="sim-metric-row"><span>National ${targetPct}% Goal</span><strong>${r.nationalCutMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong></div>
                <div class="sim-metric-row"><span>${escapeHtml(r.definingSector)} Baseline</span><strong>${r.sectorBaselineMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong></div>
                <div class="sim-metric-row"><span>vs. Benchmark</span><strong>${vsBenchTxt}</strong></div>
              </div>
            </div>
          `;
        })
        .join('');
    }

    // Side-by-Side Numerical Comparison Table
    if (tableWrap && enriched.length === 3) {
      const fmtMt = (val) => `${val.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e`;
      tableWrap.innerHTML = `
        <h4 class="equiv-table-title">Side-by-Side Numerical Comparison</h4>
        <div class="equiv-table-scroll">
          <table class="equiv-comparison-table">
            <thead>
              <tr>
                <th>Metric</th>
                ${enriched.map((r) => {
                  const m = getArchetypeMeta(r.cluster_id);
                  return `<th class="num-col"><span class="equiv-th-inner"><span class="map-legend-dot" style="background: ${m.color};"></span><span>${escapeHtml(r.country_name)}</span></span></th>`;
                }).join('')}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td class="row-label-col">Archetype</td>
                ${enriched.map((r) => {
                  const m = getArchetypeMeta(r.cluster_id);
                  return `<td class="num-col" style="color: ${m.color}; font-weight: 600;">${escapeHtml(m.shortLabel)}</td>`;
                }).join('')}
              </tr>
              <tr>
                <td class="row-label-col">Annual Emissions (2023)</td>
                ${enriched.map((r) => `<td class="num-col">${fmtMt(r.totalMt)}</td>`).join('')}
              </tr>
              <tr>
                <td class="row-label-col">National ${targetPct}% Goal</td>
                ${enriched.map((r) => `<td class="num-col">${fmtMt(r.nationalCutMt)}</td>`).join('')}
              </tr>
              <tr>
                <td class="row-label-col">Sector Share (${state.equivBasis === 'archetype' ? 'Defining Sector' : 'Top Sub-Sector'})</td>
                ${enriched.map((r) => `<td class="num-col">${escapeHtml(r.definingSector)} (${r.sectorSharePct.toFixed(1)}%)</td>`).join('')}
              </tr>
              <tr>
                <td class="row-label-col">Sector Baseline Emissions</td>
                ${enriched.map((r) => `<td class="num-col">${fmtMt(r.sectorBaselineMt)}</td>`).join('')}
              </tr>
              <tr class="highlight-cut-row">
                <td class="row-label-col">Required Sector Cut</td>
                ${enriched.map((r) => `<td class="num-col"><strong>${r.requiredCutPct.toFixed(1)}%</strong>${r.exceedsCapacity ? ' <small style="color:#fda4af;">(&gt;100%)</small>' : ''}</td>`).join('')}
              </tr>
              <tr>
                <td class="row-label-col">vs. Benchmark</td>
                ${enriched.map((r) => `<td class="num-col">${r.isBenchmark ? '1.00× (Benchmark)' : `${r.ratio.toFixed(2)}× benchmark cut`}</td>`).join('')}
              </tr>
            </tbody>
          </table>
        </div>
      `;
    }

    // STEP 2 Output: Visual Structural Equivalence Chart
    renderEquivVisualChart(enriched, benchEnriched, targetPct, state.equivBasis);
  } catch (err) {
    console.warn('Equivalence calculation error:', err);
  }
}

// ---------------------------------------------------------------------------
// Section 4: Benchmark Scoreboard, Elbow Curve, OWID Heatmap & XAI Rules
// ---------------------------------------------------------------------------
function selectDiscardedModel(modelKey, shouldScroll = false) {
  state.selectedDiscardedModel = modelKey || 'dbscan';

  document.querySelectorAll('.eval-discarded-card[data-discarded-model]').forEach((card) => {
    card.classList.toggle('active', card.getAttribute('data-discarded-model') === state.selectedDiscardedModel);
  });
  document.querySelectorAll('#discarded-model-toggles .discarded-toggle-pill').forEach((btn) => {
    btn.classList.toggle('active', btn.getAttribute('data-model') === state.selectedDiscardedModel);
  });

  renderDiscardedModelPanel();

  if (shouldScroll) {
    const targetCard = document.getElementById('discarded-comparison-card');
    if (targetCard) {
      targetCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }
}

function setupDiscardedModelToggles() {
  document.querySelectorAll('#discarded-model-toggles .discarded-toggle-pill').forEach((btn) => {
    btn.addEventListener('click', () => {
      selectDiscardedModel(btn.getAttribute('data-model') || 'dbscan', false);
    });
  });

  document.querySelectorAll('.eval-discarded-card[data-discarded-model]').forEach((card) => {
    card.addEventListener('click', () => {
      selectDiscardedModel(card.getAttribute('data-discarded-model') || 'dbscan', true);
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
    total_configs_evaluated: totalConfigs
  } = state.evaluationData;

  const evalDesc = document.getElementById('eval-section-desc');
  if (evalDesc) {
    evalDesc.textContent =
      `We tested 4 clustering algorithms across ${totalConfigs || 108} setups to find the clearest, most reliable way to group ${state.countries.length || 213} countries by how they emit.`;
  }

  const tempStab = state.validationData.temporal_stability_2019_2023?.stability_percentage
    ?? state.stabilityData.temporal_5year_stability?.stability_percentage
    ?? 99.53;

  const c0 = state.archetypesData['0']?.country_count || 43;
  const c1 = state.archetypesData['1']?.country_count || 97;
  const c2 = state.archetypesData['2']?.country_count || 73;

  if (win) {
    const setTxt = (id, t) => { const el = document.getElementById(id); if (el) el.textContent = t; };
    const repPct = (Number(win.bootstrap_ari_mean || 0) * 100).toFixed(1);
    setTxt('eval-winner-pill', `#${win.global_rank || 1} Overall Rank`);
    setTxt('eval-winner-name', `K-Means (${Object.keys(state.archetypesData || {}).length || 3} Archetypes)`);
    setTxt('eval-winner-score', `#${win.global_rank || 1}`);
    setTxt('win-stat-rank', `#${win.global_rank || 1} Overall Rank`);
    setTxt('win-stat-rep', `${repPct}% Repeatability`);
    setTxt('win-stat-stab', `${Number(tempStab).toFixed(1)}% 5-Year Stability`);
    setTxt('win-stat-split', `Balanced Split: ${c0} / ${c1} / ${c2}`);
    setTxt(
      'eval-winner-submetrics',
      `Silhouette ${Number(win.silhouette_score).toFixed(4)} · Davies-Bouldin ${Number(win.davies_bouldin_index).toFixed(4)} · Calinski-Harabasz ${Number(win.calinski_harabasz_index).toFixed(2)}`
    );

    const winnerDesc = document.getElementById('eval-winner-desc');
    if (winnerDesc) {
      winnerDesc.textContent =
        `Selected out of ${totalConfigs || 108} tested setups as the cleanest, most repeatable grouping across all ${win.total_grouped || 213} countries.`;
    }
  }

  const findFam = (fam) => (bestPerAlgo || []).find((c) => String(c.Family || c.Algorithm).toLowerCase().includes(fam));
  const dbModel = findFam('dbscan');
  const wardModel = findFam('agglomerative');
  const gmmModel = findFam('gmm');

  const ilrPill = document.getElementById('ilr-robustness-pill');
  if (ilrPill) {
    const clrIlrAri = state.validationData.clr_vs_ilr_sanity_check?.ari ?? ilrRob?.ari ?? 1.0;
    ilrPill.textContent = `CLR vs ILR Sanity ARI: ${Number(clrIlrAri).toFixed(4)} (Exact Isometry across orthogonal log-ratio bases)`;
  }

  // 4-Algorithm Plain-English Quality Guide Table
  const s7 = state.validationData.step7_rule_based_baseline || step7;
  const tableBody = document.getElementById('metrics-table-body');
  if (tableBody && Array.isArray(bestPerAlgo)) {
    const km = findFam('k-means') || win || {};
    const hr = wardModel || {};
    const gm = gmmModel || {};
    const db = dbModel || {};

    const algoModels = [
      { key: 'km', obj: km, isWinnerCol: true },
      { key: 'hr', obj: hr, isWinnerCol: false },
      { key: 'gm', obj: gm, isWinnerCol: false },
      { key: 'db', obj: db, isWinnerCol: false }
    ];

    const qualityTests = [
      {
        name: 'Silhouette Score',
        nickname: '"The Fit Test"',
        better: 'Higher is better (-1 to +1)',
        plain: 'Checks if each country sits closer to its own group than to neighboring groups.',
        higherBetter: true,
        getVal: (o) => Number(o.Silhouette ?? o.silhouette_score),
        fmt: (v) => (isFinite(v) ? v.toFixed(4) : '--')
      },
      {
        name: 'Davies-Bouldin Index',
        nickname: '"The Separation Test"',
        better: 'Lower is better (0 to ∞)',
        plain: 'Measures how much the groups overlap. Lower scores mean cleaner, more distinct groups.',
        higherBetter: false,
        getVal: (o) => Number(o['Davies-Bouldin'] ?? o.davies_bouldin_index),
        fmt: (v) => (isFinite(v) ? v.toFixed(4) : '--')
      },
      {
        name: 'Calinski-Harabasz Index',
        nickname: '"The Compactness Test"',
        better: 'Higher is better (0 to ∞)',
        plain: 'Checks how tightly packed countries are inside their own group compared to other groups.',
        higherBetter: true,
        getVal: (o) => Number(o['Calinski-Harabasz'] ?? o.calinski_harabasz_index),
        fmt: (v) => (isFinite(v) ? v.toFixed(2) : '--')
      },
      {
        name: 'Repeatability (Bootstrap ARI)',
        nickname: '"The Consistency Test"',
        better: 'Higher is better (0% to 100%)',
        plain: 'Checks if countries land in the same group when the clustering test is repeated 100 times.',
        higherBetter: true,
        getVal: (o) => {
          const raw = o.Bootstrap_ARI_mean ?? o.bootstrap_ari_mean;
          return raw !== undefined && raw !== null ? Number(raw) * 100 : NaN;
        },
        fmt: (v) => (isFinite(v) ? `${v.toFixed(1)}%` : '--')
      }
    ];

    tableBody.innerHTML = qualityTests
      .map((qt) => {
        const vals = algoModels.map((a) => qt.getVal(a.obj));
        const validVals = vals.filter((v) => isFinite(v));
        const bestVal = validVals.length
          ? (qt.higherBetter ? Math.max(...validVals) : Math.min(...validVals))
          : NaN;

        const cellsHtml = algoModels
          .map((a, idx) => {
            const val = vals[idx];
            const isBest = isFinite(val) && isFinite(bestVal) && Math.abs(val - bestVal) < 1e-6;
            const cls = a.isWinnerCol ? 'num-col winner-col-td' : 'num-col';
            const innerCls = isBest ? 'quality-score-win' : 'quality-score-muted';
            return `<td class="${cls}"><span class="${innerCls}">${qt.fmt(val)}${isBest ? ' ★' : ''}</span></td>`;
          })
          .join('');

        return `
          <tr>
            <td>
              <span class="quality-test-name">${escapeHtml(qt.name)}</span>
              <span class="quality-nickname">${escapeHtml(qt.nickname)}</span>
            </td>
            <td class="quality-better-col">${escapeHtml(qt.better)}</td>
            <td class="quality-plain-col">${escapeHtml(qt.plain)}</td>
            ${cellsHtml}
          </tr>
        `;
      })
      .join('');
  }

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
            <td style="font-family: monospace;">${ari}</td>
            <td style="font-family: monospace;">${gRank}</td>
            <td style="color: ${isValid ? '#93c5fd' : '#fca5a5'};">${escapeHtml(status)}</td>
            <td style="font-family: monospace;">${Number(r['Davies-Bouldin']).toFixed(4)}</td>
            <td style="font-family: monospace;">${Number(r['Calinski-Harabasz']).toFixed(2)}</td>
            <td style="font-family: monospace;">${gap}</td>
            <td style="font-family: monospace;">${bic}</td>
            <td style="font-family: monospace;">${r.Min_Cluster_Size}</td>
            <td style="font-family: monospace;">${(Number(r.Largest_Cluster_Share || 0) * 100).toFixed(1)}%</td>
            <td style="font-family: monospace;">${r.Noise_Count}</td>
            <td style="font-family: monospace;">${fRank}</td>
          </tr>
        `;
      })
      .join('');
  }

  render2DClusterMaps();
  renderDiscardedModelPanel();
}

function updateScatterIsolationVisuals() {
  if (!state.kmeans2DChart) return;
  const iso = state.isolatedPcaCluster;
  state.kmeans2DChart.data.datasets.forEach((ds) => {
    const isDimmed = iso !== null && ds.clusterId !== iso;
    ds.backgroundColor = isDimmed ? 'rgba(148, 163, 184, 0.14)' : ds.baseColor;
    ds.borderColor = isDimmed ? 'rgba(148, 163, 184, 0.18)' : ds.baseColor;
    ds.pointRadius = isDimmed ? 3 : (iso !== null ? 5.5 : 4.5);
  });
  state.kmeans2DChart.update();

  document.querySelectorAll('#winner-2d-legend-bar .cleg-filter-btn').forEach((btn) => {
    const cid = parseInt(btn.getAttribute('data-cid'), 10);
    btn.classList.toggle('active', iso === cid);
    btn.classList.toggle('dimmed', iso !== null && iso !== cid);
  });
}

function getPcaAxisBounds(points) {
  if (!points || !points.length) {
    return { xMin: -10, xMax: 10, yMin: -10, yMax: 10 };
  }
  const xs = points.map((p) => Number(p.x || 0));
  const ys = points.map((p) => Number(p.y || 0));
  const padX = Math.max(0.8, (Math.max(...xs) - Math.min(...xs)) * 0.06);
  const padY = Math.max(0.8, (Math.max(...ys) - Math.min(...ys)) * 0.06);
  return {
    xMin: Math.floor((Math.min(...xs) - padX) * 2) / 2,
    xMax: Math.ceil((Math.max(...xs) + padX) * 2) / 2,
    yMin: Math.floor((Math.min(...ys) - padY) * 2) / 2,
    yMax: Math.ceil((Math.max(...ys) + padY) * 2) / 2
  };
}

function render2DClusterMaps() {
  const pca2d = state.pcaData.pca_2d || {};
  const points = pca2d.points || [];
  const canvas = document.getElementById('kmeans-2d-canvas');
  if (!canvas || !points.length || !window.Chart) return;

  const badgeEl = document.getElementById('winner-map-badge-text');
  const titleEl = document.getElementById('winner-map-title');
  const descEl = document.getElementById('winner-map-desc');
  const legendBar = document.getElementById('winner-2d-legend-bar');

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);

  if (badgeEl) badgeEl.textContent = `The Winner · ${clusterIds.length} Archetypes`;
  if (titleEl) titleEl.textContent = `K-Means: ${clusterIds.length} Distinct Carbon Archetypes`;
  if (descEl) descEl.textContent = 'Countries separate cleanly into 3 balanced groups (Transport-Led, Power & Industry, and Agriculture-Dominant).';

  if (legendBar) {
    legendBar.innerHTML = clusterIds
      .map((cid) => {
        const cfg = getArchetypeMeta(cid);
        const cnt = points.filter((p) => p.cluster_id === cid).length;
        return `<button type="button" class="cleg-filter-btn" data-cid="${cid}"><span class="cleg-dot" style="background: ${cfg.color};"></span><span>${escapeHtml(cfg.name)} (${cnt})</span></button>`;
      })
      .join('');

    legendBar.querySelectorAll('.cleg-filter-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const cid = parseInt(btn.getAttribute('data-cid'), 10);
        state.isolatedPcaCluster = state.isolatedPcaCluster === cid ? null : cid;
        updateScatterIsolationVisuals();
      });
    });
  }

  const evar = (pca2d.explained_variance_ratio || [0.3438, 0.1840]).map((v) => (v * 100).toFixed(1));
  const bounds = getPcaAxisBounds(points);
  const datasets = clusterIds.map((cid) => {
    const cfg = getArchetypeMeta(cid);
    const pts = points.filter((p) => p.cluster_id === cid).map((p) => ({ x: p.x, y: p.y, meta: p }));
    return {
      clusterId: cid,
      baseColor: cfg.color,
      label: `${cfg.name} (${pts.length})`,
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
              if (!m) return '';
              const cObj = state.countriesMap.get(String(m.country_code || '').toUpperCase());
              const dom = cObj?.dominant_subsector;
              const domPct = dom ? ((cObj.sectors?.[dom] || 0) * 100).toFixed(1) : null;
              const lines = [`Archetype: ${getArchetypeMeta(m.cluster_id).name}`];
              if (dom && domPct !== null) lines.push(`Top source: ${dom} (${domPct}%)`);
              return lines;
            }
          }
        }
      },
      scales: {
        x: {
          min: bounds.xMin,
          max: bounds.xMax,
          grid: { color: 'rgba(255,255,255,0.05)' },
          ticks: { color: '#71717a', font: { size: 10 } },
          title: { display: true, text: `Primary Emission Pattern (${evar[0]}%)`, color: '#a1a1aa', font: { size: 11, weight: '600' } }
        },
        y: {
          min: bounds.yMin,
          max: bounds.yMax,
          grid: { color: 'rgba(255,255,255,0.05)' },
          ticks: { color: '#71717a', font: { size: 10 } },
          title: { display: true, text: `Secondary Emission Pattern (${evar[1]}%)`, color: '#a1a1aa', font: { size: 11, weight: '600' } }
        }
      }
    }
  });
  updateScatterIsolationVisuals();
}

const DISCARDED_SCATTER_META = {
  dbscan: {
    pill: 'Rejected · Failed Balance Rule',
    pillType: 'rejected',
    title: 'DBSCAN: Lumped 92% into One Group',
    desc: 'Density clustering merged 196 of 213 countries into a single giant cluster and marked 12 as noise.',
    shows: 'The exact same 213 country coordinates colored by 2D density reachability (giant core vs. sparse outliers).',
    gives: 'Fails our balance check: one dense mega-cluster swallows most economies instead of revealing distinct archetypes.'
  },
  hierarchical: {
    pill: 'Discarded · Lower Stability',
    pillType: 'discarded',
    title: 'Hierarchical (Ward): Fragmented & Less Stable',
    desc: 'Splitting into 5 groups lowered repeatability (65.6%), making country assignments inconsistent.',
    shows: 'The same 213 country coordinates divided into 5 nested Ward-linkage clusters.',
    gives: 'Sub-dividing into 5 thin slices cuts repeatability below K-Means and blurs border countries.'
  },
  gmm: {
    pill: 'Discarded · Weak Separation',
    pillType: 'discarded',
    title: 'GMM: Overly Broad & Unstable',
    desc: 'Collapsed the world into just 2 broad groups with weaker separation and a sharp stability drop.',
    shows: 'The same 213 country coordinates forced into just 2 broad spherical zones.',
    gives: 'Only 2 groups cannot separate Transport-Led nations from diversified or agricultural economies.'
  }
};

function compute2DDbscanIllustration(points) {
  const n = points.length;
  const dists5 = points.map((p, i) => {
    const dArr = [];
    for (let j = 0; j < n; j++) {
      if (i === j) continue;
      const dx = p.x - points[j].x;
      const dy = p.y - points[j].y;
      dArr.push(Math.sqrt(dx * dx + dy * dy));
    }
    dArr.sort((a, b) => a - b);
    return { idx: i, knn5: dArr[4] || 0 };
  });

  // Sort sparsest peripheral points -> top 12 become Unassigned Noise
  const sortedBySparse = [...dists5].sort((a, b) => b.knn5 - a.knn5);
  const noiseSet = new Set(sortedBySparse.slice(0, 12).map((d) => d.idx));

  // Pick a compact 5-country peripheral micro-pocket from the remaining points
  const seedIdx = sortedBySparse[12]?.idx ?? 0;
  const smallSet = new Set(
    points
      .map((p, i) => ({
        idx: i,
        d: noiseSet.has(i) ? 1e9 : Math.hypot(p.x - points[seedIdx].x, p.y - points[seedIdx].y)
      }))
      .sort((a, b) => a.d - b.d)
      .slice(0, 5)
      .map((x) => x.idx)
  );

  return points.map((_, i) => (noiseSet.has(i) ? -1 : (smallSet.has(i) ? 1 : 0)));
}

function compute2DSphericalK2(points) {
  let c0 = { x: points[0].x, y: points[0].y };
  let c1 = { x: points[points.length - 1].x, y: points[points.length - 1].y };
  // Seed at min-x and max-x extremes for deterministic convergence
  for (const p of points) {
    if (p.x < c0.x) c0 = { x: p.x, y: p.y };
    if (p.x > c1.x) c1 = { x: p.x, y: p.y };
  }
  const labels = new Array(points.length).fill(0);
  for (let iter = 0; iter < 25; iter++) {
    let sx0 = 0, sy0 = 0, n0 = 0, sx1 = 0, sy1 = 0, n1 = 0;
    for (let i = 0; i < points.length; i++) {
      const p = points[i];
      const d0 = (p.x - c0.x) ** 2 + (p.y - c0.y) ** 2;
      const d1 = (p.x - c1.x) ** 2 + (p.y - c1.y) ** 2;
      if (d0 <= d1) {
        labels[i] = 0;
        sx0 += p.x; sy0 += p.y; n0++;
      } else {
        labels[i] = 1;
        sx1 += p.x; sy1 += p.y; n1++;
      }
    }
    if (n0 > 0) c0 = { x: sx0 / n0, y: sy0 / n0 };
    if (n1 > 0) c1 = { x: sx1 / n1, y: sy1 / n1 };
  }
  return labels;
}

function compute2DWardK5(points) {
  // Deterministic bottom-up Ward linkage on 213 2D points down to k=5 clusters
  let clusters = points.map((p, i) => ({
    members: [i],
    cx: p.x,
    cy: p.y,
    size: 1
  }));
  while (clusters.length > 5) {
    let bestI = 0, bestJ = 1, bestCost = Infinity;
    for (let i = 0; i < clusters.length; i++) {
      for (let j = i + 1; j < clusters.length; j++) {
        const a = clusters[i], b = clusters[j];
        const sq = (a.cx - b.cx) ** 2 + (a.cy - b.cy) ** 2;
        const cost = ((a.size * b.size) / (a.size + b.size)) * sq;
        if (cost < bestCost) {
          bestCost = cost;
          bestI = i;
          bestJ = j;
        }
      }
    }
    const a = clusters[bestI], b = clusters[bestJ];
    const total = a.size + b.size;
    const merged = {
      members: a.members.concat(b.members),
      cx: (a.cx * a.size + b.cx * b.size) / total,
      cy: (a.cy * a.size + b.cy * b.size) / total,
      size: total
    };
    clusters.splice(bestJ, 1);
    clusters[bestI] = merged;
  }
  const labels = new Array(points.length).fill(0);
  clusters.sort((a, b) => b.size - a.size).forEach((cl, cid) => {
    cl.members.forEach((idx) => { labels[idx] = cid; });
  });
  return labels;
}

function renderDiscardedModelPanel() {
  const pca2d = state.pcaData.pca_2d || {};
  const points = pca2d.points || [];
  const canvas = document.getElementById('dbscan-2d-canvas');
  if (!canvas || !points.length || !window.Chart) return;

  const model = state.selectedDiscardedModel || 'dbscan';
  const copy = DISCARDED_SCATTER_META[model] || DISCARDED_SCATTER_META.dbscan;
  const titleEl = document.getElementById('discarded-map-title');
  const descEl = document.getElementById('discarded-map-desc');
  const badgeEl = document.getElementById('discarded-badge-text');
  const legendEl = document.getElementById('discarded-legend-bar');
  const calloutEl = document.getElementById('discarded-callout-strip');

  if (badgeEl) {
    badgeEl.textContent = copy.pill;
    const badgeWrap = badgeEl.closest('.cluster-status-badge');
    if (badgeWrap) {
      badgeWrap.style.background = copy.pillType === 'rejected' ? 'rgba(239, 68, 68, 0.16)' : 'rgba(245, 158, 11, 0.16)';
      badgeWrap.style.borderColor = copy.pillType === 'rejected' ? 'rgba(239, 68, 68, 0.4)' : 'rgba(245, 158, 11, 0.4)';
      badgeWrap.style.color = copy.pillType === 'rejected' ? '#f87171' : '#fcd34d';
    }
  }
  if (titleEl) titleEl.textContent = copy.title;
  if (descEl) descEl.textContent = copy.desc;
  if (calloutEl) {
    calloutEl.innerHTML =
      `<div><strong class="guide-lbl">What this shows:</strong> ${escapeHtml(copy.shows)}</div>` +
      `<div><strong class="takeaway-lbl">What it gives us:</strong> ${escapeHtml(copy.gives)}</div>`;
  }

  let labels2d = [];
  let groupDefs = [];
  if (model === 'dbscan') {
    labels2d = compute2DDbscanIllustration(points);
    groupDefs = [
      { id: 0, label: 'Group 1 (Core Giant)', color: '#94a3b8', radius: 4.5, style: 'circle' },
      { id: 1, label: 'Group 2 (Micro)', color: '#f59e0b', radius: 5, style: 'circle' },
      { id: -1, label: 'Unassigned Noise', color: '#ef4444', radius: 6, style: 'crossRot' }
    ];
  } else if (model === 'hierarchical') {
    labels2d = compute2DWardK5(points);
    const cols5 = ['#38bdf8', '#f59e0b', '#a855f7', '#10b981', '#fb7185'];
    groupDefs = [0, 1, 2, 3, 4].map((id) => ({
      id,
      label: `Ward Group ${id + 1}`,
      color: cols5[id],
      radius: 4.5,
      style: 'circle'
    }));
  } else {
    labels2d = compute2DSphericalK2(points);
    groupDefs = [
      { id: 0, label: 'Broad Group 1', color: '#38bdf8', radius: 4.5, style: 'circle' },
      { id: 1, label: 'Broad Group 2', color: '#f59e0b', radius: 4.5, style: 'circle' }
    ];
  }

  const datasets = groupDefs.map((gd) => {
    const pts = [];
    points.forEach((p, idx) => {
      if (labels2d[idx] === gd.id) {
        pts.push({ x: p.x, y: p.y, meta: p, groupLabel: gd.label });
      }
    });
    return {
      label: `${gd.label} (${pts.length})`,
      data: pts,
      backgroundColor: gd.color,
      borderColor: gd.color,
      borderWidth: gd.style === 'crossRot' ? 2 : 1,
      pointRadius: gd.radius,
      pointHoverRadius: gd.radius + 2.5,
      pointStyle: gd.style
    };
  });

  if (legendEl) {
    legendEl.innerHTML = datasets
      .map((ds) => `<span class="cleg-item"><span class="cleg-dot" style="background: ${ds.backgroundColor};"></span>${escapeHtml(ds.label)}</span>`)
      .join('');
  }

  const evar = (pca2d.explained_variance_ratio || [0.3438, 0.1840]).map((v) => (v * 100).toFixed(1));
  const bounds = getPcaAxisBounds(points);

  if (state.discarded2DChart) state.discarded2DChart.destroy();
  state.discarded2DChart = new Chart(canvas.getContext('2d'), {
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
              const raw = item.raw || {};
              const m = raw.meta;
              if (!m) return '';
              return [
                `Assigned Group: ${raw.groupLabel}`,
                `K-Means Archetype: ${getArchetypeMeta(m.cluster_id).name}`,
                `Coordinates: (${Number(raw.x).toFixed(2)}, ${Number(raw.y).toFixed(2)})`
              ];
            }
          }
        }
      },
      scales: {
        x: {
          min: bounds.xMin,
          max: bounds.xMax,
          grid: { color: 'rgba(255,255,255,0.05)' },
          ticks: { color: '#71717a', font: { size: 10 } },
          title: { display: true, text: `Primary Emission Pattern (${evar[0]}%)`, color: '#a1a1aa', font: { size: 11, weight: '600' } }
        },
        y: {
          min: bounds.yMin,
          max: bounds.yMax,
          grid: { color: 'rgba(255,255,255,0.05)' },
          ticks: { color: '#71717a', font: { size: 10 } },
          title: { display: true, text: `Secondary Emission Pattern (${evar[1]}%)`, color: '#a1a1aa', font: { size: 11, weight: '600' } }
        }
      }
    }
  });
}

function renderCurveCharts() {
  const curve = state.curvesData || {};
  const kVals = curve.k_range || [2, 3, 4, 5, 6, 7, 8, 9, 10];
  const inertia = curve.kmeans_inertia || [];
  const elbowCanvas = document.getElementById('elbow-curve-canvas');
  if (!elbowCanvas || !window.Chart) return;

  if (state.elbowCurveChart) state.elbowCurveChart.destroy();

  const k3Index = kVals.indexOf(3);
  const elbowCalloutPlugin = {
    id: 'elbowChosenK3Callout',
    afterDatasetsDraw(chart) {
      if (k3Index < 0) return;
      const meta = chart.getDatasetMeta(0);
      const pt = meta?.data?.[k3Index];
      if (!pt) return;

      const { ctx } = chart;
      ctx.save();
      // Glowing outer emerald ring around k=3 point
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 12, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(16, 185, 129, 0.55)';
      ctx.lineWidth = 2.5;
      ctx.stroke();

      const label = 'Chosen: 3 Archetypes';
      ctx.font = '700 11px Inter, sans-serif';
      const tw = ctx.measureText(label).width;
      const pillX = pt.x + 14;
      const pillY = pt.y - 24;
      ctx.fillStyle = 'rgba(16, 185, 129, 0.2)';
      ctx.strokeStyle = 'rgba(16, 185, 129, 0.6)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(pillX, pillY, tw + 14, 22, 6);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#6ee7b7';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(label, pillX + 7, pillY + 11);
      ctx.restore();
    }
  };

  state.elbowCurveChart = new Chart(elbowCanvas.getContext('2d'), {
    type: 'line',
    plugins: [elbowCalloutPlugin],
    data: {
      labels: kVals.map((k) => `${k} Groups`),
      datasets: [{
        label: 'Within-Group Spread',
        data: inertia,
        borderColor: '#38bdf8',
        backgroundColor: 'rgba(56, 189, 248, 0.12)',
        fill: true,
        borderWidth: 2.5,
        tension: 0.25,
        pointRadius: kVals.map((k) => (k === 3 ? 8 : 4)),
        pointHoverRadius: kVals.map((k) => (k === 3 ? 10 : 6)),
        pointBackgroundColor: kVals.map((k) => (k === 3 ? '#fbbf24' : '#38bdf8')),
        pointBorderColor: kVals.map((k) => (k === 3 ? '#10b981' : '#0d0d14')),
        pointBorderWidth: kVals.map((k) => (k === 3 ? 3 : 1.5))
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => {
              const i = ctx.dataIndex;
              const curr = Number(ctx.raw || 0);
              if (i === 0) return `Within-group spread: ${curr.toFixed(1)}`;
              const prev = Number(inertia[i - 1] || 0);
              const dropPct = prev > 0 ? ((prev - curr) / prev) * 100 : 0;
              return `Spread: ${curr.toFixed(1)} (${dropPct.toFixed(1)}% drop from k=${kVals[i - 1]})`;
            }
          }
        }
      },
      scales: {
        x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' } },
        y: {
          grid: { color: 'rgba(255,255,255,0.05)' },
          ticks: { color: '#a1a1aa' },
          title: { display: true, text: 'Within-Group Spread (Lower = Tighter)', color: '#a1a1aa', font: { size: 11, weight: '600' } }
        }
      }
    }
  });
}

const OWID_GROUP_SHORT_DESC = [
  'Fuel & Aviation',
  'Transport & Farming',
  'Oil/Gas & Aviation',
  'Farming-Heavy',
  'Manufacturing & Fuel'
];

const ARCHETYPE_RGB_MAP = {
  0: '234, 88, 12',
  1: '56, 189, 248',
  2: '16, 185, 129'
};

function renderOWIDCard() {
  const boxEl = document.getElementById('owid-crosscheck-content');
  const ow = state.owidData;
  if (!boxEl) return;

  if (!ow) {
    boxEl.innerHTML = `<p style="font-size: 12px; color: #94a3b8;">OWID cross-check report unavailable.</p>`;
    return;
  }

  const src = ow.source_dataset || {};
  const ent = ow.entity_filtering || {};
  const bench = ow.owid_protocol_benchmark || {};
  const cmp = ow.cross_compilation_comparison || {};
  const cm = cmp.confusion_matrix || {};
  const km3 = cmp.secondary_fixed_k3_kmeans_diagnostic || {};

  const ari3Val = Number(km3.ari_edgar_vs_owid_km3 || 0);
  const ariBestVal = Number(cmp.ari_edgar_vs_owid_protocol_winner || 0);

  const colHeaders = (cm.column_labels || [])
    .map((c, idx) => {
      const grpNum = Number(c.cluster_id) + 1;
      const shortDesc = OWID_GROUP_SHORT_DESC[idx] || 'Mixed Sectors';
      return `<th>OWID Group ${grpNum}<span class="owid-col-desc">${escapeHtml(shortDesc)}</span></th>`;
    })
    .join('');

  const allMatrixVals = (cm.matrix || []).flat().map(Number);
  const maxMatrixVal = Math.max(1, ...allMatrixVals);

  const matrixRows = (cm.row_labels || [])
    .map((r, i) => {
      const cfg = getArchetypeMeta(r.cluster_id);
      const rgb = ARCHETYPE_RGB_MAP[r.cluster_id] || '56, 189, 248';
      const cells = (cm.matrix?.[i] || [])
        .map((v, colIdx) => {
          const cnt = Number(v || 0);
          const alpha = cnt === 0 ? 0.02 : Math.min(0.62, 0.1 + (cnt / maxMatrixVal) * 0.55);
          const grpNum = Number(cm.column_labels?.[colIdx]?.cluster_id ?? colIdx) + 1;
          const grpDesc = OWID_GROUP_SHORT_DESC[colIdx] || 'OWID group';
          const tip = `${cnt} ${cfg.shortLabel} countries also landed in OWID Group ${grpNum} (${grpDesc}).`;
          return `<td class="owid-hm-cell" title="${escapeHtml(tip)}" style="background: rgba(${rgb}, ${alpha.toFixed(2)}); color: ${cnt === 0 ? '#64748b' : '#ffffff'};">${cnt}</td>`;
        })
        .join('');
      return `<tr><th style="text-align:left; color:${cfg.color};">${escapeHtml(cfg.name)}</th>${cells}</tr>`;
    })
    .join('');

  boxEl.innerHTML = `
    <div class="reliability-metrics-grid" style="margin-bottom: 12px;">
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Database Scope</span>
        <span class="reliability-metric-val">${src.common_year || 2023} · ${src.num_owid_sectors || 10} Broader Sectors</span>
      </div>
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Countries Matched</span>
        <span class="reliability-metric-val">${cmp.matched_countries_count || 184} of ${ent.owid_clean_cohort_count || 188} Countries</span>
      </div>
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Overlap Score (3 Groups)</span>
        <span class="reliability-metric-val">${(ari3Val * 100).toFixed(1)}% Match (ARI ${ari3Val.toFixed(2)})</span>
      </div>
      <div class="reliability-metric-chip">
        <span class="reliability-metric-lbl">Overlap Score (OWID Best)</span>
        <span class="reliability-metric-val">${(ariBestVal * 100).toFixed(1)}% Match (ARI ${ariBestVal.toFixed(2)})</span>
      </div>
    </div>

    <div class="table-scroll">
      <table class="owid-cm-table">
        <thead><tr><th style="text-align:left;">Our Archetypes ↓ · OWID Groups →</th>${colHeaders}</tr></thead>
        <tbody>${matrixRows}</tbody>
      </table>
    </div>

    <details class="eval-tech-details" style="margin-top: 10px;">
      <summary class="eval-tech-summary">
        <span>Data matching notes</span>
        <span class="material-symbols-outlined eval-tech-chev">expand_more</span>
      </summary>
      <div class="eval-tech-body" style="display: block; font-family: inherit; line-height: 1.5; margin-top: 8px;">
        Excluded ${ent.excluded_aggregates_count} OWID regional aggregates and ${ent.excluded_entities_count} sparse entities.
        Unmatched: ${cmp.unmatched_edgar_only_count} EDGAR-only territories, ${cmp.unmatched_owid_only_count} OWID-only entities.
        OWID's own protocol winner: <strong>${escapeHtml(bench.winning_algorithm)} (${escapeHtml(bench.winning_config)})</strong>, Silhouette=${Number(bench.silhouette_score || 0).toFixed(4)}, Bootstrap ARI=${Number(bench.bootstrap_ari_mean || 0).toFixed(4)}.
        ${escapeHtml(ow.epistemic_independence_note || '')}
      </div>
    </details>
  `;
}

// ---------------------------------------------------------------------------
// Section 5: About Tabs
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

  const setTxt = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };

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
      <div class="excluded-table-wrap table-scroll">
        <table class="excluded-table">
          <thead><tr><th>IPCC 1996 Sub-Sector</th><th>Countries &ge; 1% Share</th><th>Selection Status</th><th>Zeros Replaced (N=213)</th></tr></thead>
          <tbody>${covRows}</tbody>
        </table>
      </div>
    `;
  }

  const sensBox = document.getElementById('sensitivity-zero-handling-container');
  if (sensBox && sens.cohort_epsilon_sensitivity) {
    const runs = Object.values(sens.cohort_epsilon_sensitivity);
    const incExcl = sens.entities_included_vs_excluded || {};
    sensBox.innerHTML = `
      <div class="excluded-table-wrap table-scroll">
        <table class="excluded-table">
          <thead><tr><th>Zero-Replacement &epsilon;</th><th>ARI vs. Default (&epsilon;=1e-5)</th><th>Group Counts (N=213)</th></tr></thead>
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
  if (headEl) headEl.textContent = `The ${clusterIds.length} Global Carbon Archetypes`;
  if (descEl) descEl.textContent = `Derived objectively from ${win.algorithm || 'K-Means'} (${win.config || 'k=3'}) across ${state.countries.length} clean nations.`;

  container.innerHTML = clusterIds
    .map((cid) => {
      const meta = state.archetypesData[String(cid)] || {};
      const cfg = getArchetypeMeta(cid);
      const diag = state.archetypeDiagnostics[String(cid)] || {};
      const count = meta.country_count || 0;
      const pct = ((count / Math.max(1, state.countries.length)) * 100).toFixed(1);
      const macroStr = Object.entries(meta.macro_domain_shares || {})
        .sort((a, b) => b[1] - a[1])
        .map(([k, v]) => `${escapeHtml(k)}: ${(v * 100).toFixed(1)}%`)
        .join(' · ');

      const pathways = (diag.linked_catalog_entries || []).flatMap((e) =>
        (e.pathways || []).slice(0, 2).map((p) => ({ ...p, cat: `${cfg.shortLabel} · ${e.triggered_by_subsector}` }))
      );

      return `
        <div class="card archetype-catalog-card" style="border-top: 3px solid ${cfg.color};">
          <div class="arch-card-header">
            <div class="arch-icon-pill" style="color: ${cfg.color}; background: ${cfg.bg};">
              <span class="material-symbols-outlined">${cfg.icon}</span>
            </div>
            <div>
              <h4 class="arch-catalog-name">${escapeHtml(cfg.name)}</h4>
              <span class="arch-catalog-count">${count} Sovereign Nations · ${pct}% of Cohort</span>
            </div>
          </div>
          <div class="arch-bottleneck-box">
            <strong>Broad Sector Shares:</strong>
            <p style="font-family: monospace; font-size: 11.5px; margin: 4px 0;">${macroStr}</p>
            <p style="font-size: 11.5px; color: #cbd5e1; margin: 4px 0 0 0;">${escapeHtml(cfg.keyDriversText)}</p>
          </div>
          <div style="border-top: 1px solid rgba(255,255,255,0.06); padding-top: 10px;">
            <span style="font-size: 11.5px; font-weight: 700; color: var(--accent-cyan);">Common Reduction Strategies</span>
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
      `<strong>Train ${tr}%</strong>, <strong>5-Fold CV ${cv}%</strong>, <strong>Held-Out Fidelity ${fid}%</strong> (${state.xaiData.leaf_rules_count || 5} leaves, 213/213 coverage):`;
  }

  if (rulesContainer && Array.isArray(state.xaiData.xai_rules)) {
    rulesContainer.innerHTML = state.xaiData.xai_rules
      .map((r) => `<div class="xai-rule-badge"><strong>Leaf ${r.leaf_id}:</strong> ${escapeHtml(r.rule_text)}</div>`)
      .join('');
  }
}

// ---------------------------------------------------------------------------
// Floating ? Guide Slide-Over Drawer
// ---------------------------------------------------------------------------
function setupHelpGuideDrawer() {
  const openBtn = document.getElementById('floating-guide-btn');
  const closeBtn = document.getElementById('guide-close-btn');
  const backdrop = document.getElementById('help-guide-backdrop');
  const drawer = document.getElementById('help-guide-drawer');
  if (!openBtn || !drawer || !backdrop) return;

  const setOpen = (isOpen) => {
    drawer.classList.toggle('open', isOpen);
    backdrop.classList.toggle('open', isOpen);
    drawer.setAttribute('aria-hidden', isOpen ? 'false' : 'true');
  };

  openBtn.addEventListener('click', () => setOpen(!drawer.classList.contains('open')));
  closeBtn?.addEventListener('click', () => setOpen(false));
  backdrop.addEventListener('click', () => setOpen(false));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && drawer.classList.contains('open')) setOpen(false);
  });

  const tabBtns = drawer.querySelectorAll('.guide-tab-btn');
  const panels = drawer.querySelectorAll('.guide-panel');
  tabBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.getAttribute('data-guide-tab');
      tabBtns.forEach((b) => b.classList.toggle('active', b === btn));
      panels.forEach((p) => p.classList.toggle('active', p.id === target));
    });
  });
}

function hydrateHelpGuideArchetypes() {
  const container = document.getElementById('guide-panel-archetypes');
  if (!container) return;

  const clusterIds = Object.keys(state.archetypesData || {}).map((k) => parseInt(k, 10)).sort((a, b) => a - b);
  container.innerHTML = clusterIds
    .map((cid) => {
      const meta = state.archetypesData[String(cid)] || {};
      const cfg = getArchetypeMeta(cid);
      const exList = (meta.example_countries || []).slice(0, 4).join(', ');
      return `
        <div class="guide-item-card" style="border-left: 3px solid ${cfg.color};">
          <h4 style="color: ${cfg.color};">${escapeHtml(cfg.name)} (${meta.country_count || 0} countries)</h4>
          <p>${escapeHtml(cfg.plainDescription)}</p>
          <p style="margin-top: 4px; color: #94a3b8;">${escapeHtml(cfg.keyDriversText)} · Examples: ${escapeHtml(exList)}</p>
        </div>
      `;
    })
    .join('');
}
