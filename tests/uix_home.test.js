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
  assert.equal(diagram.closest('a'), null);
});

test('the project README is linked only from home, below the slides', () => {
  const index = readPage(indexUrl);
  const links = index.querySelectorAll('a[href="../README.md"]');
  assert.equal(links.length, 1);
  const [link] = links;
  assert.equal(link.closest('#home, #configuratore')?.id, 'home');
  assert.equal(link.closest('[data-home-slide]'), null);
  const following = index.defaultView.Node.DOCUMENT_POSITION_FOLLOWING;
  for (const slide of index.querySelectorAll('#home [data-home-slide]')) {
    assert.ok(slide.compareDocumentPosition(link) & following);
  }
});

test('workflow separates the MWIS proposal from the application solve', () => {
  const index = readPage(indexUrl);
  const diagram = index.querySelector('.workflow-figure img');
  const { window } = new JSDOM(readFileSync(new URL(diagram.src), 'utf8'), { contentType: 'image/svg+xml' });
  const svg = window.document.documentElement;
  const labels = [...svg.querySelectorAll('text')].map(element => element.textContent);

  assert.equal(diagram.getAttribute('width'), svg.getAttribute('width'));
  assert.equal(diagram.getAttribute('height'), svg.getAttribute('height'));
  assert.match(diagram.alt, /core QReduce \(fase 2\) dall’applicazione \(fasi 1, 3 e 4\)/);
  assert.match(diagram.alt, /manifest dei fissaggi/);
  assert.match(diagram.alt, /L’applicazione applica i fissaggi, risolve il residuo/);
  assert.match(diagram.alt, /Per il residuo l’applicazione può scegliere anche una QPU/);
  assert.match(diagram.alt, /Negli esperimenti il solver del residuo è classico/);
  assert.ok(!labels.some(label => label.startsWith('Famiglie diverse, regole')));
  assert.deepEqual([...svg.querySelectorAll('#responsabilita text')]
    .map(element => element.textContent), ['APPLICAZIONE', 'APPLICAZIONE', 'CORE QREDUCE']);
  assert.deepEqual(labels.filter(label => [
    'Problema originale', 'Riduzione del dominio', 'Problema ridotto', 'Risoluzione del residuo',
  ].includes(label)), [
    'Problema originale', 'Riduzione del dominio', 'Problema ridotto', 'Risoluzione del residuo',
  ]);
  assert.deepEqual([...svg.querySelectorAll('#backend-mwis text')]
    .map(element => element.textContent), [
    'BACKEND PER IL MWIS',
    'QPU o simulatore locale/remoto',
    'Es. IBM · D-Wave · Pasqal · AWS Braket',
  ]);
  assert.ok(labels.includes('QPU: se il modello è compatibile'));
  assert.ok(labels.includes('Output del core: proposta di riduzione'));
  assert.ok(labels.includes('Applica i fissaggi e costruisce il residuo.'));
  assert.ok(labels.includes('Negli esperimenti: CPLEX o SCIP'));
  assert.ok(labels.includes('VERIFICA E ADOZIONE'));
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

test('catalog previews explicitly lack a configurator but retain their documentation links', () => {
  const index = readPage(indexUrl);
  const previews = [...index.querySelectorAll('#configuratore .catalog-card--preview')];
  assert.deepEqual(previews.map(card => card.querySelector('h2').textContent), [
    'Asset Liability Management',
    'Riassicurazione passiva',
    'Cessione di crediti deteriorati',
    'Pianificazione degli audit interni',
  ]);

  for (const card of previews) {
    assert.match(card.querySelector('.eyebrow').textContent, /Configuratore non disponibile/);
    const links = [...card.querySelectorAll('a[href]')];
    assert.equal(links.length, 1);
    assert.equal(links[0].textContent, 'Documentazione');
    assert.ok(readFileSync(new URL(links[0].href), 'utf8').trim());
  }

  const facility = index.querySelector('#configuratore a.catalog-card-link[href="experiment_facility_location.html"]');
  assert.ok(facility.closest('.catalog-card:not(.catalog-card--preview)'));
});

test('the foundations slide introduces active domain reduction and explains three key points', () => {
  const index = readPage(indexUrl);
  const home = index.querySelector('#home');
  const intro = home.querySelector('.home-intro');
  const title = index.getElementById(intro.getAttribute('aria-labelledby'));
  const principles = intro.querySelector('.home-scope + ul.home-principles');
  const workflow = home.querySelector('figure.workflow-figure');
  const following = index.defaultView.Node.DOCUMENT_POSITION_FOLLOWING;

  assert.ok(intro.contains(title));
  assert.ok(title.textContent.trim());
  assert.equal(home.querySelectorAll('[data-home-slide]')[1], intro);
  const scope = intro.querySelector('.home-scope').textContent.replace(/\s+/g, ' ');
  assert.match(scope, /decisioni binarie di selezione o attivazione/);
  assert.match(scope, /riduzione del dominio attivo/);
  assert.deepEqual([...principles.querySelectorAll('li > strong')].map(label => label.textContent), [
    'Ridurre lo spazio di ricerca senza risolvere il problema originale',
    'Utilizzare il quantum computing per il problema del grafo',
    'Core riusabile per diversi problemi e su diversi backend',
  ]);
  const paragraphs = [...principles.querySelectorAll(':scope > li > strong + p')];
  assert.equal(paragraphs.length, 3);
  const [reduction, quantum, backend] = paragraphs
    .map(paragraph => paragraph.textContent.replace(/\s+/g, ' ').trim());
  assert.match(reduction, /grafo di incompatibilità.*variabili decisionali originali lasciare libere/);
  assert.match(reduction, /non codifica direttamente né la funzione obiettivo né i vincoli/);
  assert.match(quantum, /problema ausiliario sul grafo \(MWIS\).*QPU/);
  assert.match(quantum, /vincoli originali non diventano penalità/);
  assert.match(backend, /adapter.*problemi diversi.*QPU, simulatore o solver classico/);
  assert.ok(title.compareDocumentPosition(principles) & following);
  assert.ok(principles.compareDocumentPosition(workflow) & following);
});

test('home presents the unweighted and weighted QUBOs before the workflow', () => {
  const index = readPage(indexUrl);
  const slide = index.getElementById('mis-mwis-title').closest('[data-home-slide]');
  const following = index.defaultView.Node.DOCUMENT_POSITION_FOLLOWING;
  const title = index.getElementById(slide.getAttribute('aria-labelledby'));

  assert.ok(slide.contains(title));
  assert.match(title.textContent, /MIS e MWIS/);
  assert.ok(index.querySelector('.home-intro').compareDocumentPosition(slide) & following);
  assert.ok(slide.compareDocumentPosition(index.querySelector('.workflow-figure')) & following);

  const variants = [...slide.querySelectorAll('.qubo-variant')];
  assert.deepEqual(variants.map(variant => variant.querySelector('h3').id), ['mis-title', 'mwis-title']);
  const [mis, mwis] = variants.map(variant => variant.querySelector('.qubo-formula').textContent);
  assert.match(mis, /−∑i δi/);
  assert.match(mwis, /−∑i wiδi/);
  for (const formula of [mis, mwis]) {
    assert.match(formula, /λ ∑\{i,j\} ∈ E δiδj/);
  }
});

test('MIS and MWIS visualize the same chain with different weights and selections', () => {
  const index = readPage(indexUrl);
  const graphs = [...index.querySelectorAll('.selection-graph svg')];
  const labels = (graph, selector) => [...graph.querySelectorAll(selector)].map(node => node.textContent);

  assert.equal(graphs.length, 2);
  for (const graph of graphs) {
    assert.ok(graph.getAttribute('aria-label'));
    assert.deepEqual(labels(graph, '.graph-node text:first-of-type'), ['A', 'B', 'C']);
  }
  assert.equal(graphs[0].querySelector('path').getAttribute('d'), graphs[1].querySelector('path').getAttribute('d'));
  assert.deepEqual(graphs.map(graph => labels(graph, '.is-selected text:first-of-type')), [['A', 'C'], ['B']]);
  assert.deepEqual(graphs.map(graph => labels(graph, '.graph-weight')), [
    ['peso 1', 'peso 1', 'peso 1'], ['peso 1', 'peso 3', 'peso 1'],
  ]);
});

test('home shows one slide at a time with button and keyboard navigation', () => {
  const { window } = new JSDOM(readFileSync(indexUrl, 'utf8'), { url: indexUrl.href, runScripts: 'outside-only' });
  const { document } = window;
  const script = document.querySelector('script[src]');
  const controls = document.querySelector('.home-controls');
  const slides = [...document.querySelectorAll('[data-home-slide]')];
  const previous = controls.querySelector('[data-home-step="-1"]');
  const next = controls.querySelector('[data-home-step="1"]');
  const status = controls.querySelector('[role="status"]');
  assert.deepEqual(slides.map(slide => slide.getAttribute('aria-labelledby')), [
    'home-toc-title', 'home-title', 'mis-mwis-title', 'workflow-title', 'engine-experiments-title',
  ]);

  assert.equal(controls.hidden, true);
  assert.ok(slides.every(slide => !slide.hidden));
  window.eval(readFileSync(new URL(script.src), 'utf8'));

  function assertSlide(position) {
    assert.deepEqual(slides.filter(slide => !slide.hidden), [slides[position - 1]]);
    assert.equal(status.textContent, `Slide ${position} di ${slides.length}: ${slides[position - 1].querySelector('h2').textContent}`);
    assert.equal(previous.getAttribute('aria-disabled'), String(position === 1));
    assert.equal(next.getAttribute('aria-disabled'), String(position === slides.length));
  }

  assert.equal(controls.hidden, false);
  previous.click();
  assertSlide(1);
  next.click();
  assertSlide(2);
  next.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
  next.click();
  assertSlide(slides.length - 1);
  next.click();
  assertSlide(slides.length);
  next.click();
  assertSlide(slides.length);
  previous.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true }));
  assertSlide(slides.length - 1);
  next.click();
  assertSlide(slides.length);
  assert.equal(window.location.href, indexUrl.href);
});

test('the first slide links to every other slide in order and moves focus to the selected heading', () => {
  const { window } = new JSDOM(readFileSync(indexUrl, 'utf8'), { url: `${indexUrl.href}#home`, runScripts: 'outside-only' });
  const { document } = window;
  const script = document.querySelector('script[src]');
  const [toc, ...slides] = document.querySelectorAll('#home [data-home-slide]');
  const links = [...toc.querySelectorAll('nav ol a')];
  const headings = slides.map(slide => slide.querySelector('h2'));
  const previous = document.querySelector('[data-home-step="-1"]');
  const status = document.querySelector('.home-slide-status');

  assert.equal(toc.querySelector('h2').textContent, 'Indice delle slides');
  assert.deepEqual(links.map(link => link.hash), headings.map(heading => `#${heading.id}`));
  assert.ok(slides.every(slide => !slide.hidden));
  window.eval(readFileSync(new URL(script.src), 'utf8'));
  assert.equal(toc.hidden, false);

  for (const [index, link] of links.entries()) {
    link.focus();
    link.click();
    assert.ok(toc.hidden);
    assert.deepEqual(slides.filter(slide => !slide.hidden), [slides[index]]);
    assert.equal(document.activeElement, headings[index]);
    assert.equal(status.textContent, `Slide ${index + 2} di ${slides.length + 1}: ${headings[index].textContent}`);
    assert.equal(window.location.hash, '#home');

    for (let step = 0; step <= index; step++) previous.click();
    assert.equal(toc.hidden, false);
  }
});

test('home can also open a slide directly by its heading fragment', async () => {
  const { window } = new JSDOM(readFileSync(indexUrl, 'utf8'), { url: `${indexUrl.href}#workflow-title`, runScripts: 'outside-only' });
  const { document } = window;
  const script = document.querySelector('script[src]');
  const currentHeading = () => document.querySelector('#home [data-home-slide]:not([hidden]) h2').id;
  window.eval(readFileSync(new URL(script.src), 'utf8'));
  assert.equal(currentHeading(), 'workflow-title');

  const changed = new Promise(resolve => window.addEventListener('hashchange', resolve, { once: true }));
  window.location.hash = '#mis-mwis-title';
  await changed;
  assert.equal(currentHeading(), 'mis-mwis-title');
});

test('the alternate workflow highlights the engine only in the reduced path', () => {
  const index = readPage(indexUrl);
  const [baseline, reduced] = index.querySelectorAll('.home-path');
  assert.match(baseline.querySelector('h3').textContent, /Senza riduzione/);
  assert.equal(baseline.querySelector('.home-path-engine'), null);
  assert.match(reduced.querySelector('h3').textContent, /^Con riduzione/);
  assert.equal(reduced.querySelector('.home-path-engine').nextElementSibling.textContent,
    'Risoluzione sul problema ridotto');
});

test('the final slide combines the workflow comparison with the three active experiments', () => {
  const index = readPage(indexUrl);
  const slide = [...index.querySelectorAll('#home [data-home-slide]')].at(-1);
  assert.equal(slide.getAttribute('aria-labelledby'), 'engine-experiments-title');
  assert.match(slide.textContent, /Un esperimento è un caso d’uso completo/);
  assert.equal(slide.querySelectorAll('.home-path').length, 2);
  assert.equal(slide.querySelector('.home-experiments-title').textContent, 'Tre esperimenti completati');
  const hrefs = links => [...links].map(link => link.getAttribute('href'));
  assert.deepEqual(hrefs(slide.querySelectorAll('.home-experiments a')),
    hrefs(index.querySelectorAll('#configuratore a.catalog-card-link')));
});