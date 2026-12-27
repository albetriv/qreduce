const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { JSDOM } = require('jsdom');

const root = join(__dirname, '..', 'uix');
const prefix = 'data/benchmarks/or_library/set_covering/';
const instances = [
  {id: 'scp41', path: prefix + 'scp41.txt', areas: 200, interventions: 1000},
  {id: 'scp51', path: prefix + 'scp51.txt', areas: 200, interventions: 2000},
];

function launch(t, catalog, runs) {
  const { window: w } = new JSDOM(readFileSync(join(root, 'experiment_internal_audit.html'), 'utf8'), {
    url: 'https://local.test/uix/experiment_internal_audit.html', runScripts: 'outside-only',
  });
  const $ = id => w.document.getElementById(id);
  const observers = [];
  w.MutationObserver = class extends w.MutationObserver {
    constructor(callback) { super(callback); observers.push(this); }
  };
  t.after(() => { observers.forEach(observer => observer.disconnect()); w.close(); });
  w.QReduceInternalAuditInstances = catalog;
  w.QReduceInternalAuditRuns = runs;
  for (const asset of ['common', 'solver_info', 'internal_audit', 'comparison_metrics', 'comparison_summary', 'run_comparison_ui_internal_audit']) {
    w.eval(readFileSync(join(root, 'assets', `${asset}.js`), 'utf8'));
  }
  w.document.dispatchEvent(new w.Event('DOMContentLoaded'));
  const set = (id, value) => {
    $(id).value = value;
    $(id).dispatchEvent(new w.Event('change', {bubbles: true}));
  };
  return {w, $, set, cli: () => $('cliPreview').textContent};
}

test('catalog dropdown, baseline command, reduction limits and missing catalog', t => {
  for (const catalog of [undefined, [], [{id: 'not valid', path: '../test.txt', areas: 1, interventions: 2}]]) {
    const app = launch(t, catalog);
    assert.equal(app.$('instancePath').disabled, true);
    assert.equal(app.$('copyCommand').disabled, true);
    assert.match(app.cli(), /internal_audit --action catalog-instances/);
  }
  const {$, cli, set} = launch(t, instances);
  assert.equal($('instancePath').tagName, 'SELECT');
  assert.equal($('instancePath').options[0].textContent, 'scp41.txt — 200 aree, 1.000 interventi');
  assert.match(cli(), /internal_audit --action run --run-id scp41_001 --instance .*scp41\.txt$/);
  set('rounds', '1');
  set('misSolver', 'dwave_simulated_annealing');
  set('minItems', '1500');
  assert.equal($('copyCommand').disabled, true);
  set('instancePath', instances[1].path);
  assert.match($('summaryInstance').textContent, /2\.000 interventi/);
  assert.equal($('maxItems').placeholder, '2000');
  assert.match(cli(), /scp51.txt.*--max-reduction-rounds 1.*--mis-solver-id dwave_simulated_annealing/);
  set('maxItems', '3000');
  assert.equal($('copyCommand').disabled, true);
});

test('favorite export/import restores a catalog path and regenerated command', async t => {
  const app = launch(t, instances);
  app.set('instancePath', instances[1].path);
  app.set('rounds', '1');
  app.set('misSolver', 'dwave_simulated_annealing');
  app.set('favoriteName', 'My audit');
  app.$('favoriteName').dispatchEvent(new app.w.Event('input'));
  const expected = app.cli();
  app.$('saveFavorite').click();
  let exported;
  app.w.URL.createObjectURL = blob => { exported = blob; return 'blob:mock'; };
  app.w.URL.revokeObjectURL = () => {};
  app.w.HTMLAnchorElement.prototype.click = () => {};
  app.$('exportFavorites').click();
  assert.ok(exported);
  const target = launch(t, instances);
  const file = new target.w.File([exported], 'favorites.json', {type: 'application/json'});
  Object.defineProperty(target.$('favoritesFile'), 'files', {value: [file]});
  target.$('favoritesFile').dispatchEvent(new target.w.Event('change'));
  for (let n = 0; n < 20 && target.$('favoritesList').options[0].value !== 'My audit'; ++n) {
    await new Promise(resolve => setTimeout(resolve, 10));
  }
  target.set('favoritesList', 'My audit');
  target.$('loadFavorite').click();
  assert.equal(target.cli(), expected);
});

test('comparison suggests the catalog command for the configured output root', t => {
  const {w, $, set} = launch(t, instances);
  const base = 'poetry run python -m qreduce.experiments.internal_audit --action catalog-runs';
  const hint = $('comparisonPanel').querySelector('.help code');
  assert.equal(hint.textContent, base);

  $('outputRoot').value = 'outputs/audit runs';
  $('outputRoot').dispatchEvent(new w.Event('input', {bubbles: true}));
  assert.equal(hint.textContent, `${base} --output-root 'outputs/audit runs'`);

  set('outputRoot', '');
  assert.equal(hint.textContent, base);

  // Loading a favorite can restore form values without dispatching input/change.
  $('outputRoot').value = 'outputs/archived';
  w.document.querySelector('[data-tab="comparisonPanel"]').click();
  assert.equal(hint.textContent, `${base} --output-root outputs/archived`);
});

test('comparison only compares matching hashes and does not present failed plans', t => {
  const baseline = {id: 'base', role: 'baseline', instance_hash: 'a'.repeat(64),
    formulation: 'internal-audit-set-covering-v1', objective_sense: 'minimize', objective: 4,
    postcheck_passed: true, covered_areas: 200, areas: 200, selected_audits: ['delta_audit_00000001'],
    status: 'success', original_binary_free: 1000, residual_binary_free: 1000};
  const runs = [baseline,
    {...baseline, id: 'reduced', role: 'reduced', objective: 5, residual_binary_free: 500},
    {...baseline, id: 'wrong', role: 'reduced', instance_hash: 'b'.repeat(64)},
    {...baseline, id: 'failed', role: 'attempted', postcheck_passed: false, status: 'failed', diagnostic: 'uncovered:area_1'},
  ];
  const {$, set} = launch(t, instances, runs);
  $('comparisonPanel').parentElement.querySelector('[data-tab="comparisonPanel"]').click();
  set('comparisonBaseline', '0');
  set('comparisonReduced', '0');
  const result = $('comparisonResult');
  assert.match(result.textContent, /200 \/ 200/);
  assert.match(result.textContent, /Piano verificato — reduced/);
  assert.match(result.textContent, /Gap solver sul modello risolto/);
  set('comparisonReduced', '1');
  assert.match(result.textContent, /hash mancante/);
  assert.equal(result.querySelector('table'), null);
  set('comparisonReduced', '2');
  assert.match(result.textContent, /uncovered:area_1/);
  assert.doesNotMatch(result.textContent, /Piano verificato — failed/);
});