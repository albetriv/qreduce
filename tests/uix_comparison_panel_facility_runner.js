"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");

const script = fs.readFileSync(path.join(__dirname, "../uix/assets/run_comparison_ui_facility.js"), "utf8");
const baseline = {
  id: "baseline", role: "baseline", instance_hash: "f".repeat(64), formulation: "fractional-capacitated-v1",
  postcheck_passed: true, objective: 100, reference: 90, open_facilities: 4, end_to_end_seconds: 10,
  original_binary_free: 8, residual_binary_free: 8, original_continuous_free: 80, residual_continuous_free: 80,
};
const reduced = {
  ...baseline, id: "reduced", role: "reduced", objective: 120, end_to_end_seconds: 5,
  residual_binary_free: 6, residual_continuous_free: 60,
};

function render(runs) {
  const dom = new JSDOM('<section id="comparisonPanel"></section>', { runScripts: "outside-only" });
  const { window } = dom;
  if (typeof runs === "string") window.eval(fs.readFileSync(runs, "utf8"));
  else window.QReduceFacilityLocationRuns = runs;
  window.eval(script);
  for (const id of ["comparisonBaseline", "comparisonReduced"]) {
    const select = window.document.getElementById(id);
    if (select.options.length > 1) {
      select.selectedIndex = 1;
      select.dispatchEvent(new window.Event("change"));
    }
  }
  const text = window.document.getElementById("comparisonResult").textContent;
  dom.window.close();
  return text;
}

const valid = render([baseline, reduced]);
for (const label of ["costo maggiore", "Sedi aperte", "Riferimento OR-Library", "8 → 6", "Tempo end-to-end"]) {
  assert.ok(valid.includes(label), valid);
}
for (const [changes, reason] of [
  [{ instance_hash: "e".repeat(64) }, "istanze diverse"],
  [{ formulation: "different" }, "formulazioni diverse"],
  [{ postcheck_passed: false }, "post-check non superato"],
  [{ objective: null }, "metriche mancanti"],
  [{ end_to_end_seconds: null }, "metriche mancanti"],
]) {
  const text = render([baseline, { ...reduced, ...changes }]);
  assert.ok(text.includes(`Giudizio non disponibile: ${reason}`), text);
  assert.ok(!text.includes("Rispetto alla baseline"), text);
}
const unchanged = { ...baseline, id: "control", role: "attempted" };
const attempted = render([baseline, unchanged]);
assert.match(attempted, /riduzione tentata, ma nessuna riduzione effettiva verificata/);
assert.match(attempted, /Costo verificato/);
assert.doesNotMatch(attempted, /Rispetto alla baseline/);
assert.match(render([baseline, { ...unchanged, role: "reduced" }]), /nessuna riduzione effettiva verificata/);
assert.match(render([baseline, { ...reduced, role: null }]), /Seleziona una baseline e un run con riduzione/);
assert.match(render(undefined), /Catalogo dei run mancante o vuoto/);
assert.match(render([]), /Catalogo dei run mancante o vuoto/);

if (process.argv[2]) {
  const actual = render(process.argv[2]);
  assert.match(actual, /Rispetto alla baseline/);
  assert.match(actual, /SuperatoSuperato/);
  console.log(actual);
}