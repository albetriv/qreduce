"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");

const common = fs.readFileSync(path.join(__dirname, "../uix/assets/common.js"), "utf8");
const assets = ["comparison_metrics.js", "comparison_summary.js"].map(name => fs.readFileSync(path.join(__dirname, "../uix/assets", name), "utf8"));
const phase = {runtime_seconds: 0.321, effective_solver_id: "scip", classical_solver_status: "optimal", gap: 0,
  solution_determined_by_preparation: false, effective_solver_parameters: {time_limit_seconds: "unlimited"}};
const script = fs.readFileSync(path.join(__dirname, "../uix/assets/run_comparison_ui_facility.js"), "utf8");
const baseline = {
  id: "baseline", role: "baseline", instance_hash: "f".repeat(64), formulation: "fractional-capacitated-v1",
  postcheck_passed: true, objective_sense: "minimize", classical_result: phase, objective: 100, reference: 90, open_facilities: 4, end_to_end_seconds: 10.51,
  original_integer_free: 0, residual_integer_free: 0, original_binary_free: 8, residual_binary_free: 8, original_continuous_free: 80, residual_continuous_free: 80,
};
const reduced = {
  ...baseline, id: "reduced", role: "reduced", objective: 120.1267, end_to_end_seconds: 5.49,
  classical_result: {...phase, runtime_seconds: 1.401}, configured_solver_time_limit_seconds: 0, residual_binary_free: 6, residual_continuous_free: 60,
  graph_rounds: [
    { index: 0, graph: { nodes: 7, edges: 4, densityPercent: 800 / 42, meanDegree: 8 / 7, maxDegree: 2 } },
    { index: 1, graph: { nodes: 1, edges: 0, densityPercent: 0, meanDegree: 0, maxDegree: 0 } },
    { index: 2, graph: null },
  ],
};

function render(runs, roundIndex = 0, pairIndex = 1) {
  const dom = new JSDOM('<section id="comparisonPanel"></section>', { runScripts: "outside-only" });
  const { window } = dom;
  if (typeof runs === "string") window.eval(fs.readFileSync(runs, "utf8"));
  else window.QReduceFacilityLocationRuns = runs;
  window.eval(common);
  for (const asset of assets) window.eval(asset);
  window.eval(script);
  for (const id of ["comparisonBaseline", "comparisonReduced"]) {
    const select = window.document.getElementById(id);
    if (select.options.length > 1) {
      select.selectedIndex = pairIndex;
      select.dispatchEvent(new window.Event("change"));
    }
  }
  if (roundIndex) {
    const select = window.document.getElementById("comparisonGraphRound");
    select.selectedIndex = roundIndex;
    select.dispatchEvent(new window.Event("change"));
  }
  const output = window.document.getElementById("comparisonResult");
  const card = output.querySelector('.comparison-summary');
  if (card) {
    const axes = [...card.querySelectorAll('.comparison-axes > section')];
    assert.deepEqual(axes.map(axis => axis.querySelector('h4').textContent), [
      'Qualità della soluzione verificata', 'Riduzione delle variabili logiche libere', 'Tempo fase solver classico'
    ]);
    if (axes[2].textContent.includes('Tempi non confrontabili')) {
      assert.equal(axes[2].querySelector('.comparison-thermometer'), null);
      assert.equal(axes[2].querySelector('dl'), null);
      assert.ok(axes[2].querySelector('.comparison-verdict').classList.contains('is-neutral'));
    }
    if (runs[0] === baseline && runs[1]?.objective === baseline.objective) {
      assert.equal(axes[0].querySelector('.comparison-thermometer').title, 'Scala termometro: 0%');
      assert.ok(axes[0].querySelector('.comparison-verdict').classList.contains('is-neutral'));
    }
    if (runs[1]?.residual_continuous_free === 200) {
      const track = axes[1].querySelector('.comparison-thermometer');
      assert.equal(track.title, 'Scala termometro: -100% (fondoscala)');
      assert.equal(track.firstElementChild.style.width, '50%');
      assert.match(axes[1].textContent, /Aumento134,1%/);
    }
    if (runs[0] === baseline && runs[1] === reduced) {
      assert.deepEqual(axes.map(axis => axis.querySelector('.comparison-thermometer span').classList.contains('is-negative')),
        [true, false, true], 'higher cost and longer time are drawn to the left');
    }
  }
  const text = output.textContent;
  dom.window.close();
  return text;
}

const valid = render([baseline, reduced]);
assert.match(valid, /Limite temporale solver configuratoDato non disponibileillimitato/);
assert.match(valid, /Limite temporale solver effettivoillimitatoillimitato/);
assert.match(valid, /Solverscip/);
assert.doesNotMatch(valid, /Esecuzione baseline|Esecuzione confronto|Solver eseguito/);
for (const label of ["Costo maggiore", "Sedi aperte", "Riferimento OR-Library", "8 → 6", "Tempo end-to-end"]) {
  assert.ok(valid.includes(label), valid);
}
assert.match(valid, /Modello più piccolo, costo maggiore e fase solver più lunga/);
assert.match(valid, /Baseline0,3 sRun di confronto1,4 sDelta\+1,1 sRapporto baseline \/ confronto0,2×/);
assert.match(valid, /Tempo end-to-end della pipeline10,5 s5,5 s/);
assert.match(valid, /Baseline: non applicabile/);
assert.match(valid, /Struttura del grafo MWISNodi7Archi4Densità19%Grado medio1,14Grado massimo2/);
assert.match(render([baseline, {...reduced, residual_continuous_free: 61}]), /Riduzione23,9%/);
const faster = render([baseline, {...reduced, objective: 100, classical_result: {...phase, runtime_seconds: 0.125}}]);
assert.match(faster, /Modello più piccolo, qualità equivalente entro la tolleranza e fase solver più breve/);
render([baseline, {...reduced, role: 'attempted', residual_continuous_free: 200}]);
const changedEndToEnd = render([baseline, {...reduced, end_to_end_seconds: 50}]);
assert.equal(changedEndToEnd, valid.replace('Tempo end-to-end della pipeline10,5 s5,5 s', 'Tempo end-to-end della pipeline10,5 s50 s'));
const fractionalTimes = render([baseline, {...reduced, configured_solver_time_limit_seconds: 69.56554588,
  classical_result: {...phase, runtime_seconds: 0.001, effective_solver_parameters: {time_limit_seconds: 69.55555}}}]);
assert.match(fractionalTimes, /Run di confronto<0,1 s/);
assert.match(fractionalTimes, /Limite temporale solver configuratoDato non disponibile69,6 s/);
assert.match(fractionalTimes, /Limite temporale solver effettivoillimitato69,6 s/);
assert.doesNotMatch(render([{ ...baseline, objective: 0 }, reduced]), /Delta percentuale/);
assert.match(render([baseline, reduced], 1), /Nodi1Archi0Densità0%Grado medio0Grado massimo0/);
assert.match(render([baseline, reduced], 2), /Struttura del grafo MWISNon disponibile/);
assert.match(render([baseline, { ...reduced, graph_rounds: undefined }]), /Struttura del grafo MWISNon disponibile/);
assert.match(render([baseline, { ...reduced, role: "attempted" }]), /Densità19%/);
for (const [changes, reason] of [
  [{ instance_hash: "e".repeat(64) }, "Istanze diverse"],
  [{ formulation: "different" }, "Formulazioni diverse"],
  [{ postcheck_passed: false }, "Post-check non superato"],
  [{ objective: null }, "Valori della metrica di qualità mancanti"],
  [{ objective_sense: "maximize" }, "Metrica o verso di ottimizzazione non coerenti"],
]) {
  const text = render([baseline, { ...reduced, ...changes }]);
  assert.ok(text.includes(reason), text);
  assert.match(text, /Giudizio complessivo non disponibile/);
}
for (const index of [0, 1]) {
  const timedOut = [baseline, reduced].map((run, i) => i === index ? {...run,
    classical_result: {...run.classical_result, is_time_limited: true}} : run);
  const text = render(timedOut);
  assert.match(text, /Tempi non confrontabili.*raggiunto un limite temporale/);
  assert.match(text, /Giudizio complessivo non disponibile/);
  assert.doesNotMatch(text, /Durata osservata|Rapporto baseline \/ confronto/);
}
const differentBudget = render([baseline, {...reduced, classical_result: {...reduced.classical_result,
  effective_solver_parameters: {time_limit_seconds: 60}}}]);
assert.doesNotMatch(differentBudget, /Limiti effettivi o impostazioni del solver differenti/);
assert.match(differentBudget, /Modello più piccolo, costo maggiore e durata osservata più lunga/);
const differentSolver = render([baseline, {...reduced, classical_result: {...reduced.classical_result,
  effective_solver_id: 'cplex'}}]);
assert.match(differentSolver, /Tempi non confrontabili.*Backend classici differenti/);
assert.match(differentSolver, /Giudizio complessivo non disponibile/);
assert.doesNotMatch(differentSolver, /Durata osservata|Rapporto baseline \/ confronto/);
const unchanged = { ...baseline, id: "control", role: "attempted" };
const attempted = render([baseline, unchanged]);
assert.match(attempted, /Riduzione tentata, ma nessuna riduzione effettiva verificata/);
assert.match(attempted, /Totale invariato.*Riduzione0%/);
assert.match(attempted, /Costo verificato/);
assert.match(render([baseline, { ...unchanged, role: "reduced" }]), /nessuna riduzione effettiva verificata/);
assert.match(render([baseline, { ...reduced, role: null }]), /Seleziona una baseline e un run con riduzione/);
assert.match(render(undefined), /Catalogo dei run mancante o vuoto/);
assert.match(render([]), /Catalogo dei run mancante o vuoto/);

function legacy(run) {
  const {classical_result, original_integer_free, residual_integer_free, objective_sense, ...record} = run;
  return record;
}
const historical = render([legacy(baseline), legacy(reduced)]);
assert.match(historical, /Costo maggiore/);
assert.match(historical, /Conteggi finali incompleti/);
assert.match(historical, /Durate della fase classica mancanti/);
assert.match(historical, /Giudizio complessivo non disponibile/);

if (process.argv[2]) {
  for (const pairIndex of [1, 2]) {
    const actual = render(process.argv[2], 0, pairIndex);
    assert.match(actual, /SuperatoSuperato/);
    assert.match(actual, /Struttura del grafo MWISNodi\d+Archi\d+Densità/);
    if (process.argv[3] === 'legacy') assert.match(actual, /Giudizio complessivo non disponibile/);
    else assert.match(actual, pairIndex === 1 ? /Modello più piccolo, qualità equivalente entro la tolleranza e fase solver più breve/ :
      /Modello più piccolo, costo maggiore e fase solver più lunga/);
  }
  console.log('catalogo locale verificato');
}
