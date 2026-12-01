const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');
const { JSDOM } = require('jsdom');

const indexUrl = new URL('../uix/index.html', pathToFileURL(__filename));

function readPage(url) {
  return new JSDOM(readFileSync(url, 'utf8'), { url: url.href }).window.document;
}

test('home displays a local SVG without a link and has configurator navigation', () => {
  const index = readPage(indexUrl);
  const homeLink = index.querySelector('nav a[href="#home"]');
  const catalogLink = index.querySelector('nav a[href="#configuratore"]');
  const home = index.querySelector(new URL(homeLink.href).hash);
  assert.ok(index.querySelector(new URL(catalogLink.href).hash));

  const diagram = home.querySelector('img');
  assert.ok(diagram.alt);
  assert.match(readFileSync(new URL(diagram.src), 'utf8'), /^<svg\b/);
  assert.equal(home.querySelector('a'), null);
});

test('all experiment configurators link back to the catalog section', () => {
  const index = readPage(indexUrl);
  const catalog = index.querySelector('#configuratore');
  const experimentLinks = [...catalog.querySelectorAll('a.catalog-card-link')];
  const expectedPages = ['facility_location', 'portfolio_mv', 'portfolio_sr']
    .map(name => `experiment_${name}.html`);
  assert.deepEqual(experimentLinks.map(link => link.getAttribute('href')).sort(), expectedPages);

  for (const link of experimentLinks) {
    const experiment = readPage(new URL(link.href));
    assert.equal(experiment.querySelector('a.back-link').href, `${indexUrl.href}#configuratore`);
  }
});