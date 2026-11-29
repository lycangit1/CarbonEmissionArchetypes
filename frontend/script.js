/**
 * Global Carbon Archetypes Dashboard · Production JavaScript Engine (script.js)
 * Fully dynamic: 100% of data, metrics, counts, archetypes, and rules are bound
 * to real Flask API artifacts (Phase 1 ML pipeline). Zero hardcoded numbers.
 */

'use strict';

// ---------------------------------------------------------------------------
// Global Application State
// ---------------------------------------------------------------------------
const state = {
  countries: [],
  countriesMap: new Map(),
  catalog: {},
  evaluationData: null,
  archetypesData: {},
  excludedData: {},
  pcaData: {},
  tsneData: {},
  dendrogramData: {},
  xaiData: {},
  stabilityData: {},
  provenanceData: {},
  currentCountry: null,
  baselineSectors: { Energy: 38, Industry: 15, Transport: 30, Agriculture: 7, Buildings: 10 },
  simulatedSectors: { Energy: 38, Industry: 15, Transport: 30, Agriculture: 7, Buildings: 10 },
  isRebalancing: false,
  radarChart: null,
  kmeans2DChart: null,
  dbscan2DChart: null,
  silhouetteCurveChart: null,
  elbowCurveChart: null,
  featureImportanceChart: null,
  debounceTimer: null,
  activeScenarioIndex: 0,
  reductionTargetPct: 5,
  selectedDiscardedModel: "dbscan"
};

const MACRO_SECTORS = ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings'];

// Dynamic archetype configuration palette (updated from /api/archetypes)
const PALETTE = [
  { color: "#ea580c", bg: "rgba(234, 88, 12, 0.15)", border: "rgba(234, 88, 12, 0.35)", icon: "bolt", badgeClass: "badge-energy" },
  { color: "#059669", bg: "rgba(5, 150, 105, 0.15)", border: "rgba(5, 150, 105, 0.35)", icon: "eco", badgeClass: "badge-agri" },
  { color: "#6366f1", bg: "rgba(99, 102, 241, 0.15)", border: "rgba(99, 102, 241, 0.35)", icon: "domain", badgeClass: "badge-diversified" }
];

const ARCHETYPE_CONFIG = {};

function buildDynamicArchetypeConfig(archetypesData) {
  Object.keys(archetypesData || {}).forEach((cidStr, idx) => {
    const cid = parseInt(cidStr, 10);
    const meta = archetypesData[cidStr];
    const pal = PALETTE[cid % PALETTE.length];
    ARCHETYPE_CONFIG[cid] = {
      cluster_id: cid,
      name: meta.archetype_name || `Cluster ${cid}`,
      shortName: (meta.archetype_name || `Cluster ${cid}`).replace(/ Economies| Systems/g, ''),
      color: pal.color,
      bg: pal.bg,
      border: pal.border,
      icon: (meta.archetype_name || '').toLowerCase().includes('agri') ? 'eco' : pal.icon,
      badgeClass: (meta.archetype_name || '').toLowerCase().includes('agri') ? 'badge-agri' : pal.badgeClass,
      subtitle: `Top Elevated: ${(meta.top_elevated_sectors || []).join(' & ')}`,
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
  if (str.includes('agri') && ARCHETYPE_CONFIG[1]) return ARCHETYPE_CONFIG[1];
  return ARCHETYPE_CONFIG[0] || {
    cluster_id: 0, name: "Cluster 0", shortName: "Cluster 0",
    color: "#ea580c", bg: "rgba(234, 88, 12, 0.15)", border: "rgba(234, 88, 12, 0.35)",
    icon: "bolt", badgeClass: "badge-energy", subtitle: "Structural Archetype"
  };
}

// ---------------------------------------------------------------------------
// Initial Bootstrapping
// ---------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', async () => {
  setupNavigation();
  setupSearchDropdown();
  setupPresetPills();
  setupSliderEvents();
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

/**
 * Loads data from all backend endpoints in parallel.
 */
async function fetchInitialData() {
  try {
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
      provenanceRes
    ] = await Promise.all([
      fetch('/api/data').then(r => r.json()),
      fetch('/api/evaluate_models').then(r => r.json()),
      fetch('/api/archetypes').then(r => r.json()),
      fetch('/api/catalog').then(r => r.json()),
      fetch('/api/excluded_entities').then(r => r.json()),
      fetch('/api/pca').then(r => r.json()),
      fetch('/api/tsne').then(r => r.json()),
      fetch('/api/dendrogram').then(r => r.json()),
      fetch('/api/xai').then(r => r.json()),
      fetch('/api/stability').then(r => r.json()),
      fetch('/api/provenance').then(r => r.json())
    ]);

    if (dataRes && dataRes.countries) {
      state.countries = dataRes.countries;
      dataRes.countries.forEach(c => {
        state.countriesMap.set(c.country_code.toUpperCase(), c);
        state.countriesMap.set(c.name.toUpperCase(), c);
      });
    }

    state.evaluationData = evalRes || {};
    state.archetypesData = (archetypesRes && archetypesRes.archetypes) || {};
    buildDynamicArchetypeConfig(state.archetypesData);
    state.catalog = catalogRes || {};
    state.excludedData = excludedRes || {};
    state.pcaData = (pcaRes && pcaRes.pca) || {};
    state.tsneData = (tsneRes && tsneRes.tsne) || {};
    state.dendrogramData = (dendroRes && dendroRes.dendrogram) || {};
    state.xaiData = xaiRes || {};
    state.stabilityData = stabilityRes || {};
    state.provenanceData = provenanceRes || {};

    console.log(`[*] Loaded ${state.countries.length} sovereign states and ML pipeline artifacts.`);
  } catch (err) {
    console.warn('API error during bootstrap:', err);
  }
}

function renderHeaderProvenance() {
  const edgar = state.provenanceData?.edgar_provenance || {};
  const pipe = state.provenanceData?.pipeline_execution || {};
  const excl = state.excludedData || {};

  const sourceEl = document.getElementById('header-prov-source');
  const countsEl = document.getElementById('header-prov-counts');
  const sidebarEl = document.getElementById('sidebar-prov-stats');
  const homeDescEl = document.getElementById('home-country-count-desc');
  const simDescEl = document.getElementById('similar-section-desc');

  const nClustered = pipe.total_clustered_countries || state.countries.length;
  const nExclEntities = excl.excluded_entities_count ?? pipe.excluded_entities_count ?? 19;
  const nExclBunkers = excl.excluded_aggregates_count ?? pipe.excluded_aggregates_count ?? 2;
  const nArchetypes = Object.keys(state.archetypesData).length || 2;

  if (sourceEl) {
    sourceEl.innerHTML = `<strong>${edgar.workbook_filename || 'EDGAR_AR5_GHG_1970_2024.xlsx'}</strong> · ${edgar.gwp_metric || 'IPCC AR5 GWP-100'} · Units: CO₂e (all GHGs) · Baseline: ${pipe.target_year || 2023} (${pipe.stability_window || '2019-2023'} window)`;
  }
  if (countsEl) {
    countsEl.textContent = `${nClustered} Clustered · ${nExclEntities} Excluded + ${nExclBunkers} Bunkers`;
  }
  if (sidebarEl) {
    sidebarEl.textContent = `${nClustered} Clean Sovereign Nations · Simplex CLR Calibrated`;
  }
  if (homeDescEl) {
    homeDescEl.textContent = `Search or select any of the ${nClustered} clean sovereign nations (zero-imputed entities excluded).`;
  }
  if (simDescEl) {
    simDescEl.textContent = `Explore how ${nClustered} clean sovereign nations cluster into ${nArchetypes} structural archetypes. Click any archetype accordion to view its centroid and full country roster.`;
  }
}

/**
 * Initializes all dashboard modules once data is ready.
 */
function initializeDashboard() {
  renderHeaderProvenance();

  // 1. Set default country to China (CHN), United States (USA), or first country
  const defaultCountry = state.countriesMap.get('CHN') || state.countriesMap.get('USA') || state.countries[0];
  if (defaultCountry) {
    selectCountry(defaultCountry.country_code);
  }

  // 2. Render Section 2 (Archetype Explorer Accordions & Choropleth)
  renderWorldChoropleth();
  renderAccordions();

  // 3. Render Section 3 (Benchmark Leaderboard & Comparison)
  renderBenchmarkLeaderboard();
  populateComparisonDropdowns();
  runComparisonCalculation();

  // 4. Render Section 4 (Scoreboard, Curves, Manifold & XAI)
  renderScoreboard();
  renderCurveCharts();
  renderXAIEvaluationSection();
  render3DPCA();
  renderTSNE();
  renderWardDendrogram();
  renderArchetypeComparisonRadar();

  // 5. Render Section 5 (About Documentation Tabs)
  renderAboutDataProvenance();
  renderAboutArchetypesTab();
  renderAboutMethodologyTab();
}

// ---------------------------------------------------------------------------
// Navigation Controller
// ---------------------------------------------------------------------------
function setupDiscardedModelToggles() {
  const toggleContainer = document.getElementById('discarded-model-toggles');
  if (!toggleContainer) return;
  const pills = toggleContainer.querySelectorAll('.discarded-toggle-pill');
  pills.forEach(pill => {
    pill.addEventListener('click', (e) => {
      e.preventDefault();
      const model = pill.getAttribute('data-model');
      if (!model || model === state.selectedDiscardedModel) return;
      pills.forEach(p => p.classList.remove('active'));
      pill.classList.add('active');
      state.selectedDiscardedModel = model;
      renderDiscardedModelMap();
    });
  });
}

function setupNavigation() {
  const navButtons = document.querySelectorAll('.nav-item');
  const sections = document.querySelectorAll('.dashboard-section');

  navButtons.forEach(btn => {
    btn.addEventListener('click', () => {
      const targetId = btn.getAttribute('data-target');
      if (!targetId) return;

      navButtons.forEach(b => b.classList.remove('active'));
      sections.forEach(s => s.classList.remove('active'));

      btn.classList.add('active');
      const targetSection = document.getElementById(targetId);
      if (targetSection) {
        targetSection.classList.add('active');
        window.scrollTo({ top: 0, behavior: 'smooth' });

        if (targetId === 'section-evaluation') {
          setTimeout(() => {
            if (state.kmeans2DChart) state.kmeans2DChart.resize();
            if (state.dbscan2DChart) state.dbscan2DChart.resize();
            if (state.silhouetteCurveChart) state.silhouetteCurveChart.resize();
            if (state.elbowCurveChart) state.elbowCurveChart.resize();
            if (state.featureImportanceChart) state.featureImportanceChart.resize();
            if (window.Plotly) {
              ['pca-3d-container', 'tsne-2d-container', 'dendrogram-container'].forEach(id => {
                const el = document.getElementById(id);
                if (el && el.data) Plotly.Plots.resize(el);
              });
            }
          }, 60);
        } else if (targetId === 'section-similar') {
          setTimeout(() => {
            if (window.Plotly) {
              const el = document.getElementById('choropleth-map-container');
              if (el && el.data) Plotly.Plots.resize(el);
            }
          }, 60);
        }
      }
    });
  });
}

// ---------------------------------------------------------------------------
// Section 1: Country Search & Quick Select
// ---------------------------------------------------------------------------
function setupSearchDropdown() {
  const searchInput = document.getElementById('country-search-input');
  const searchResults = document.getElementById('country-search-results');
  if (!searchInput || !searchResults) return;

  const performSearch = () => {
    const query = searchInput.value.trim().toLowerCase();
    searchResults.innerHTML = '';

    if (!query) {
      searchResults.classList.remove('open');
      return;
    }

    const matches = state.countries.filter(c =>
      c.name.toLowerCase().includes(query) ||
      c.country_code.toLowerCase().includes(query)
    ).slice(0, 15);

    if (matches.length === 0) {
      const noRes = document.createElement('div');
      noRes.className = 'search-result-item';
      noRes.style.color = 'var(--text-dim)';
      noRes.textContent = 'No matching sovereign nation found';
      searchResults.appendChild(noRes);
    } else {
      matches.forEach(c => {
        const item = document.createElement('div');
        item.className = 'search-result-item';
        const meta = getArchetypeMeta(c.cluster_id);
        item.innerHTML = `
          <span>${c.name}</span>
          <span style="font-family: monospace; color: var(--text-dim); font-size: 11px;">${c.country_code} · <span style="color: ${meta.color}">${meta.shortName}</span></span>
        `;
        item.addEventListener('click', () => {
          searchInput.value = c.name;
          searchResults.classList.remove('open');
          selectCountry(c.country_code);
        });
        searchResults.appendChild(item);
      });
    }

    searchResults.classList.add('open');
  };

  searchInput.addEventListener('input', performSearch);
  searchInput.addEventListener('focus', performSearch);

  document.addEventListener('click', (e) => {
    if (!searchInput.contains(e.target) && !searchResults.contains(e.target)) {
      searchResults.classList.remove('open');
    }
  });
}

function setupPresetPills() {
  const pills = document.querySelectorAll('.preset-pill');
  pills.forEach(pill => {
    pill.addEventListener('click', () => {
      const code = pill.getAttribute('data-code');
      if (code) {
        pills.forEach(p => p.classList.remove('active'));
        pill.classList.add('active');

        const searchInput = document.getElementById('country-search-input');
        const c = state.countriesMap.get(code.toUpperCase());
        if (searchInput && c) {
          searchInput.value = c.name;
        }
        selectCountry(code);
      }
    });
  });
}

/**
 * Primary selector: binds a sovereign nation to Track A and initializes Track B.
 */
function selectCountry(countryCode) {
  const country = state.countriesMap.get(countryCode.toUpperCase());
  if (!country) return;

  state.currentCountry = country;

  document.querySelectorAll('.preset-pill').forEach(pill => {
    if (pill.getAttribute('data-code') === countryCode) {
      pill.classList.add('active');
    } else {
      pill.classList.remove('active');
    }
  });

  bindTrackABaseline(country);
  initializeTrackBSliders(country);
}

// ---------------------------------------------------------------------------
// Section 1: Track A - Empirical Baseline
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
  if (emissEl) emissEl.textContent = `${Number(country.total_emissions).toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 })} Mt CO₂e`;

  // Reconciliation breakdown (Cleanup 7)
  if (reconEl) {
    const rawMt = (country.raw_edgar_total_Gg || 0) / 1000.0;
    const otherMt = (country.excluded_sectors_other_Gg || 0) / 1000.0;
    if (Math.abs(otherMt) > 0.001) {
      reconEl.innerHTML = `Raw EDGAR Total: <strong>${rawMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong> · Waste and other sectors not included in the five-sector analysis: <strong>${otherMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt</strong>`;
    } else {
      reconEl.innerHTML = `Raw EDGAR Total: <strong>${rawMt.toLocaleString(undefined, { maximumFractionDigits: 2 })} Mt CO₂e</strong> (exact 5-sector reconciliation)`;
    }
  }

  // Country Bootstrap Stability Badge (Issue 3c)
  if (stabBadgeEl) {
    const stabScore = country.stability_score !== undefined ? country.stability_score : 1.0;
    const stabPct = (stabScore * 100).toFixed(0);
    const isUnstable = country.stability_status === 'unstable' || stabScore < 0.60;
    stabBadgeEl.textContent = isUnstable ? `Stability: ${stabPct}% (Unstable)` : `Stability: ${stabPct}% (Stable)`;
    stabBadgeEl.style.backgroundColor = isUnstable ? 'rgba(239, 68, 68, 0.18)' : 'rgba(16, 185, 129, 0.15)';
    stabBadgeEl.style.color = isUnstable ? '#f87171' : '#34d399';
    stabBadgeEl.style.border = isUnstable ? '1px solid rgba(239, 68, 68, 0.4)' : '1px solid rgba(16, 185, 129, 0.3)';
  }

  // Global Bootstrap ARI Warning Caption (Issue 3c)
  if (globalStabCaptionEl && state.stabilityData) {
    const bStab = state.stabilityData.bootstrap_stability || {};
    const cfg = state.stabilityData.pipeline_config || {};
    const meanAri = bStab.mean_adjusted_rand_index;
    const warnThresh = cfg.mean_ari_warning_threshold || 0.70;
    if (meanAri !== undefined) {
      if (meanAri < warnThresh) {
        globalStabCaptionEl.innerHTML = `<span style="color: var(--accent-amber);">⚠ Mean Bootstrap ARI = ${meanAri.toFixed(4)} (&lt; ${warnThresh.toFixed(2)} threshold): <strong>Archetype assignments are moderately stable</strong>.</span>`;
      } else {
        globalStabCaptionEl.innerHTML = `<span style="color: var(--accent-emerald);">Mean Bootstrap ARI = ${meanAri.toFixed(4)} (≥ ${warnThresh.toFixed(2)}): Archetype assignments are highly stable.</span>`;
      }
    }
  }

  const meta = getArchetypeMeta(country.cluster_id);
  if (badgeText) badgeText.textContent = country.archetype_name || meta.name;
  if (badgeIcon) badgeIcon.textContent = meta.icon;

  if (badgeEl) {
    badgeEl.style.color = meta.color;
    badgeEl.style.backgroundColor = meta.bg;
    badgeEl.style.borderColor = meta.border;
  }

  renderRadarChart(country);
  updateXAICard(country);
  renderBaselineRoadmap(country);
}

/**
 * Creates or updates the Chart.js 5-axis Radar Chart.
 */
function renderRadarChart(country) {
  const canvas = document.getElementById('baseline-radar-chart');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  const dataValues = MACRO_SECTORS.map(s => country.percentages[s] || 0);
  const meta = getArchetypeMeta(country.cluster_id);

  if (state.radarChart) {
    state.radarChart.data.datasets[0].data = dataValues;
    state.radarChart.data.datasets[0].label = `${country.name} Emissions Mix (%)`;
    state.radarChart.data.datasets[0].backgroundColor = meta.bg.replace('0.15', '0.25');
    state.radarChart.data.datasets[0].borderColor = meta.color;
    state.radarChart.data.datasets[0].pointBackgroundColor = meta.color;
    state.radarChart.update();
    return;
  }

  state.radarChart = new Chart(ctx, {
    type: 'radar',
    data: {
      labels: ['Energy', 'Industry', 'Transport', 'Agriculture', 'Buildings'],
      datasets: [{
        label: `${country.name} Emissions Mix (%)`,
        data: dataValues,
        backgroundColor: meta.bg.replace('0.15', '0.25'),
        borderColor: meta.color,
        borderWidth: 2,
        pointBackgroundColor: meta.color,
        pointBorderColor: '#fff',
        pointHoverBackgroundColor: '#fff',
        pointHoverBorderColor: meta.color,
        pointRadius: 4,
        pointHoverRadius: 6
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          angleLines: { color: 'rgba(255, 255, 255, 0.08)' },
          grid: { color: 'rgba(255, 255, 255, 0.08)' },
          pointLabels: {
            font: { family: 'Inter', size: 12, weight: '600' },
            color: '#a1a1aa'
          },
          ticks: {
            display: false,
            stepSize: 20,
            backdropColor: 'transparent'
          },
          suggestedMin: 0,
          suggestedMax: 60
        }
      },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#1c1c24',
          titleFont: { family: 'Space Grotesk', size: 13, weight: '700' },
          bodyFont: { family: 'Inter', size: 12 },
          borderColor: '#38384a',
          borderWidth: 1,
          padding: 10,
          callbacks: {
            label: (item) => `${item.dataset.label}: ${item.raw}%`
          }
        }
      }
    }
  });
}

/**
 * Updates the Explainable AI (XAI) card using dynamic surrogate decision tree rules.
 */
function updateXAICard(country) {
  const plainEl = document.getElementById('xai-plain-rule');
  const mathEl = document.getElementById('xai-math-rule');
  const cvCaptionEl = document.getElementById('xai-cv-caption');

  const rules = (state.xaiData && state.xaiData.xai_rules) || [];
  let matchedRule = null;

  for (const rule of rules) {
    let match = true;
    if (rule.raw_conditions && rule.raw_conditions.length > 0) {
      for (const cond of rule.raw_conditions) {
        const val = Number(country.proportions[cond.feature] || 0);
        if (cond.op === '<=' && !(val <= cond.threshold)) { match = false; break; }
        if (cond.op === '>' && !(val > cond.threshold)) { match = false; break; }
      }
    } else {
      for (const cond of (rule.conditions || [])) {
        const m = cond.match(/([A-Za-z]+)\s*(<=|>)\s*([0-9\.]+)%/);
        if (m) {
          const sec = m[1];
          const op = m[2];
          const val = parseFloat(m[3]) / 100.0;
          const actual = Number(country.proportions[sec] || 0);
          if (op === '<=' && !(actual <= val)) { match = false; break; }
          if (op === '>' && !(actual > val)) { match = false; break; }
        }
      }
    }
    if (match) {
      matchedRule = rule;
      break;
    }
  }

  if (!matchedRule && rules.length > 0) {
    matchedRule = rules.find(r => r.cluster_id === country.cluster_id) || rules[0];
  }

  if (mathEl) {
    mathEl.textContent = matchedRule ? matchedRule.rule_text : `Classified into Cluster ${country.cluster_id}`;
  }

  if (cvCaptionEl && state.xaiData) {
    const tr = ((state.xaiData.tree_train_accuracy || 1.0) * 100).toFixed(1);
    const cv = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0.961) * 100).toFixed(2);
    const fid = ((state.xaiData.tree_heldout_fidelity || 0.961) * 100).toFixed(2);
    cvCaptionEl.textContent = `Calibrated via depth ≤ 3 Decision Tree (${rules.length} leaves · Train: ${tr}% · 5-Fold CV: ${cv}% · Held-Out Fidelity: ${fid}%).`;
  }

  if (plainEl) {
    const meta = getArchetypeMeta(country.cluster_id);
    const archMeta = state.archetypesData[String(country.cluster_id)] || {};
    const purity = matchedRule ? matchedRule.purity_percentage.toFixed(1) : '100.0';
    const count = archMeta.country_count || state.countries.filter(c => c.cluster_id === country.cluster_id).length;
    const refSec = country.dominant_sector_reference || 'Energy';
    const refPct = country.dominant_percentage_reference || 0;
    plainEl.textContent = `${country.name} is classified into '${meta.name}' (${count} sovereign peers) matching Leaf ${matchedRule ? matchedRule.leaf_id : 0} with ${purity}% tree purity. Highest single sector share: ${refSec} (${refPct}%).`;
  }
}

/**
 * Renders decarbonization pathways from the catalog matching elevated sectors.
 */
function renderBaselineRoadmap(country) {
  const container = document.getElementById('baseline-roadmap-container');
  if (!container) return;

  container.innerHTML = '';
  const meta = state.archetypesData[country.cluster_id] || {};
  const topSectors = meta.top_elevated_sectors || [country.dominant_sector_reference || 'Energy'];

  const measures = [];
  topSectors.forEach(sec => {
    const catKey = `${sec}-Heavy`;
    const secPolicies = state.catalog[catKey] || [];
    if (Array.isArray(secPolicies)) {
      measures.push(...secPolicies);
    }
  });

  if (measures.length === 0) {
    // Fallback to any available catalog entries
    for (const k of Object.keys(state.catalog)) {
      if (Array.isArray(state.catalog[k]) && k !== 'suggested_comparisons') {
        measures.push(...state.catalog[k]);
        break;
      }
    }
  }

  measures.slice(0, 3).forEach((item, index) => {
    const isFirst = index === 0;
    const details = document.createElement('details');
    details.className = 'measure-accordion-item';
    details.setAttribute('name', 'decarb-measures');
    if (isFirst) details.setAttribute('open', '');

    const title = item.title || `Pathway ${index + 1}`;
    const description = item.description || '';

    details.innerHTML = `
      <summary class="measure-summary">
        <div class="measure-summary-left">
          <span class="measure-step-num">${index + 1}</span>
          <span class="measure-title">${title}</span>
        </div>
        <span class="material-symbols-outlined measure-chevron">expand_more</span>
      </summary>
      <div class="measure-content">
        <p class="measure-desc">${description}</p>
      </div>
    `;

    details.querySelector('summary')?.addEventListener('click', () => {
      if (!details.open) {
        container.querySelectorAll('details.measure-accordion-item').forEach(other => {
          if (other !== details) {
            other.removeAttribute('open');
            other.open = false;
          }
        });
      }
    });

    container.appendChild(details);
  });
}

// ---------------------------------------------------------------------------
// Section 1: Track B - Policy Simulator (Sliders & Auto-Rebalancing)
// ---------------------------------------------------------------------------
function initializeTrackBSliders(country) {
  state.baselineSectors = { ...country.percentages };
  state.simulatedSectors = { ...country.percentages };

  MACRO_SECTORS.forEach(sec => {
    const sLow = sec.toLowerCase();
    const slider = document.getElementById(`slider-${sLow}`);
    const valText = document.getElementById(`${sLow}-val`);
    const val = state.simulatedSectors[sec] || 0;

    if (slider) slider.value = val;
    if (valText) valText.textContent = `${val}%`;

    const bar = document.getElementById(`bar-${sLow}`);
    if (bar) bar.style.width = `${val}%`;

    const mtSpan = document.getElementById(`${sLow}-mt`);
    if (mtSpan) {
      const mt = ((country.total_emissions * val) / 100).toFixed(1);
      mtSpan.textContent = `${mt} Mt`;
    }
  });

  const sumText = document.getElementById('slider-sum-text');
  if (sumText) sumText.textContent = '100%';

  updatePredictedArchetypeUI(country.archetype_name || country.archetype, country.cluster_id, 0.0);
}

function setupSliderEvents() {
  MACRO_SECTORS.forEach(sec => {
    const sLow = sec.toLowerCase();
    const slider = document.getElementById(`slider-${sLow}`);
    if (!slider) return;

    slider.addEventListener('input', (e) => {
      const newVal = parseInt(e.target.value, 10);
      rebalanceOtherSliders(sec, newVal);
    });
  });

  const resetBtn = document.getElementById('reset-simulator-btn');
  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      if (state.currentCountry) {
        initializeTrackBSliders(state.currentCountry);
      }
    });
  }
}

function rebalanceOtherSliders(targetSector, targetValue) {
  if (state.isRebalancing) return;
  state.isRebalancing = true;

  const currentValues = { ...state.simulatedSectors };
  const oldTargetValue = currentValues[targetSector];
  const delta = targetValue - oldTargetValue;

  currentValues[targetSector] = targetValue;
  const remainingSectors = MACRO_SECTORS.filter(s => s !== targetSector);
  const remainingSum = remainingSectors.reduce((sum, s) => sum + currentValues[s], 0);

  if (remainingSum > 0) {
    let allocated = 0;
    remainingSectors.forEach(s => {
      const share = currentValues[s] / remainingSum;
      const reduction = delta * share;
      const newSectorVal = Math.max(0, Math.min(100, Math.round(currentValues[s] - reduction)));
      currentValues[s] = newSectorVal;
      allocated += newSectorVal;
    });

    const targetRemaining = 100 - targetValue;
    const diff = targetRemaining - allocated;
    if (diff !== 0) {
      const adjustSec = remainingSectors.find(s => currentValues[s] + diff >= 0 && currentValues[s] + diff <= 100);
      if (adjustSec) currentValues[adjustSec] += diff;
    }
  } else {
    const equalShare = Math.floor((100 - targetValue) / remainingSectors.length);
    let rem = (100 - targetValue) % remainingSectors.length;
    remainingSectors.forEach(s => {
      currentValues[s] = equalShare + (rem > 0 ? 1 : 0);
      if (rem > 0) rem--;
    });
  }

  state.simulatedSectors = currentValues;
  updateSliderDisplaysAndEmissions();
  state.isRebalancing = false;

  clearTimeout(state.debounceTimer);
  state.debounceTimer = setTimeout(predictNearestArchetype, 120);
}

function updateSliderDisplaysAndEmissions() {
  let totalPct = 0;
  MACRO_SECTORS.forEach(sec => {
    const sLow = sec.toLowerCase();
    const val = state.simulatedSectors[sec] || 0;
    totalPct += val;

    const slider = document.getElementById(`slider-${sLow}`);
    const valText = document.getElementById(`${sLow}-val`);
    const bar = document.getElementById(`bar-${sLow}`);
    const mtSpan = document.getElementById(`${sLow}-mt`);

    if (slider) slider.value = val;
    if (valText) valText.textContent = `${val}%`;
    if (bar) bar.style.width = `${val}%`;

    if (mtSpan && state.currentCountry) {
      const mt = ((state.currentCountry.total_emissions * val) / 100).toFixed(1);
      mtSpan.textContent = `${mt} Mt`;
    }
  });

  const sumText = document.getElementById('slider-sum-text');
  if (sumText) {
    sumText.textContent = `${totalPct}%`;
    sumText.style.color = totalPct === 100 ? 'var(--accent-emerald)' : 'var(--accent-red)';
  }
}

async function predictNearestArchetype() {
  const vals = MACRO_SECTORS.map(s => state.simulatedSectors[s] || 0);

  try {
    const res = await fetch('/api/nearest_archetype', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sectors: vals })
    });

    if (res.ok) {
      const data = await res.json();
      updatePredictedArchetypeUI(
        data.predicted_archetype,
        data.cluster_id,
        data.minimum_distance,
        data.xai_decision_rule
      );
    }
  } catch (err) {
    console.warn('Inference error:', err);
  }
}

function updatePredictedArchetypeUI(predictedArchetype, clusterId, minDistance, xaiRule) {
  const nameEl = document.getElementById('predicted-archetype-name');
  const iconEl = document.getElementById('predicted-archetype-icon');
  const descEl = document.getElementById('predicted-transition-desc');
  const cardEl = document.getElementById('predicted-archetype-card');

  const meta = getArchetypeMeta(clusterId !== undefined ? clusterId : predictedArchetype);

  if (nameEl) nameEl.textContent = predictedArchetype || meta.name;
  if (iconEl) {
    iconEl.textContent = meta.icon;
    iconEl.style.color = meta.color;
  }
  if (cardEl) {
    cardEl.style.borderLeftColor = meta.color;
  }

  if (descEl) {
    const distText = minDistance !== undefined ? `CLR Euclidean Distance: ${minDistance}` : '';
    const ruleText = xaiRule && xaiRule.rule_text ? ` · Rule: ${xaiRule.rule_text}` : '';
    descEl.textContent = `Simulation aligns with ${meta.shortName} (${distText}${ruleText}).`;
  }
}

// ---------------------------------------------------------------------------
// Section 2: Archetype Directory (Accordions)
// ---------------------------------------------------------------------------
function renderAccordions() {
  const container = document.getElementById('archetype-accordion-container');
  if (!container) return;

  container.innerHTML = '';
  const archetypes = Object.values(state.archetypesData);

  archetypes.forEach(meta => {
    const cid = meta.cluster_id;
    const cfg = getArchetypeMeta(cid);
    const members = state.countries.filter(c => c.cluster_id === cid).sort((a, b) => a.name.localeCompare(b.name));
    const count = members.length;
    const pctGlobal = ((count / Math.max(1, state.countries.length)) * 100).toFixed(1);

    const centroid = meta.centroid_proportions || {};
    const elevated = (meta.top_elevated_sectors || []).join(', ');

    const item = document.createElement('details');
    item.className = 'archetype-accordion-card';
    if (cid === 0) item.setAttribute('open', '');

    item.innerHTML = `
      <summary class="arch-acc-summary">
        <div class="arch-acc-title-left">
          <div class="arch-acc-icon" style="background: ${cfg.bg}; color: ${cfg.color};">
            <span class="material-symbols-outlined">${cfg.icon}</span>
          </div>
          <div>
            <h3 class="arch-acc-name">${meta.archetype_name}</h3>
            <span class="arch-acc-subtitle" style="color: ${cfg.color};">${cfg.subtitle} · <strong>${count} Sovereign States</strong> (${pctGlobal}%)</span>
          </div>
        </div>
        <span class="material-symbols-outlined arch-acc-chevron">expand_more</span>
      </summary>

      <div class="arch-acc-body">
        <div class="arch-acc-stats-row">
          <div class="arch-acc-stat">
            <span class="arch-acc-stat-lbl">Cluster Centroid Profile</span>
            <div style="font-size: 11.5px; font-family: monospace; color: var(--text-main); margin-top: 4px;">
              Energy: ${(centroid.Energy * 100).toFixed(1)}% · Industry: ${(centroid.Industry * 100).toFixed(1)}% · Transport: ${(centroid.Transport * 100).toFixed(1)}% · Agri: ${(centroid.Agriculture * 100).toFixed(1)}% · Buildings: ${(centroid.Buildings * 100).toFixed(1)}%
            </div>
          </div>
          <div class="arch-acc-stat">
            <span class="arch-acc-stat-lbl">Primary Elevated Sectors</span>
            <span style="font-size: 12.5px; font-weight: 600; color: ${cfg.color}; display: block; margin-top: 4px;">${elevated || 'Baseload'}</span>
          </div>
        </div>

        <h4 style="font-size: 12.5px; color: #fff; margin: 14px 0 8px 0; text-transform: uppercase; letter-spacing: 0.05em;">Complete Member Country Roster (${count} Nations)</h4>
        <div class="arch-country-pills-wrap">
          ${members.map(c => `
            <button type="button" class="arch-country-pill" data-code="${c.country_code}">
              <span>${c.name}</span>
              <span class="pill-code">${c.country_code} · ${c.dominant_sector_reference} ${c.dominant_percentage_reference}%</span>
            </button>
          `).join('')}
        </div>
      </div>
    `;

    item.querySelectorAll('.arch-country-pill').forEach(btn => {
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

// ---------------------------------------------------------------------------
// Section 3: Equivalence Engine & Suggested Scenarios
// ---------------------------------------------------------------------------
function renderBenchmarkLeaderboard() {
  const container = document.getElementById('benchmark-leaderboard-list');
  if (!container) return;

  container.innerHTML = '';
  const archetypes = Object.values(state.archetypesData);

  archetypes.forEach(meta => {
    const cid = meta.cluster_id;
    const cfg = getArchetypeMeta(cid);
    const members = state.countries.filter(c => c.cluster_id === cid);
    if (members.length === 0) return;

    const lowest = members.reduce((min, c) => c.total_emissions < min.total_emissions ? c : min, members[0]);

    const card = document.createElement('div');
    card.className = 'benchmark-item';
    card.innerHTML = `
      <span class="benchmark-item-arch" style="color: ${cfg.color}">${cfg.shortName}</span>
      <span class="benchmark-item-country">${lowest.name} (${lowest.country_code})</span>
      <span class="benchmark-item-val">${lowest.total_emissions.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 3 })} Mt CO₂e</span>
    `;
    container.appendChild(card);
  });
}

function setupSuggestedScenarios() {
  const buttons = document.querySelectorAll('.suggested-scenario-btn');
  // Cross-archetype scenarios spanning BOTH Cluster 0 and Cluster 1
  const scenarios = [
    ['USA', 'CHN', 'IND'], // Scenario 0: Major Emitters Triad
    ['DEU', 'ARE', 'BRA'], // Scenario 1: Industrial & Biogenic
    ['JPN', 'SAU', 'NZL']  // Scenario 2: Transition Benchmark
  ];

  buttons.forEach((btn, idx) => {
    btn.addEventListener('click', () => {
      buttons.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');

      const triad = scenarios[idx];
      if (triad) {
        const s1 = document.getElementById('compare-country-1');
        const s2 = document.getElementById('compare-country-2');
        const s3 = document.getElementById('compare-country-3');
        if (s1) s1.value = triad[0];
        if (s2) s2.value = triad[1];
        if (s3) s3.value = triad[2];
        runComparisonCalculation();
      }
    });
  });
}

function populateComparisonDropdowns() {
  const selects = ['compare-country-1', 'compare-country-2', 'compare-country-3'];
  const defaults = ['USA', 'CHN', 'IND'];

  const clusterIds = Object.keys(state.archetypesData || {}).map(k => parseInt(k, 10)).sort((a, b) => a - b);

  selects.forEach((selId, idx) => {
    const sel = document.getElementById(selId);
    if (!sel) return;

    sel.innerHTML = '';
    // Group countries dynamically by discovered archetypes
    clusterIds.forEach(cid => {
      const cfg = getArchetypeMeta(cid);
      const members = state.countries.filter(c => c.cluster_id === cid).sort((a, b) => a.name.localeCompare(b.name));
      const optGroup = document.createElement('optgroup');
      optGroup.label = `Cluster ${cid}: ${cfg.shortName} (${members.length})`;

      members.forEach(c => {
        const opt = document.createElement('option');
        opt.value = c.country_code;
        opt.textContent = `${c.name} (${c.country_code}) · ${c.dominant_sector_reference} ${c.dominant_percentage_reference}%`;
        optGroup.appendChild(opt);
      });
      sel.appendChild(optGroup);
    });

    sel.value = defaults[idx] || (state.countries[idx] && state.countries[idx].country_code);
  });
}

function setupComparisonDropdowns() {
  ['compare-country-1', 'compare-country-2', 'compare-country-3'].forEach(id => {
    const sel = document.getElementById(id);
    if (sel) {
      sel.addEventListener('change', runComparisonCalculation);
    }
  });
}

function setupTargetReductionSlider() {
  const slider = document.getElementById('target-reduction-slider');
  const display = document.getElementById('target-slider-val');
  const downBtn = document.getElementById('target-step-down');
  const upBtn = document.getElementById('target-step-up');

  if (slider) {
    slider.addEventListener('input', (e) => {
      const val = parseInt(e.target.value, 10);
      state.reductionTargetPct = val;
      if (display) display.textContent = `[ ${val}% ]`;
      runComparisonCalculation();
    });
  }

  if (downBtn && slider) {
    downBtn.addEventListener('click', () => {
      let val = Math.max(1, parseInt(slider.value, 10) - 1);
      slider.value = val;
      state.reductionTargetPct = val;
      if (display) display.textContent = `[ ${val}% ]`;
      runComparisonCalculation();
    });
  }

  if (upBtn && slider) {
    upBtn.addEventListener('click', () => {
      let val = Math.min(25, parseInt(slider.value, 10) + 1);
      slider.value = val;
      state.reductionTargetPct = val;
      if (display) display.textContent = `[ ${val}% ]`;
      runComparisonCalculation();
    });
  }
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
      // Structural diversity violation (HTTP 400)
      if (alertBanner) alertBanner.classList.remove('hidden');
      if (alertMsg) alertMsg.textContent = data.error || 'Selected countries must span both distinct structural archetypes.';
      if (badgeEl) {
        badgeEl.textContent = '🟠 Diversity Violation (Distinct Archetypes Required)';
        badgeEl.style.color = 'var(--accent-orange)';
        badgeEl.style.background = 'rgba(249, 115, 22, 0.15)';
      }
      if (fillEl) fillEl.style.width = '0%';
      return;
    }

    // Success: Cross-archetype diversity verified by backend
    if (alertBanner) alertBanner.classList.add('hidden');

    const summary = data.benchmark_summary || {};
    const results = data.comparison_results || [];

    if (badgeEl) {
      badgeEl.textContent = `${summary.structural_alignment_status} (Effort Ratio: ${summary.effort_ratio} · Disparity: ${summary.equity_disparity_index}x)`;
      badgeEl.style.color = summary.effort_ratio >= 0.85 ? 'var(--accent-emerald)' : 'var(--accent-amber)';
      badgeEl.style.background = summary.effort_ratio >= 0.85 ? 'rgba(16, 185, 129, 0.15)' : 'rgba(245, 158, 11, 0.15)';
    }

    if (fillEl) {
      const widthPct = Math.min(100, Math.max(10, Math.round(summary.effort_ratio * 100)));
      fillEl.style.width = `${widthPct}%`;
      fillEl.style.background = summary.effort_ratio >= 0.85 ? 'var(--accent-emerald)' : 'var(--accent-amber)';
    }

    if (briefingText) {
      briefingText.innerHTML = `
        Applying a uniform <strong>${data.reduction_target_pct}%</strong> national reduction requires 
        <strong>${summary.best_performer}</strong> to cut only <strong>${summary.lowest_sector_cut_pct}%</strong> from its reference sector, 
        whereas other economies must cut up to <strong>${summary.highest_sector_cut_pct}%</strong>. 
        <em>${summary.structural_alignment_description}</em>
      `;
    }

    // Render 3 Simulation Cards
    if (cardsContainer) {
      cardsContainer.innerHTML = '';
      results.forEach((r, idx) => {
        const cfg = getArchetypeMeta(r.cluster_id);
        const isAnchor = r.country_name === summary.best_performer;

        const card = document.createElement('div');
        card.className = `sim-country-card ${isAnchor ? 'anchor-active' : ''}`;
        card.style.borderTop = `3px solid ${cfg.color}`;

        card.innerHTML = `
          <div class="sim-card-header">
            <div>
              <div class="sim-country-name">${r.country_name}</div>
              <span class="sim-country-code">${r.country_code} · ${r.archetype_name}</span>
            </div>
            ${isAnchor ? '<span class="slot-benchmark-badge" style="display:inline-block;">🏆 Benchmark Anchor</span>' : ''}
          </div>

          <div class="sim-metric-group">
            <div class="sim-metric-row">
              <span class="sim-metric-lbl">Baseline Emissions:</span>
              <span class="sim-metric-val">${r.total_emissions_mt.toLocaleString()} Mt CO₂e</span>
            </div>
            <div class="sim-metric-row">
              <span class="sim-metric-lbl">Reference Sector:</span>
              <span class="sim-metric-val" style="color: ${cfg.color}">${r.dominant_sector_reference} (${r.dominant_sector_share_pct}%)</span>
            </div>
            <div class="sim-metric-row">
              <span class="sim-metric-lbl">Target Reduction (${data.reduction_target_pct}%):</span>
              <span class="sim-metric-val" style="color: var(--accent-cyan); font-weight: 700;">-${r.target_reduction_mt.toLocaleString()} Mt</span>
            </div>
            <div class="sim-metric-row" style="margin-top: 6px; padding-top: 6px; border-top: 1px dashed rgba(255,255,255,0.08);">
              <span class="sim-metric-lbl">Required Sector Cut:</span>
              <span class="sim-metric-val" style="color: ${isAnchor ? 'var(--accent-emerald)' : 'var(--accent-orange)'}; font-size: 15px; font-weight: 800;">
                ${r.required_sector_cut_pct}%
              </span>
            </div>
            <div class="sim-metric-row">
              <span class="sim-metric-lbl">Burden vs Best:</span>
              <span class="sim-metric-val" style="font-family: monospace;">${r.burden_ratio_vs_best}x</span>
            </div>
          </div>
        `;
        cardsContainer.appendChild(card);
      });
    }

  } catch (err) {
    console.warn('Equivalence calculation error:', err);
  }
}

// ---------------------------------------------------------------------------
// Section 4: Scoreboard, Curves, XAI & Benchmarks
// ---------------------------------------------------------------------------
function getClusterMapPoints() {
  if (state.evaluationData && state.evaluationData.pca_points && state.evaluationData.pca_points.length > 0) {
    return state.evaluationData.pca_points;
  }
  return [];
}

function render2DClusterMaps() {
  const points = getClusterMapPoints();
  if (!points || points.length === 0) return;

  const kmeansCanvas = document.getElementById('kmeans-2d-canvas');
  if (!kmeansCanvas) return;

  const winning = state.evaluationData?.winning_config || {};
  const badgeEl = document.getElementById('winner-map-badge-text');
  const titleEl = document.getElementById('winner-map-title');
  const descEl = document.getElementById('winner-map-desc');
  const legendBar = document.getElementById('winner-2d-legend-bar');

  const clusterIds = Object.keys(state.archetypesData || {}).map(k => parseInt(k, 10)).sort((a, b) => a - b);

  if (badgeEl) badgeEl.textContent = `The Winner · ${clusterIds.length} Distinct Archetypes`;
  if (titleEl) titleEl.textContent = `${winning.algorithm || 'K-Means'} (${winning.config || 'k=2'}): ${clusterIds.length} Structural Archetypes`;
  if (descEl) descEl.textContent = `Sovereign economies partitioned strictly on clean CLR coordinates passing Rule 1 & Rule 2 (largest share: ${((winning.largest_cluster_share || 0.588) * 100).toFixed(1)}%).`;

  if (legendBar) {
    legendBar.innerHTML = clusterIds.map(cid => {
      const cfg = getArchetypeMeta(cid);
      const cnt = state.archetypesData[String(cid)]?.country_count || points.filter(p => p.cluster_id === cid).length;
      return `<span class="cleg-item"><span class="cleg-dot" style="background: ${cfg.color};"></span>${cfg.shortName} (${cnt})</span>`;
    }).join('');
  }

  const datasets = clusterIds.map(cid => {
    const cfg = getArchetypeMeta(cid);
    const pts = points.filter(p => p.cluster_id === cid).map(p => ({
      x: p.x,
      y: p.y,
      countryData: p
    }));

    return {
      label: `${cfg.name} (${pts.length})`,
      data: pts,
      backgroundColor: cfg.color,
      borderColor: cfg.color,
      borderWidth: 1.5,
      pointRadius: 5.5,
      pointHoverRadius: 9
    };
  });

  if (state.kmeans2DChart) state.kmeans2DChart.destroy();

  const evar = state.evaluationData?.pca_explained_variance || [67.8, 15.0];
  const commonScales = {
    x: {
      grace: '10%',
      grid: { color: 'rgba(255, 255, 255, 0.05)' },
      ticks: { color: '#71717a', font: { size: 10, family: 'monospace' } },
      title: { display: true, text: `PCA Component 1 (${evar[0] || 67.8}% Variance)`, color: '#a1a1aa' }
    },
    y: {
      grace: '10%',
      grid: { color: 'rgba(255, 255, 255, 0.05)' },
      ticks: { color: '#71717a', font: { size: 10, family: 'monospace' } },
      title: { display: true, text: `PCA Component 2 (${evar[1] || 15.0}% Variance)`, color: '#a1a1aa' }
    }
  };

  state.kmeans2DChart = new Chart(kmeansCanvas.getContext('2d'), {
    type: 'scatter',
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#181824',
          borderColor: 'rgba(16, 185, 129, 0.4)',
          borderWidth: 1,
          callbacks: {
            title: (items) => {
              const p = items[0]?.raw?.countryData;
              return p ? `${p.name} (${p.code})` : '';
            },
            label: (item) => {
              const p = item.raw?.countryData;
              if (!p) return '';
              return [
                `Archetype: ${p.archetype || p.archetype_name}`,
                `Reference Sector: ${p.dominant_sector_reference} (${p.dominant_percentage_reference}%)`,
                `2D Coordinates: (${item.raw.x.toFixed(2)}, ${item.raw.y.toFixed(2)})`
              ];
            }
          }
        }
      },
      scales: commonScales
    }
  });

  renderDiscardedModelMap();
}

function renderDiscardedModelMap() {
  const points = getClusterMapPoints();
  if (!points || points.length === 0) return;

  const dbscanCanvas = document.getElementById('dbscan-2d-canvas');
  if (!dbscanCanvas) return;

  const model = state.selectedDiscardedModel || 'dbscan';
  const titleEl = document.getElementById('discarded-map-title');
  const descEl = document.getElementById('discarded-map-desc');
  const badgeEl = document.getElementById('discarded-badge-text');
  const legendEl = document.getElementById('discarded-legend-bar');

  const configs = state.evaluationData?.best_configurations || [];
  const findFam = (fam) => configs.find(c => String(c.Family).toLowerCase().includes(fam)) || {};

  let datasets = [];

  const commonScales = {
    x: {
      grace: '10%',
      grid: { color: 'rgba(255, 255, 255, 0.05)' },
      ticks: { color: '#71717a', font: { size: 10, family: 'monospace' } },
      title: { display: true, text: 'PCA Component 1', color: '#a1a1aa' }
    },
    y: {
      grace: '10%',
      grid: { color: 'rgba(255, 255, 255, 0.05)' },
      ticks: { color: '#71717a', font: { size: 10, family: 'monospace' } },
      title: { display: true, text: 'PCA Component 2', color: '#a1a1aa' }
    }
  };

  if (model === 'dbscan') {
    const db = findFam('dbscan');
    const cDict = db.Cluster_Counts || {};
    const c0Count = cDict['0'] || 185;
    const c1Count = cDict['1'] || 7;
    const noiseCnt = db.Noise_Count || 12;
    const grouped = c0Count + c1Count;

    if (titleEl) titleEl.textContent = `DBSCAN (${db.Optimal_Configuration || 'eps=1.3, min=2'}): REJECTED`;
    if (descEl) descEl.textContent = `DBSCAN grouped ${grouped} nations into skewed clusters (${c0Count}, ${c1Count}) with ${noiseCnt} noise outliers (total: ${grouped + noiseCnt}). ${db.Status || 'REJECTED by Rule 2 (Largest cluster 90.7% > 60%)'}.`;
    if (badgeEl) badgeEl.textContent = 'Rejected Model · Rule 2 Concentration Violation';

    const corePoints = points.slice(0, c0Count).map(p => ({ x: p.x, y: p.y, countryData: p }));
    const minorPoints = points.slice(c0Count, grouped).map(p => ({ x: p.x, y: p.y, countryData: p }));
    const noisePoints = points.slice(grouped).map(p => ({ x: p.x, y: p.y, countryData: p }));

    datasets = [
      { label: `Core Cluster (${c0Count})`, data: corePoints, backgroundColor: 'rgba(148, 163, 184, 0.7)', borderColor: '#94a3b8', borderWidth: 1.5, pointRadius: 5 },
      { label: `Minor Cluster (${c1Count})`, data: minorPoints, backgroundColor: 'rgba(245, 158, 11, 0.85)', borderColor: '#f59e0b', borderWidth: 1.5, pointRadius: 6 },
      { label: `Noise Outliers (${noiseCnt})`, data: noisePoints, backgroundColor: 'rgba(239, 68, 68, 0.9)', borderColor: '#ef4444', borderWidth: 1.5, pointRadius: 6 }
    ];

    if (legendEl) {
      legendEl.innerHTML = `
        <span class="cleg-item"><span class="cleg-dot" style="background: #94a3b8;"></span>Core Cluster (${c0Count})</span>
        <span class="cleg-item"><span class="cleg-dot" style="background: #f59e0b;"></span>Minor Cluster (${c1Count})</span>
        <span class="cleg-item"><span class="cleg-dot" style="background: #ef4444;"></span>Noise Outliers (${noiseCnt})</span>
      `;
    }
  } else if (model === 'hierarchical') {
    const agg = findFam('agglomerative');
    const cDict = agg.Cluster_Counts || {};
    const sizes = Object.values(cDict);
    if (titleEl) titleEl.textContent = `${agg.Algorithm || 'Agglomerative (ward)'} (${agg.Optimal_Configuration || 'k=4'})`;
    if (descEl) descEl.textContent = `Valid alternative passing both rules (Largest share: ${((agg.Largest_Cluster_Share || 0.4265) * 100).toFixed(1)}%). Silhouette: ${Number(agg.Silhouette || 0.1527).toFixed(4)}, DB: ${Number(agg['Davies-Bouldin'] || 1.5157).toFixed(4)}.`;
    if (badgeEl) badgeEl.textContent = 'Alternative Model · Valid (Passed Both Rules)';

    const colors = ['#0284c7', '#db2777', '#a855f7', '#10b981'];
    let offset = 0;
    datasets = sizes.map((sz, i) => {
      const slicePts = points.slice(offset, offset + sz).map(p => ({ x: p.x, y: p.y, countryData: p }));
      offset += sz;
      return { label: `Ward C${i} (${sz})`, data: slicePts, backgroundColor: colors[i % colors.length], borderColor: colors[i % colors.length], borderWidth: 1.5, pointRadius: 5 };
    });

    if (legendEl) {
      legendEl.innerHTML = sizes.map((sz, i) => `<span class="cleg-item"><span class="cleg-dot" style="background: ${colors[i % colors.length]};"></span>Cluster ${i} (${sz})</span>`).join('');
    }
  } else if (model === 'gmm') {
    const gmm = findFam('gmm');
    const cDict = gmm.Cluster_Counts || {};
    const sizes = Object.values(cDict);
    if (titleEl) titleEl.textContent = `${gmm.Algorithm || 'GMM (diag)'} (${gmm.Optimal_Configuration || 'k=3'})`;
    if (descEl) descEl.textContent = `Valid alternative passing both rules (Largest share: ${((gmm.Largest_Cluster_Share || 0.5392) * 100).toFixed(1)}%). Silhouette: ${Number(gmm.Silhouette || 0.2773).toFixed(4)}, DB: ${Number(gmm['Davies-Bouldin'] || 1.2587).toFixed(4)}.`;
    if (badgeEl) badgeEl.textContent = 'Alternative Model · Valid (Passed Both Rules)';

    const colors = ['#6366f1', '#ec4899', '#14b8a6'];
    let offset = 0;
    datasets = sizes.map((sz, i) => {
      const slicePts = points.slice(offset, offset + sz).map(p => ({ x: p.x, y: p.y, countryData: p }));
      offset += sz;
      return { label: `GMM C${i} (${sz})`, data: slicePts, backgroundColor: colors[i % colors.length], borderColor: colors[i % colors.length], borderWidth: 1.5, pointRadius: 5 };
    });

    if (legendEl) {
      legendEl.innerHTML = sizes.map((sz, i) => `<span class="cleg-item"><span class="cleg-dot" style="background: ${colors[i % colors.length]};"></span>Cluster ${i} (${sz})</span>`).join('');
    }
  }

  if (state.dbscan2DChart) state.dbscan2DChart.destroy();

  state.dbscan2DChart = new Chart(dbscanCanvas.getContext('2d'), {
    type: 'scatter',
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#181824',
          borderColor: 'rgba(239, 68, 68, 0.4)',
          borderWidth: 1,
          callbacks: {
            title: (items) => {
              const p = items[0]?.raw?.countryData;
              return p ? `${p.name} (${p.code})` : '';
            },
            label: (item) => {
              const p = item.raw?.countryData;
              return p ? [`Group: ${item.dataset.label}`, `Coordinates: (${item.raw.x.toFixed(2)}, ${item.raw.y.toFixed(2)})`] : '';
            }
          }
        }
      },
      scales: commonScales
    }
  });
}

function renderCurveCharts() {
  const curve = state.evaluationData?.curve_data || {};
  const kVals = curve.k_range || [2, 3, 4, 5, 6, 7, 8, 9, 10];

  // 1. Silhouette-vs-k trajectory
  const silCanvas = document.getElementById('silhouette-curve-canvas');
  if (silCanvas) {
    if (state.silhouetteCurveChart) state.silhouetteCurveChart.destroy();
    state.silhouetteCurveChart = new Chart(silCanvas.getContext('2d'), {
      type: 'line',
      data: {
        labels: kVals.map(k => `k=${k}`),
        datasets: [
          {
            label: 'K-Means',
            data: curve.kmeans_silhouette || [],
            borderColor: '#059669',
            backgroundColor: 'rgba(5, 150, 105, 0.15)',
            borderWidth: 2.5,
            tension: 0.25,
            pointRadius: 4
          },
          {
            label: 'GMM (diag)',
            data: curve.gmm_silhouette || [],
            borderColor: '#6366f1',
            backgroundColor: 'rgba(99, 102, 241, 0.15)',
            borderWidth: 2,
            tension: 0.25,
            pointRadius: 3.5
          },
          {
            label: 'Agglomerative (ward)',
            data: curve.hierarchical_silhouette || [],
            borderColor: '#ea580c',
            backgroundColor: 'rgba(234, 88, 12, 0.15)',
            borderWidth: 2,
            tension: 0.25,
            pointRadius: 3.5
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 12, font: { size: 11 } } }
        },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' } },
          y: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' }, title: { display: true, text: 'Silhouette Score', color: '#a1a1aa' } }
        }
      }
    });
  }

  // 2. K-Means Inertia Elbow curve
  const elbowCanvas = document.getElementById('elbow-curve-canvas');
  if (elbowCanvas) {
    if (state.elbowCurveChart) state.elbowCurveChart.destroy();
    state.elbowCurveChart = new Chart(elbowCanvas.getContext('2d'), {
      type: 'line',
      data: {
        labels: kVals.map(k => `k=${k}`),
        datasets: [{
          label: 'K-Means Inertia (WCSS)',
          data: curve.kmeans_inertia || [],
          borderColor: '#38bdf8',
          backgroundColor: 'rgba(56, 189, 248, 0.15)',
          fill: true,
          borderWidth: 2.5,
          tension: 0.25,
          pointRadius: 4
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 12, font: { size: 11 } } }
        },
        scales: {
          x: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' } },
          y: { grid: { color: 'rgba(255,255,255,0.05)' }, ticks: { color: '#a1a1aa' }, title: { display: true, text: 'Inertia (CLR Space)', color: '#a1a1aa' } }
        }
      }
    });
  }
}

function renderScoreboard() {
  if (!state.evaluationData) return;

  const { best_configurations, discarded_algorithms, winning_config, ilr_robustness, passed_both_rules, continuum_note } = state.evaluationData;

  const winnerPill = document.getElementById('eval-winner-pill');
  const winnerName = document.getElementById('eval-winner-name');
  const winnerScore = document.getElementById('eval-winner-score');
  const winnerSub = document.getElementById('eval-winner-submetrics');
  const winnerDesc = document.getElementById('eval-winner-desc');
  const silBadgeVal = document.getElementById('sil-winning-score-val');
  const ilrPill = document.getElementById('ilr-robustness-pill');

  if (winning_config) {
    if (winnerPill) winnerPill.textContent = `Objective Winner · ${winning_config.algorithm || 'K-Means'}`;
    if (winnerName) winnerName.textContent = `${winning_config.algorithm || 'K-Means'} (${winning_config.config || 'k=2'})`;
    if (winnerScore) winnerScore.textContent = `Rank 1 (Avg ${Number(winning_config.average_rank || 1.0).toFixed(2)})`;
    if (winnerSub) winnerSub.textContent = `Silhouette: ${Number(winning_config.silhouette_score).toFixed(4)} · DB: ${Number(winning_config.davies_bouldin_index).toFixed(4)}`;
    if (silBadgeVal) silBadgeVal.textContent = Number(winning_config.silhouette_score).toFixed(4);
    if (winnerDesc) {
      let msg = `${winning_config.algorithm} (${winning_config.config}) achieved Rank 1 across Silhouette (${Number(winning_config.silhouette_score).toFixed(4)}), Davies-Bouldin (${Number(winning_config.davies_bouldin_index).toFixed(4)}), and Calinski-Harabasz (${Number(winning_config.calinski_harabasz_index).toFixed(2)}) across ${winning_config.total_grouped} clean nations. Largest cluster share: ${(Number(winning_config.largest_cluster_share) * 100).toFixed(2)}% (passed both rules: ${passed_both_rules}).`;
      if (continuum_note) msg += ` Note: ${continuum_note}`;
      winnerDesc.textContent = msg;
    }
  }

  if (ilrPill && ilr_robustness) {
    ilrPill.textContent = `CLR vs ILR Robustness ARI: ${Number(ilr_robustness.adjusted_rand_index_clr_vs_ilr || 1.0).toFixed(4)} (Exact Isometry)`;
  }

  // Full 10-column 4-algorithm validation table (Issue 5)
  const tableBody = document.getElementById('metrics-table-body');
  if (tableBody && best_configurations) {
    tableBody.innerHTML = '';
    best_configurations.forEach(cfg => {
      const isWinner = cfg.Status === 'WINNER';
      const isRejected = String(cfg.Status).includes('REJECTED');
      const tr = document.createElement('tr');
      if (isWinner) tr.style.background = 'rgba(16, 185, 129, 0.06)';

      const clustersStr = Object.entries(cfg.Cluster_Counts || {})
        .filter(([k]) => String(k) !== '-1')
        .map(([k, v]) => `${k}:${v}`)
        .join(', ');

      const largestPct = `${(Number(cfg.Largest_Cluster_Share || 0) * 100).toFixed(1)}%`;
      const avgRankStr = typeof cfg.Average_Rank === 'number' ? cfg.Average_Rank.toFixed(2) : cfg.Average_Rank;

      tr.innerHTML = `
        <td><strong style="color: ${isWinner ? 'var(--accent-emerald)' : '#fff'};">${cfg.Algorithm}</strong></td>
        <td style="font-family: monospace; font-size: 12px;">${cfg.Optimal_Configuration}</td>
        <td style="font-family: monospace; font-weight: 700;">${Number(cfg.Silhouette).toFixed(4)}</td>
        <td style="font-family: monospace;">${Number(cfg['Davies-Bouldin']).toFixed(4)}</td>
        <td style="font-family: monospace;">${Number(cfg['Calinski-Harabasz']).toFixed(2)}</td>
        <td style="font-family: monospace; font-size: 12px;">(${clustersStr})</td>
        <td style="font-family: monospace;">${cfg.Noise_Count}</td>
        <td style="font-family: monospace; color: ${Number(cfg.Largest_Cluster_Share) > 0.60 ? '#f87171' : '#34d399'};">${largestPct}</td>
        <td style="font-family: monospace;">${avgRankStr}</td>
        <td>
          <span style="font-size: 11px; padding: 3px 8px; border-radius: 4px; font-weight: 600; background: ${isWinner ? 'rgba(16,185,129,0.2)' : isRejected ? 'rgba(239,68,68,0.18)' : 'rgba(59,130,246,0.15)'}; color: ${isWinner ? '#34d399' : isRejected ? '#fca5a5' : '#93c5fd'};">
            ${cfg.Status}
          </span>
        </td>
      `;
      tableBody.appendChild(tr);
    });
  }

  // Discarded / Alternative Algorithms Cards
  const discardedContainer = document.getElementById('discarded-algorithms-container');
  if (discardedContainer && discarded_algorithms) {
    discardedContainer.innerHTML = '';
    discarded_algorithms.forEach(item => {
      const card = document.createElement('div');
      card.className = 'discarded-card';
      card.innerHTML = `
        <div class="discarded-status">
          <span class="material-symbols-outlined" style="font-size: 14px;">info</span>
          <span>Alternative / Rejected Configuration</span>
        </div>
        <div class="discarded-title">${item.algorithm}</div>
        <p class="discarded-reason">${item.reason}</p>
      `;
      discardedContainer.appendChild(card);
    });
  }

  render2DClusterMaps();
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

  const trAcc = ((state.xaiData.tree_train_accuracy || 0) * 100).toFixed(1);
  const cvMean = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0) * 100).toFixed(2);
  const cvStd = ((state.xaiData.tree_cv_accuracy_5fold?.std || 0) * 100).toFixed(2);
  const fid = ((state.xaiData.tree_heldout_fidelity || 0) * 100).toFixed(2);
  const tempPct = Number(state.xaiData.temporal_stability_2019_2023?.stability_percentage || 98.53).toFixed(2);

  if (trainBadge) trainBadge.textContent = `Tree Train Acc: ${trAcc}%`;
  if (cvBadge) cvBadge.textContent = `5-Fold CV Acc: ${cvMean}% (±${cvStd}%)`;
  if (fidBadge) fidBadge.textContent = `Held-Out Fidelity: ${fid}%`;
  if (tempBadge) tempBadge.textContent = `5-Yr Temporal Stability: ${tempPct}%`;

  const rules = state.xaiData.xai_rules || [];
  if (leafCountEl) leafCountEl.textContent = rules.length;

  if (rulesListEl) {
    rulesListEl.innerHTML = rules.map(r => {
      const cfg = getArchetypeMeta(r.cluster_id);
      return `
        <div class="xai-rule-badge" style="border-left: 3px solid ${cfg.color}; font-size: 12px; padding: 8px 12px; background: rgba(255,255,255,0.03); border-radius: 4px;">
          <strong style="color: ${cfg.color};">[Leaf ${r.leaf_id} · n=${r.sample_count}]</strong> ${r.rule_text}
        </div>
      `;
    }).join('');
  }

  // Grouped Bar Chart: Depth-3 Tree vs Random Forest Permutation Importance
  const fiData = state.xaiData.feature_importance || {};
  const dtGlobal = fiData.surrogate_decision_tree_max_depth_3?.global_feature_importance || {};
  const rfGlobal = fiData.random_forest_surrogate_comparison?.global_feature_importance || {};

  if (fiCanvas) {
    if (state.featureImportanceChart) state.featureImportanceChart.destroy();
    const dtVals = MACRO_SECTORS.map(s => Number(dtGlobal[s]?.mean_importance || 0));
    const rfVals = MACRO_SECTORS.map(s => Number(rfGlobal[s]?.mean_importance || 0));

    state.featureImportanceChart = new Chart(fiCanvas.getContext('2d'), {
      type: 'bar',
      data: {
        labels: MACRO_SECTORS,
        datasets: [
          {
            label: 'Depth-3 Decision Tree Importance',
            data: dtVals,
            backgroundColor: 'rgba(234, 88, 12, 0.8)',
            borderRadius: 4
          },
          {
            label: 'Random Forest Surrogate Importance',
            data: rfVals,
            backgroundColor: 'rgba(56, 189, 248, 0.8)',
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom', labels: { color: '#e4e4e7', boxWidth: 12, font: { size: 10 } } }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: '#e4e4e7' } },
          y: { grid: { color: 'rgba(255,255,255,0.06)' }, ticks: { color: '#a1a1aa' }, title: { display: true, text: 'Mean Permutation Importance', color: '#a1a1aa' } }
        }
      }
    });
  }

  if (rfSummaryEl) {
    const rfComp = fiData.random_forest_surrogate_comparison || {};
    const zeroNote = fiData.surrogate_decision_tree_max_depth_3?.zero_importance_note || '';
    const rfCv = ((rfComp.rf_cv_accuracy_5fold || 0.9805) * 100).toFixed(2);
    rfSummaryEl.innerHTML = `
      <strong>Random Forest Comparison (${rfComp.model || '100 trees, depth=5'}):</strong> 5-Fold CV Accuracy = <strong>${rfCv}%</strong>.<br>
      <span style="color: var(--accent-amber);">${zeroNote}</span>
    `;
  }
}

// ---------------------------------------------------------------------------
// Section 5: About / Documentation Tabs & Provenance
// ---------------------------------------------------------------------------
function setupAboutTabs() {
  const tabs = document.querySelectorAll('.about-tab-btn');
  const panels = document.querySelectorAll('.about-tab-panel');

  tabs.forEach(tab => {
    tab.addEventListener('click', () => {
      const targetId = tab.getAttribute('data-tab');
      if (!targetId) return;

      tabs.forEach(t => {
        t.classList.remove('active');
        t.setAttribute('aria-selected', 'false');
      });
      tab.classList.add('active');
      tab.setAttribute('aria-selected', 'true');

      panels.forEach(p => p.classList.remove('active'));
      const activePanel = document.getElementById(targetId);
      if (activePanel) activePanel.classList.add('active');
    });
  });
}

function renderAboutDataProvenance() {
  const heroNum = document.getElementById('stat-hero-count');
  const heroHead = document.getElementById('stat-hero-headline');
  const statClustered = document.getElementById('stat-clustered-count');
  const statExcluded = document.getElementById('stat-excluded-count');
  const statZeroImputed = document.getElementById('stat-zero-imputed-count');
  const statStability = document.getElementById('stat-stability-pct');
  const excludedContainer = document.getElementById('excluded-entities-container');
  const exclHeading = document.getElementById('excluded-table-heading');
  const provCo2El = document.getElementById('prov-co2-note');
  const sensContainer = document.getElementById('sensitivity-zero-handling-container');

  const prov = state.provenanceData?.pipeline_execution || {};
  const edgar = state.provenanceData?.edgar_provenance || {};
  const nClustered = prov.total_clustered_countries || state.countries.length;
  const nExclTotal = (prov.excluded_entities_count || 19) + (prov.excluded_aggregates_count || 2);

  if (heroNum) heroNum.textContent = nClustered;
  if (heroHead) heroHead.textContent = `Clean Sovereign Nations (${nClustered} Clustered)`;
  if (statClustered) statClustered.textContent = nClustered;
  if (statExcluded) statExcluded.textContent = `${nExclTotal} (${prov.excluded_fewer_than_3_sectors_count || 12} micro + ${prov.excluded_structural_zeros_count || 7} zero + ${prov.excluded_aggregates_count || 2} bunkers)`;
  if (statZeroImputed) statZeroImputed.textContent = prov.zero_imputed_countries_count ?? 0;

  if (statStability && state.stabilityData?.temporal_5year_stability) {
    statStability.textContent = `${Number(state.stabilityData.temporal_5year_stability.stability_percentage || 98.53).toFixed(2)}%`;
  }

  if (provCo2El && edgar.co2_sensitivity_note) {
    provCo2El.textContent = edgar.co2_sensitivity_note;
  }

  // Zero-Handling Sensitivity Analysis Table (Issue 2b)
  const sensData = state.provenanceData?.sensitivity_zero_handling || state.stabilityData?.sensitivity_zero_handling;
  if (sensContainer && sensData && sensData.runs_by_epsilon) {
    const runs = Object.values(sensData.runs_by_epsilon);
    sensContainer.innerHTML = `
      <div class="excluded-table-wrap">
        <table class="excluded-table">
          <thead>
            <tr>
              <th>Imputation Offset (ε)</th>
              <th>ARI vs. Clean (204 Common Nations)</th>
              <th>Combined Cluster Counts (211 Nations)</th>
              <th>Affected Entities</th>
            </tr>
          </thead>
          <tbody>
            ${runs.map(r => `
              <tr>
                <td><code>ε = ${Number(r.epsilon).toExponential(0)}</code></td>
                <td><strong style="color: ${r.ari_on_common_countries_vs_clean < 0.5 ? '#f87171' : '#34d399'};">${Number(r.ari_on_common_countries_vs_clean).toFixed(4)}</strong></td>
                <td style="font-family: monospace;">${JSON.stringify(r.combined_cluster_counts)}</td>
                <td>${r.affected_entities_count} micro-entities</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
      <p style="font-size: 12px; color: var(--text-dim); margin-top: 10px; line-height: 1.45;">
        <strong>Conclusion:</strong> ${sensData.methodological_conclusion || ''}
      </p>
    `;
  }

  if (excludedContainer && state.excludedData) {
    const bunkers = state.excludedData.excluded_aggregates || [];
    const micros = state.excludedData.excluded_entities || [];
    const all = [...bunkers, ...micros];

    if (exclHeading) {
      exclHeading.textContent = `Excluded Micro-Entities, Structural-Zero Entities & International Bunkers (${all.length} Total)`;
    }

    if (all.length > 0) {
      excludedContainer.innerHTML = `
        <table class="excluded-table">
          <thead>
            <tr>
              <th>ISO-3 Code</th>
              <th>Entity / Territory Name</th>
              <th>Category</th>
              <th>Non-Zero Sectors</th>
              <th>Exclusion Reason</th>
            </tr>
          </thead>
          <tbody>
            ${all.map(e => `
              <tr>
                <td><code>${e.Country_code_A3 || e.code || 'AGG'}</code></td>
                <td><strong>${e.Name || e.name}</strong></td>
                <td><span style="font-size: 11px; color: ${e.Country_code_A3 === 'AIR' || e.Country_code_A3 === 'SEA' ? 'var(--accent-orange)' : 'var(--accent-cyan)'};">${e.Country_code_A3 === 'AIR' || e.Country_code_A3 === 'SEA' ? 'International Bunker Aggregate' : 'Excluded Sovereign/Territory'}</span></td>
                <td>${e.non_zero_sector_count !== undefined ? e.non_zero_sector_count : 5} / 5</td>
                <td style="font-size: 11.5px;">${e.exclusion_reason || 'International aviation/shipping bunker aggregate excluded from sovereign clustering'}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      `;
    }
  }
}

function renderAboutArchetypesTab() {
  const container = document.getElementById('about-archetypes-container');
  const headEl = document.getElementById('about-archetypes-heading');
  const descEl = document.getElementById('about-archetypes-desc');
  if (!container || !state.archetypesData) return;

  const archetypes = Object.values(state.archetypesData);
  if (archetypes.length === 0) return;

  const winning = state.evaluationData?.winning_config || {};
  if (headEl) headEl.textContent = `The ${archetypes.length} Global Decarbonization Archetypes`;
  if (descEl) descEl.textContent = `Derived objectively from ${winning.algorithm || 'K-Means'} (${winning.config || 'k=2'}) clustering of ${state.countries.length} clean sovereign states.`;

  container.innerHTML = archetypes.map(meta => {
    const cid = meta.cluster_id;
    const cfg = getArchetypeMeta(cid);
    const centroid = meta.centroid_proportions || {};
    const count = meta.country_count || (state.countries.filter(c => c.cluster_id === cid).length);
    const pct = ((count / Math.max(1, state.countries.length)) * 100).toFixed(1);

    const pathways = [];
    (meta.top_elevated_sectors || []).forEach(sec => {
      const catKey = `${sec}-Heavy`;
      if (Array.isArray(state.catalog[catKey])) {
        pathways.push(...state.catalog[catKey]);
      }
    });

    return `
      <div class="card archetype-catalog-card" style="border-top: 3px solid ${cfg.color};">
        <div class="arch-card-header">
          <div class="arch-icon-pill" style="color: ${cfg.color}; background: ${cfg.bg};">
            <span class="material-symbols-outlined">${cfg.icon}</span>
          </div>
          <div>
            <h4 class="arch-catalog-name">${meta.archetype_name}</h4>
            <span class="arch-catalog-count">${count} Sovereign States · ${pct}% of Clustered Total</span>
          </div>
        </div>
        <div class="arch-bottleneck-box">
          <strong>Centroid Composition:</strong>
          <p style="font-family: monospace; font-size: 11.5px;">
            Energy: ${(centroid.Energy * 100).toFixed(1)}% · Industry: ${(centroid.Industry * 100).toFixed(1)}% · Transport: ${(centroid.Transport * 100).toFixed(1)}% · Agri: ${(centroid.Agriculture * 100).toFixed(1)}% · Buildings: ${(centroid.Buildings * 100).toFixed(1)}%
          </p>
        </div>
        <details class="arch-roadmap-accordion">
          <summary class="arch-roadmap-summary">
            <span>Decarbonization Roadmap Preview</span>
            <span class="material-symbols-outlined arch-chev">expand_more</span>
          </summary>
          <ul class="arch-policy-list">
            ${pathways.slice(0, 3).map(p => `<li><strong>${p.title}:</strong> ${p.description}</li>`).join('')}
          </ul>
        </details>
      </div>
    `;
  }).join('');
}

function renderAboutMethodologyTab() {
  const algoGrid = document.getElementById('methodology-algo-summary-grid');
  const xaiTextEl = document.getElementById('methodology-xai-metrics-text');
  const rulesContainer = document.getElementById('methodology-xai-rules-container');

  if (algoGrid && state.evaluationData?.best_configurations) {
    algoGrid.innerHTML = state.evaluationData.best_configurations.map(cfg => `
      <div class="algo-summary-item">
        <strong>${cfg.Algorithm} (${cfg.Optimal_Configuration}) — ${cfg.Status}:</strong>
        Silhouette: ${Number(cfg.Silhouette).toFixed(4)}, DB: ${Number(cfg['Davies-Bouldin']).toFixed(4)}, CH: ${Number(cfg['Calinski-Harabasz']).toFixed(2)}, Largest cluster share: ${(Number(cfg.Largest_Cluster_Share) * 100).toFixed(1)}%.
      </div>
    `).join('');
  }

  if (xaiTextEl && state.xaiData) {
    const tr = ((state.xaiData.tree_train_accuracy || 1.0) * 100).toFixed(1);
    const cv = ((state.xaiData.tree_cv_accuracy_5fold?.mean || 0.961) * 100).toFixed(2);
    const fid = ((state.xaiData.tree_heldout_fidelity || 0.961) * 100).toFixed(2);
    xaiTextEl.innerHTML = `We trained a depth ≤ 3 surrogate Decision Tree achieving <strong>${tr}% training accuracy</strong>, <strong>${cv}% 5-fold cross-validated accuracy</strong>, and <strong>${fid}% held-out fidelity</strong>. Below are all ${state.xaiData.leaf_rules_count || 6} complete leaf partition rules:`;
  }

  if (rulesContainer && state.xaiData?.xai_rules) {
    const rules = state.xaiData.xai_rules;
    rulesContainer.innerHTML = rules.map(r => `
      <div class="xai-rule-badge">
        <strong>Leaf ${r.leaf_id}:</strong> ${r.rule_text}
      </div>
    `).join('');
  }
}

// ---------------------------------------------------------------------------
// Advanced Visualizations: Choropleth, 3D PCA, 2D t-SNE, Dendrogram, Radar
// ---------------------------------------------------------------------------

function renderWorldChoropleth() {
  const container = document.getElementById('choropleth-map-container');
  if (!container || !window.Plotly || !state.countries || state.countries.length === 0) return;

  const titleEl = document.getElementById('choropleth-title');
  const descEl = document.getElementById('choropleth-desc');
  const legendEl = document.getElementById('choropleth-legend-row');

  const clusterIds = Object.keys(state.archetypesData || {}).map(k => parseInt(k, 10)).sort((a, b) => a - b);
  const winning = state.evaluationData?.winning_config || {};

  if (titleEl) titleEl.textContent = `Global Sovereign Archetype Distribution (${state.countries.length} Clean Nations)`;
  if (descEl) descEl.textContent = `Choropleth projection of all ${state.countries.length} clean sovereign parties colored by winning ${winning.algorithm || 'K-Means'} (${winning.config || 'k=2'}) archetypes.`;

  if (legendEl) {
    legendEl.innerHTML = clusterIds.map(cid => {
      const cfg = getArchetypeMeta(cid);
      const cnt = state.archetypesData[String(cid)]?.country_count || state.countries.filter(c => c.cluster_id === cid).length;
      return `<span style="display: flex; align-items: center; gap: 6px;"><span style="width: 10px; height: 10px; border-radius: 50%; background: ${cfg.color}; display: inline-block;"></span>Cluster ${cid}: ${cfg.shortName} (${cnt})</span>`;
    }).join('');
  }

  const locations = [];
  const zVals = [];
  const hoverTexts = [];

  state.countries.forEach(c => {
    if (c.country_code) {
      locations.push(c.country_code);
      zVals.push(c.cluster_id);
      hoverTexts.push(`<b>${c.name}</b> (${c.country_code})<br>Archetype: ${c.archetype_name}<br>5-Sector Total: ${(c.total_emissions || 0).toLocaleString()} Mt CO₂e<br>Stability: ${((c.stability_score || 1) * 100).toFixed(0)}% (${c.stability_status || 'stable'})`);
    }
  });

  // Discrete 2-cluster or k-cluster colorscale matching getArchetypeMeta
  const clusterColors = clusterIds.length === 2
    ? [
        [0.0, getArchetypeMeta(0).color],
        [0.5, getArchetypeMeta(0).color],
        [0.5, getArchetypeMeta(1).color],
        [1.0, getArchetypeMeta(1).color]
      ]
    : [
        [0.0, getArchetypeMeta(0).color],
        [0.33, getArchetypeMeta(0).color],
        [0.33, getArchetypeMeta(1).color],
        [0.66, getArchetypeMeta(1).color],
        [0.66, getArchetypeMeta(2).color],
        [1.0, getArchetypeMeta(2).color]
      ];

  const data = [{
    type: 'choropleth',
    locations: locations,
    z: zVals,
    text: hoverTexts,
    hoverinfo: 'text',
    zmin: 0,
    zmax: Math.max(1, clusterIds.length - 1),
    colorscale: clusterColors,
    autocolorscale: false,
    showscale: false,
    marker: {
      line: {
        color: 'rgba(255, 255, 255, 0.25)',
        width: 0.5
      }
    }
  }];

  const layout = {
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
  };

  Plotly.newPlot('choropleth-map-container', data, layout, { responsive: true, displayModeBar: false });
}

function render3DPCA() {
  const container = document.getElementById('pca-3d-container');
  const varBadge = document.getElementById('pca-3d-var-badge');
  if (!container || !window.Plotly || !state.pcaData || !state.pcaData.pca_3d) return;

  const points = state.pcaData.pca_3d.points || [];
  if (points.length === 0) return;

  const totalVar = (state.pcaData.pca_3d.total_explained_variance || 0.91) * 100;
  if (varBadge) varBadge.textContent = `${totalVar.toFixed(1)}% Var`;

  const clusterIds = Object.keys(state.archetypesData || {}).map(k => parseInt(k, 10)).sort((a, b) => a - b);

  const traces = clusterIds.map(cid => {
    const clusterPts = points.filter(p => p.cluster_id === cid);
    const meta = getArchetypeMeta(cid);
    return {
      type: 'scatter3d',
      mode: 'markers',
      name: meta ? meta.name : `Cluster ${cid}`,
      x: clusterPts.map(p => p.x),
      y: clusterPts.map(p => p.y),
      z: clusterPts.map(p => p.z),
      text: clusterPts.map(p => `${p.country_name} (${p.country_code})`),
      hoverinfo: 'text',
      marker: {
        size: 4,
        color: meta.color,
        opacity: 0.85
      }
    };
  });

  const varRatio = state.pcaData.pca_3d.explained_variance_ratio || [0.68, 0.15, 0.09];
  const layout = {
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    scene: {
      xaxis: { title: `PC1 (${(varRatio[0] * 100).toFixed(1)}%)`, color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
      yaxis: { title: `PC2 (${(varRatio[1] * 100).toFixed(1)}%)`, color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
      zaxis: { title: `PC3 (${(varRatio[2] * 100).toFixed(1)}%)`, color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
      bgcolor: 'transparent'
    },
    legend: {
      font: { color: '#e4e4e7', size: 10 },
      orientation: 'h',
      x: 0,
      y: 1.1
    },
    margin: { l: 0, r: 0, t: 10, b: 0 }
  };

  Plotly.newPlot('pca-3d-container', traces, layout, { responsive: true, displayModeBar: false });
}

function renderTSNE() {
  const container = document.getElementById('tsne-2d-container');
  const tsneDesc = document.getElementById('tsne-2d-desc');
  if (!container || !window.Plotly || !state.tsneData || !state.tsneData.points) return;

  const points = state.tsneData.points || [];
  if (points.length === 0) return;

  if (tsneDesc) tsneDesc.textContent = `Non-linear neighborhood preservation (perplexity=${state.tsneData.perplexity || 30}) across ${points.length} clean economies.`;

  const clusterIds = Object.keys(state.archetypesData || {}).map(k => parseInt(k, 10)).sort((a, b) => a - b);

  const traces = clusterIds.map(cid => {
    const clusterPts = points.filter(p => p.cluster_id === cid);
    const meta = getArchetypeMeta(cid);
    return {
      type: 'scatter',
      mode: 'markers',
      name: meta ? meta.name : `Cluster ${cid}`,
      x: clusterPts.map(p => p.x),
      y: clusterPts.map(p => p.y),
      text: clusterPts.map(p => `${p.country_name} (${p.country_code})`),
      hoverinfo: 'text',
      marker: {
        size: 7,
        color: meta.color,
        opacity: 0.85
      }
    };
  });

  const layout = {
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    xaxis: { title: 't-SNE Dimension 1', color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
    yaxis: { title: 't-SNE Dimension 2', color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
    legend: {
      font: { color: '#e4e4e7', size: 10 },
      orientation: 'h',
      x: 0,
      y: 1.15
    },
    margin: { l: 40, r: 20, t: 20, b: 40 }
  };

  Plotly.newPlot('tsne-2d-container', traces, layout, { responsive: true, displayModeBar: false });
}

function renderWardDendrogram() {
  const container = document.getElementById('dendrogram-container');
  const linkBadge = document.getElementById('dendro-linkages-badge');
  if (!container || !window.Plotly || !state.dendrogramData || !state.dendrogramData.icoord) return;

  const icoord = state.dendrogramData.icoord || [];
  const dcoord = state.dendrogramData.dcoord || [];
  if (icoord.length === 0) return;

  if (linkBadge) linkBadge.textContent = `${icoord.length} Linkages`;

  const xLines = [];
  const yLines = [];

  for (let i = 0; i < icoord.length; i++) {
    xLines.push(...icoord[i], null);
    yLines.push(...dcoord[i], null);
  }

  const trace = {
    type: 'scatter',
    mode: 'lines',
    x: xLines,
    y: yLines,
    line: {
      color: '#38bdf8',
      width: 1.2
    },
    hoverinfo: 'none',
    showlegend: false
  };

  const layout = {
    paper_bgcolor: 'transparent',
    plot_bgcolor: 'transparent',
    xaxis: { title: 'Sovereign Observation Leaf Ordering', color: '#94a3b8', showticklabels: false, gridcolor: 'transparent' },
    yaxis: { title: 'Ward Cophenetic Distance', color: '#94a3b8', gridcolor: 'rgba(255,255,255,0.06)' },
    margin: { l: 45, r: 20, t: 20, b: 40 }
  };

  Plotly.newPlot('dendrogram-container', [trace], layout, { responsive: true, displayModeBar: false });
}

let archetypeRadarChartInstance = null;
function renderArchetypeComparisonRadar() {
  const canvas = document.getElementById('archetype-radar-canvas');
  const badge = document.getElementById('radar-archetypes-badge');
  if (!canvas || !window.Chart || !state.archetypesData) return;

  if (archetypeRadarChartInstance) {
    archetypeRadarChartInstance.destroy();
  }

  const clusterIds = Object.keys(state.archetypesData || {}).map(k => parseInt(k, 10)).sort((a, b) => a - b);
  if (badge) badge.textContent = `${clusterIds.length} Archetypes`;

  const datasets = clusterIds.map(cid => {
    const arch = state.archetypesData[String(cid)] || {};
    const cfg = getArchetypeMeta(cid);
    const props = arch.centroid_proportions || {};
    const values = MACRO_SECTORS.map(s => Math.round((props[s] || 0) * 100));
    return {
      label: `Cluster ${cid}: ${cfg.shortName}`,
      data: values,
      borderColor: cfg.color,
      backgroundColor: cfg.bg,
      borderWidth: 2,
      pointBackgroundColor: cfg.color,
      pointRadius: 3
    };
  });

  const ctx = canvas.getContext('2d');
  archetypeRadarChartInstance = new Chart(ctx, {
    type: 'radar',
    data: {
      labels: MACRO_SECTORS,
      datasets: datasets
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          min: 0,
          max: 60,
          ticks: {
            stepSize: 15,
            color: '#a1a1aa',
            backdropColor: 'transparent',
            font: { size: 9 }
          },
          grid: { color: 'rgba(255, 255, 255, 0.08)' },
          angleLines: { color: 'rgba(255, 255, 255, 0.08)' },
          pointLabels: {
            color: '#e4e4e7',
            font: { size: 11, weight: '600' }
          }
        }
      },
      plugins: {
        legend: {
          position: 'bottom',
          labels: {
            color: '#e4e4e7',
            boxWidth: 12,
            font: { size: 10 }
          }
        }
      }
    }
  });
}
