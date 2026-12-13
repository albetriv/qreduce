const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');
const { JSDOM } = require('jsdom');

const url = new URL('../uix/experiment_portfolio_mv.html', pathToFileURL(__filename));

const baseCore = ['minItems', 'maxItems', 'numSourceMisCandidates', 'misSolver',
  'embeddingProfile', 'chainStrengthMode', 'misChainStrength'];
const coreByExperiment = {
  portfolio_mv: [...baseCore, 'numReads', 'numSweeps', 'pasqalShots', 'ibmShots',
    'ibmSeed', 'ibmQaoaMaxiter', 'ibmQaoaReps', 'ibmDevice', 'ibmWaitTimeout', 'braketDevice',
    'braketPresetArn', 'braketCustomArn', 'braketReps', 'braketMaxEvaluations',
    'braketEvaluationShots', 'braketFinalShots', 'braketLocalWaitSeconds'],
  portfolio_sr: [...baseCore, 'misNumReads', 'misNumSweeps', 'pasqalShots', 'ibmShots', 'ibmSeed'],
  facility_location: [...baseCore, 'numReads', 'numSweeps'],
};

for (const [family, expectedCore] of Object.entries(coreByExperiment)) {
  test(`${family} colors configuration controls by responsibility, without coloring labels`, () => {
    const page = new URL(`experiment_${family}.html`, url);
    const { window } = new JSDOM(readFileSync(page, 'utf8'), { url: page.href });
    const { document } = window;
    try {
      const link = document.querySelector('link[rel="stylesheet"][href="assets/param_ownership.css"]');
      assert.ok(link);
      const style = document.createElement('style');
      style.textContent = readFileSync(new URL(link.href), 'utf8');
      document.head.append(style);
      const rules = [...style.sheet.cssRules].filter(rule => rule.style?.getPropertyValue('background-color'));
      assert.equal(rules.length, 1);
      const controls = [...document.querySelectorAll(rules[0].selectorText)];
      assert.deepEqual(controls, [...document.querySelectorAll(
        '#configForm input:not([type="checkbox"], [type="radio"], [type="hidden"]), #configForm select, #configForm textarea'
      )]);
      const core = new Set(expectedCore);
      for (const control of controls) {
        const owner = core.delete(control.id) ? 'core' : 'experiment';
        assert.equal(control.closest('[data-param-owner]')?.dataset.paramOwner, owner, control.id);
      }
      assert.equal(core.size, 0);
      assert.equal(document.querySelector('.param-owner-legend, .param-owner-badge'), null);
      const domainGrid = document.getElementById('minItems').closest('.form-grid.three');
      const runtimeField = { portfolio_mv: 'maxEndToEndRuntime', portfolio_sr: 'maxRuntime' }[family];
      assert.deepEqual([...domainGrid.querySelectorAll(':scope > .field > label')].map(label => label.htmlFor), [
        'minItems', 'maxItems', 'numSourceMisCandidates', 'targetBinary', 'minReductionRatio',
        ...(runtimeField ? [runtimeField] : []),
      ]);
    } finally {
      window.close();
    }
  });
}

test('Portfolio MV preserves existing labels, tooltips and CLI when switching tabs', async () => {
  const { window } = new JSDOM(readFileSync(url, 'utf8'), { url: url.href, runScripts: 'outside-only' });
  const { document } = window;
  try {
    const labels = [...document.querySelectorAll('#configForm label')];
    const originalLabels = labels.map(label => label.outerHTML);
    for (const asset of ['common.js', 'solver_info.js', 'portfolio_mv.js']) {
      window.eval(readFileSync(new URL(`assets/${asset}`, url), 'utf8'));
    }
    await new Promise(resolve => document.addEventListener('DOMContentLoaded', resolve, { once: true }));

    for (const label of document.querySelectorAll('#reduction .field > label, #solver .field > label')) {
      const info = label.parentElement.querySelector('.info-icon');
      assert.ok(info, label.htmlFor);
      assert.ok(!label.contains(info), label.htmlFor);
      assert.doesNotMatch(info.getAttribute('aria-label'), /Core QReduce|Esperimento/);
    }
    assert.deepEqual([...document.querySelectorAll('#configForm label')].map(label => label.outerHTML), originalLabels);
    assert.equal(document.querySelector('.param-owner-legend, .param-owner-badge'), null);

    const command = document.getElementById('cliPreview').textContent;
    document.querySelector('[data-tab="solver"]').click();
    assert.equal(document.getElementById('cliPreview').textContent, command);
  } finally {
    window.close();
  }
});