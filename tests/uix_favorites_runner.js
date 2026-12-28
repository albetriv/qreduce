/** Exercise favorites against the real configurator DOM and scripts. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");

const root = path.join(__dirname, "..", "uix");
const family = process.argv[2];
const previousKey = "qreduce.uix.favorites.v1." + family;
const key = "qreduce.uix.favorites.v3." + family;
const common = fs.readFileSync(path.join(root, "assets", "common.js"), "utf8");
const html = fs.readFileSync(path.join(root, "experiment_" + family + ".html"), "utf8");

function launch(store = new Map(), mode = "normal", instanceCatalog = [
  {label: "instance.txt", path: "instance.txt", facilities: 16},
  {label: "example instance.txt", path: "data/example instance.txt", facilities: 16},
]) {
  const dom = new JSDOM(html, { url: "file:///qreduce/uix/experiment_" + family + ".html", runScripts: "outside-only" });
  const w = dom.window;
  const errors = [];
  w.addEventListener("error", event => errors.push(event.error));
  // jsdom can deliver queued mutations after window.close() clears the document.
  const observers = [];
  w.MutationObserver = class extends w.MutationObserver {
    constructor(callback) {
      super(callback);
      observers.push(this);
    }
  };
  const closeWindow = w.close.bind(w);
  w.close = () => {
    for (const observer of observers) observer.disconnect();
    closeWindow();
  };
  let failWrites = mode === "readOnly";
  const storage = {
    getItem: key => store.has(key) ? store.get(key) : null,
    setItem: (key, value) => { if (failWrites) throw new Error("Quota exceeded"); store.set(key, value); },
    removeItem: key => store.delete(key),
  };
  Object.defineProperty(w, "localStorage", { get() {
    if (mode === "unavailable") throw new Error("SecurityError");
    return storage;
  } });
  w.confirm = () => true;
  if (family === "facility_location") w.QReduceFacilityLocationInstances = instanceCatalog;
  w.eval(common);
  w.eval(fs.readFileSync(path.join(root, "assets", "solver_info.js"), "utf8"));
  if (family === "portfolio_sr") {
    w.document.querySelectorAll("script:not([src])").forEach(script => {
      if (script.textContent.includes("DOMContentLoaded")) w.eval(script.textContent);
    });
  } else {
    w.eval(fs.readFileSync(path.join(root, "assets", family === "portfolio_mv" ? "portfolio_mv.js" : "facility_location.js"), "utf8"));
  }
  w.document.dispatchEvent(new w.Event("DOMContentLoaded"));
  const $ = id => w.document.getElementById(id);
  function set(id, value) {
    const field = $(id);
    if (field.type === "checkbox") field.checked = value;
    else field.value = value;
    field.dispatchEvent(new w.Event("input", { bubbles: true }));
    field.dispatchEvent(new w.Event("change", { bubbles: true }));
  }
  if (family !== "facility_location") {
    assert.equal($("maxRounds").value, "0");
    assert.doesNotMatch($("cliPreview").textContent, /--mis-solver-id/);
    set("maxRounds", "1");
    set("misSolver", "dwave_simulated_annealing");
  }
  function save(name) { set("favoriteName", name); $("saveFavorite").click(); }
  function select(name) { set("favoritesList", name); }
  async function importData(data) {
    const file = new w.File([typeof data === "string" ? data : JSON.stringify(data)], "favorites.json", { type: "application/json" });
    Object.defineProperty($("favoritesFile"), "files", { configurable: true, value: [file] });
    $("favoritesFile").dispatchEvent(new w.Event("change"));
    await new Promise(resolve => w.setTimeout(resolve, 100));
  }
  return { dom, w, $, set, save, select, importData, errors, store,
    failWrites: () => { failWrites = true; } };
}

async function verifyCertification() {
  const { $, set, save, select, w, errors } = launch();
  const preview = () => $("cliPreview").textContent;
  const original = preview();
  assert.equal($("maxAbsoluteLoss").disabled, true);
  set("certificationEnabled", true);
  for (const loss of ["", "NaN", "-1", "0", "0e1"]) {
    set("maxAbsoluteLoss", loss);
    assert.equal($("copyCommand").disabled, true);
    assert.doesNotMatch(preview(), /python/);
  }
  set("maxAbsoluteLoss", "0.00010000000000000001");
  assert.match(preview(), /--max-absolute-loss 0\.00010000000000000001/);
  assert.doesNotMatch(preview(), /--certification-time/);
  set("certificationTimeLimitSeconds", "-1");
  assert.equal($("copyCommand").disabled, true);
  set("certificationTimeLimitSeconds", "2.5");
  const command = preview();
  assert.match(command, /--certification-time-limit-seconds 2\.5/);
  assert.doesNotMatch(command, /--certification-(?:target|policy)|--uncertified-exclusion-policy/);
  assert.match($("summaryCertification").textContent, /Soglia 0\.00010000000000000001/);
  save("Lean");
  let exported;
  w.URL.createObjectURL = blob => { exported = blob; return "blob:test"; };
  w.URL.revokeObjectURL = () => {};
  w.HTMLAnchorElement.prototype.click = function () {};
  $("exportFavorites").click();
  const archive = await new Promise(resolve => {
    const reader = new w.FileReader();
    reader.onload = () => resolve(JSON.parse(reader.result));
    reader.readAsText(exported);
  });
  const restored = launch();
  await restored.importData(archive);
  restored.select("Lean");
  restored.$("loadFavorite").click();
  assert.equal(restored.$("certificationEnabled").checked, true);
  assert.equal(restored.$("maxAbsoluteLoss").value, "0.00010000000000000001");
  assert.equal(restored.$("certificationTimeLimitSeconds").value, "2.5");
  assert.equal(restored.$("cliPreview").textContent, command);
  restored.w.close();
  set("certificationEnabled", false);
  assert.equal($("maxAbsoluteLoss").disabled, true);
  assert.equal(preview(), original);
  set("certificationEnabled", true);
  for (const [id, value] of [["modelExport", true], ["maxRounds", "0"], ["maxRounds", "2"], ["misSolver", "aws_braket_hybrid"], ["infeasibleRecovery", "retry_with_larger_domain"]]) {
    set(id, value);
    assert.equal($("certificationEnabled").disabled, true);
    assert.doesNotMatch(preview(), /--certification|--max-absolute-loss/);
    select("Lean");
    $("loadFavorite").click();
    assert.equal(preview(), command);
  }
  set("certificationEnabled", true);
  $("resetDefaults").click();
  assert.equal($("certificationEnabled").checked, false);
  assert.deepEqual(errors, []);
  w.close();
}

async function main() {
  if (family === "portfolio_mv") {
    await verifyCertification();
    await verifyIbmLocal();
  }
  if (family === "facility_location") await verifyFacilityInstanceImport();
  await verifyFavorites();
}

async function verifyFacilityInstanceImport() {
  const instancePath = "data/benchmarks/or_library/capacitated_facility_location/capb_5000.txt";
  const catalog = [
    {label: "instance.txt", path: "instance.txt", facilities: 16},
    {label: "capb_5000.txt", path: instancePath, facilities: 100},
  ];
  const app = launch(new Map(), "normal", catalog);
  app.set("instancePath", instancePath);
  app.set("runId", "capb5000_classic");
  app.set("maxEndToEndRuntime", "0");
  app.set("classicalTimeLimit", "0");
  app.save("capb5000_classic");
  const archive = JSON.parse(app.store.get(key));
  const [entry] = archive.entries;
  entry.fields.instancePath = "/old checkout/qreduce/" + instancePath;
  entry.command = entry.command.replace(instancePath, `'${entry.fields.instancePath}'`);

  app.set("instancePath", "instance.txt");
  app.set("runId", "current_run");
  await app.importData(archive);
  assert.match(app.$("favoritesMessage").textContent, /Importati 1 preferiti/);
  assert.equal(app.$("runId").value, "current_run");
  const saved = app.store.get(key);
  const imported = JSON.parse(saved).entries.find(item => item.name === "capb5000_classic (2)");
  assert.equal(imported.fields.instancePath, instancePath);
  assert.equal(imported.command, entry.command);
  app.select(imported.name);
  app.$("loadFavorite").click();
  assert.equal(app.$("instancePath").value, instancePath);
  assert.equal(app.$("runId").value, "capb5000_classic");
  const preview = app.$("cliPreview").textContent;
  assert.match(preview, /--run-id capb5000_classic --instance .*capb_5000\.txt.*--max-end-to-end-runtime-seconds 0.*--classical-time-limit-seconds 0/);
  assert.doesNotMatch(preview, /old checkout/);

  // Neither a matching filename nor a partial directory component is enough.
  for (const path of ["/other/capb_5000.txt", "/other/not" + instancePath]) {
    const invalid = { ...entry, name: "Invalid", fields: { ...entry.fields, instancePath: path } };
    await app.importData({ ...archive, entries: [entry, invalid] });
    assert.match(app.$("favoritesMessage").textContent, /rifiutata.*catalogo/);
    assert.equal(app.store.get(key), saved);
    assert.equal(app.$("cliPreview").textContent, preview);
  }
  assert.deepEqual(app.errors, []);
  app.dom.window.close();
}

async function verifyIbmLocal() {
  const ibm = launch();
  ibm.set("maxRounds", "1");
  ibm.set("misSolver", "ibm_local_simulator");
  assert.equal(ibm.$("ibmShots").disabled, false);
  ibm.set("ibmShots", "23");
  ibm.set("ibmSeed", "0");
  assert.match(ibm.$("cliPreview").textContent, /--ibm-shots\s+23/);
  assert.match(ibm.$("cliPreview").textContent, /--ibm-seed\s+0/);
  ibm.set("ibmSeed", "4294967296");
  assert.equal(ibm.$("ibmSeed").closest(".field").querySelector(".error").textContent.includes("intero"), true);
  ibm.set("ibmSeed", "17");
  assert.equal(ibm.$("ibmShots").min, "1");
  assert.equal(ibm.$("ibmShots").max, "100000");
  assert.equal(ibm.$("ibmShots").step, "1");
  for (const shots of ["1", "100000"]) {
    ibm.set("ibmShots", shots);
    assert.equal(ibm.$("ibmShots").closest(".field").querySelector(".error").textContent, "");
    assert.match(ibm.$("cliPreview").textContent, new RegExp("--ibm-shots\\s+" + shots + "(?:\\s|$)"));
  }
  for (const shots of ["0", "100001", "1.5"]) {
    ibm.set("ibmShots", shots);
    assert.match(ibm.$("ibmShots").closest(".field").querySelector(".error").textContent, /intero tra 1 e 100000/);
  }
  ibm.set("misSolver", "dwave_simulated_annealing");
  assert.equal(ibm.$("ibmShots").disabled, true);
  assert.doesNotMatch(ibm.$("cliPreview").textContent, /--ibm-(shots|seed)/);
  await new Promise(resolve => ibm.w.setTimeout(resolve, 0));
  ibm.dom.window.close();
}

async function verifyFavorites() {
  // Old archives store flat option IDs; grouped options must remain restorable.
  const catalogApp = launch();
  const expectedGroups = {
    portfolio_mv: [["D-Wave", ["dwave_simulated_annealing"]], ["IBM", ["ibm_local_simulator", "ibm_cloud_qpu"]], ["Pasqal", ["pasqal_local", "pasqal_cloud_emulator"]], ["AWS", ["aws_braket_hybrid"]]],
    portfolio_sr: [],
    facility_location: [["D-Wave", ["dwave_simulated_annealing"]]],
  }[family];
  const solver = catalogApp.$("misSolver");
  assert.deepEqual(Array.from(solver.querySelectorAll("optgroup"), group => [group.label, Array.from(group.children, option => option.value)]), expectedGroups);
  if (family === "portfolio_sr") {
    assert.deepEqual(Array.from(solver.options, o => [o.value, o.textContent]), [["dwave_simulated_annealing", "D-Wave"]]);
    assert.equal(solver.value, "dwave_simulated_annealing");
    assert.match(catalogApp.$("cliPreview").textContent, /--mis-solver-id\s+dwave_simulated_annealing/);
    catalogApp.set("misNumReads", "15");
    catalogApp.set("maxRounds", "0");
    assert.equal(solver.disabled, true);
    assert.doesNotMatch(catalogApp.$("cliPreview").textContent, /--(?:mis-|ibm-|pasqal-)/);
    catalogApp.set("misNumReads", "");
    catalogApp.set("maxRounds", "1");
    catalogApp.set("misSolver", "ibm_local_simulator");
    assert.equal(catalogApp.$("copyCommand").disabled, true);
    assert.doesNotMatch(catalogApp.$("cliPreview").textContent, /--mis-solver-id/);
    catalogApp.set("misSolver", "dwave_simulated_annealing");
  } else {
    assert.equal(solver.options[0].value, "");
  }
  if (family === "facility_location") {
    assert.deepEqual(Array.from(solver.options, o => o.value), ["", "dwave_simulated_annealing"]);
    catalogApp.set("numReads", "15");
    catalogApp.set("rounds", "1");
    catalogApp.set("misSolver", "dwave_simulated_annealing");
    assert.match(catalogApp.$("cliPreview").textContent, /--mis-num-reads\s+15/);
    catalogApp.set("rounds", "0");
    assert.equal(solver.disabled, true);
    assert.equal(catalogApp.$("numReads").disabled, true);
    assert.doesNotMatch(catalogApp.$("cliPreview").textContent, /--mis-/);
  }
  if (family === "facility_location") catalogApp.set("instancePath", "instance.txt");
  catalogApp.save("Archivio precedente");
  const legacy = JSON.parse(catalogApp.store.get(key));
  await new Promise(resolve => catalogApp.w.setTimeout(resolve, 0));
  catalogApp.dom.window.close();
  if (family === "portfolio_sr") {
    for (const backend of ["ibm_local_simulator", "pasqal_local", "ibm_cloud_qpu", "pasqal_cloud_emulator", "aws_braket_hybrid"]) {
      legacy.entries[0].fields.misSolver = backend;
      legacy.entries[0].fields.runId = "incompatible-run";
      const raw = JSON.stringify(legacy);
      const stored = launch(new Map([[previousKey, raw]]));
      assert.equal(stored.$("loadFavorite").disabled, true);
      assert.equal(stored.$("importFavorites").disabled, false);
      stored.save("Nuovo preferito D-Wave");
      assert.equal(JSON.parse(stored.store.get(key)).entries[0].fields.misSolver, "dwave_simulated_annealing");
      assert.equal(stored.store.get(previousKey), raw);
      stored.dom.window.close();
      const imported = launch();
      const before = imported.$("cliPreview").textContent;
      await imported.importData(legacy);
      assert.match(imported.$("favoritesMessage").textContent, /Backend MIS incompatibile/);
      assert.equal(imported.$("cliPreview").textContent, before);
      assert.equal(imported.store.has(key), false);
      imported.dom.window.close();
    }
  }
  if (family === "portfolio_mv") {
    const source = launch();
    source.set("misSolver", "aws_braket_hybrid");
    source.set("braketDevice", "ionq");
    source.set("braketProfile", "user-virginia");
    source.set("braketS3Prefix", "favorites/braket");
    source.set("braketBudgetConfirmed", true);
    assert.match(source.$("cliPreview").textContent, /--action run.*--confirm-remote-submit/);
    source.save("Braket");
    const archive = JSON.parse(source.store.get(key));
    const entry = archive.entries[0];
    assert.equal(entry.command, "");
    assert.equal("braketBudgetConfirmed" in entry.fields, false);
    entry.command = source.$("cliPreview").textContent;
    source.dom.window.close();
    const restored = launch();
    await restored.importData(archive);
    assert.equal(JSON.parse(restored.store.get(key)).entries[0].command, "");
    restored.select(entry.name);
    restored.$("loadFavorite").click();
    assert.equal(restored.$("braketBudgetConfirmed").checked, false);
    assert.match(restored.$("cliPreview").textContent, /--action preflight.*--braket-profile user-virginia.*--braket-s3-prefix favorites\/braket/);
    assert.doesNotMatch(restored.$("cliPreview").textContent, /--run-id|--confirm-remote-submit/);
    restored.dom.window.close();
    const qpu = launch();
    qpu.set("maxRounds", "1");
    qpu.set("misSolver", "ibm_cloud_qpu");
    assert.equal(qpu.$("ibmDevice").disabled, false);
    assert.equal(qpu.$("ibmShots").placeholder, "1024");
    assert.equal(qpu.$("ibmSeed").disabled, true);
    assert.match(qpu.$("ibmDevice").closest(".field").querySelector(".error").textContent, /dispositivo/);
    qpu.set("ibmDevice", "ibm_test_device");
    const fieldError = id => qpu.$(id).closest(".field").querySelector(".error").textContent;
    assert.equal(qpu.$("ibmQaoaMaxiter").disabled, false);
    assert.equal(qpu.$("ibmQaoaReps").placeholder, "2");
    assert.match(fieldError("ibmQaoaMaxiter"), /obbligatorio/);
    assert.equal(qpu.$("copyCommand").disabled, true);
    assert.equal(qpu.$("saveFavorite").disabled, true);
    for (const id of ["ibmQaoaMaxiter", "ibmQaoaReps"]) {
      for (const value of ["0", "-1", "1.5", "1e309", "9007199254740992"]) {
        qpu.set(id, value);
        // Number controls sanitize unrepresentable numbers to empty.
        if (id === "ibmQaoaReps" && qpu.$(id).value === "") continue;
        assert.match(fieldError(id), /intero positivo/);
        assert.equal(qpu.$("copyCommand").disabled, true);
      }
      qpu.set(id, "1");
      assert.equal(fieldError(id), "");
    }
    qpu.set("ibmQaoaMaxiter", "7");
    qpu.set("ibmQaoaReps", "");
    qpu.set("ibmWaitTimeout", "-1");
    assert.match(qpu.$("ibmWaitTimeout").closest(".field").querySelector(".error").textContent, /maggiore o uguale/);
    qpu.set("ibmWaitTimeout", "0");
    qpu.set("ibmShots", "23");
    assert.equal(qpu.$("copyCommand").disabled, true);
    qpu.set("remoteSubmitConfirmed", true);
    const preview = qpu.$("cliPreview");
    assert.match(preview.textContent, /--mis-solver-id\s+ibm_cloud_qpu/);
    assert.match(preview.textContent, /--ibm-device\s+ibm_test_device/);
    assert.match(preview.textContent, /--ibm-wait-timeout-seconds\s+0/);
    assert.match(preview.textContent, /--ibm-shots\s+23/);
    assert.doesNotMatch(preview.textContent, /--ibm-seed/);
    assert.match(preview.textContent, /--ibm-qaoa-maxiter\s+7/);
    assert.doesNotMatch(preview.textContent, /--ibm-qaoa-reps/);
    assert.equal(qpu.$("copyCommand").disabled, false);
    qpu.set("ibmQaoaReps", "3");
    assert.equal(qpu.$("remoteSubmitConfirmed").checked, false);
    qpu.set("remoteSubmitConfirmed", true);
    assert.match(preview.textContent, /--ibm-qaoa-reps\s+3/);
    const warning = qpu.$("ibmQpuFields").textContent;
    assert.match(warning, /maxiter \+ 1/);
    assert.match(warning, /ciascuno.*shot/);
    assert.match(warning, /non riprende l'ottimizzatore/);
    qpu.save("QPU variazionale");
    const saved = JSON.parse(qpu.store.get(key)).entries.find(entry => entry.name === "QPU variazionale");
    assert.equal(saved.fields.ibmQaoaMaxiter, "7");
    assert.equal(saved.fields.ibmQaoaReps, "3");
    qpu.set("ibmQaoaMaxiter", "11");
    qpu.select("QPU variazionale");
    qpu.$("loadFavorite").click();
    assert.equal(qpu.$("ibmQaoaMaxiter").value, "7");
    assert.equal(qpu.$("remoteSubmitConfirmed").checked, false);
    qpu.set("remoteSubmitConfirmed", true);
    assert.match(preview.textContent, /--ibm-qaoa-reps\s+3/);
    qpu.set("misSolver", "ibm_local_simulator");
    assert.equal(qpu.$("ibmDevice").disabled, true);
    assert.equal(qpu.$("ibmQaoaMaxiter").disabled, true);
    assert.equal(qpu.$("ibmQaoaReps").disabled, true);
    assert.doesNotMatch(preview.textContent, /--ibm-(device|wait-timeout-seconds|qaoa-)/);
    qpu.set("misSolver", "dwave_simulated_annealing");
    assert.equal(qpu.$("ibmQpuFields").hidden, true);
    assert.equal(qpu.$("ibmQaoaMaxiter").disabled, true);
    assert.doesNotMatch(preview.textContent, /--ibm-/);
    qpu.set("misSolver", "ibm_cloud_qpu");
    qpu.set("maxRounds", "0");
    assert.equal(qpu.$("ibmWaitTimeout").disabled, true);
    assert.equal(qpu.$("ibmQaoaMaxiter").disabled, true);
    assert.equal(qpu.$("ibmQaoaReps").disabled, true);
    assert.doesNotMatch(preview.textContent, /--ibm-|ibm_cloud_qpu/);
    qpu.$("resetDefaults").click();
    assert.equal(qpu.$("ibmQaoaMaxiter").value, "");
    assert.equal(qpu.$("ibmQaoaReps").value, "");
    assert.deepEqual(qpu.errors, []);
    await new Promise(resolve => qpu.w.setTimeout(resolve, 0));
    qpu.dom.window.close();

    const preset = launch();
    for (const name of ["portfolio_500_classic", "portfolio_500_dwave"]) {
      const presetPath = path.join(root, "favorites", name + ".json");
      // Local presets are optional and are not distributed with the repository.
      if (!fs.existsSync(presetPath)) continue;
      const archive = JSON.parse(fs.readFileSync(presetPath, "utf8"));
      if (archive.version !== 2) continue;
      await preset.importData(archive);
      assert.match(preset.$("favoritesMessage").textContent, /Importati 1 preferiti/);
      preset.select(name);
      preset.$("loadFavorite").click();
      for (const [id, value] of Object.entries(archive.entries[0].fields)) {
        const field = preset.$(id);
        assert.equal(field.type === "checkbox" ? field.checked : field.value, value, id);
      }
      assert.equal(preset.$("cliPreview").textContent, archive.entries[0].command);
      assert.equal(preset.$("copyCommand").disabled, false);
    }
    preset.dom.window.close();
  }
  // Name proposals must behave identically in all three configurators.
  const names = launch();
  const initialRunId = names.$("runId").value;
  assert.equal(names.$("favoriteName").value, initialRunId);
  names.set("runId", "auto_one");
  assert.equal(names.$("favoriteName").value, "auto_one");
  names.set("runId", "auto_two");
  assert.equal(names.$("favoriteName").value, "auto_two");
  names.set("favoriteName", "Personalizzato");
  names.set("runId", "auto_three");
  assert.equal(names.$("favoriteName").value, "Personalizzato");
  names.set("favoriteName", "");
  assert.equal(names.$("favoriteName").value, "");
  names.set("runId", "auto_four");
  assert.equal(names.$("favoriteName").value, "auto_four");
  if (family === "facility_location") names.set("instancePath", "instance.txt");
  names.save("Nome salvato");
  names.select("Nome salvato");
  names.set("favoriteName", "Modificato dopo selezione");
  names.$("loadFavorite").click();
  assert.equal(names.$("favoriteName").value, "Nome salvato");
  names.set("runId", "after_load");
  assert.equal(names.$("favoriteName").value, "Nome salvato");
  names.$("resetDefaults").click();
  assert.equal(names.$("favoriteName").value, names.$("runId").value);
  names.set("runId", "after_reset");
  assert.equal(names.$("favoriteName").value, "after_reset");
  names.set("favoriteName", "Altro nome");
  names.$("resetDefaults").click();
  assert.equal(names.$("favoriteName").value, initialRunId);
  assert.deepEqual(names.errors, []);
  names.dom.window.close();

  const app = launch();
  const { $, w, set, save, select } = app;
  assert.ok($("favoritesPanel").closest("aside.summary"));
  assert.equal($("loadFavorite").disabled, true);
  assert.equal($("exportFavorites").disabled, true);
  set("runId", "favorite_run");
  if (family === "portfolio_sr") {
    set("lowerBound", "0.05");
    set("minSelectedAssets", "2");
    set("maxPositions", "5");
    set("edgeMode", "substitution_cliques");
    set("cliqueMaxDistance", "0.41");
    set("cliqueMaxSize", "5");
  }
  if (family === "portfolio_mv") set("numSourceMisCandidates", "5");
  if (family === "facility_location") set("instancePath", "data/example instance.txt");
  set(family === "facility_location" ? "rounds" : "maxRounds", "1");
  set("misSolver", "dwave_simulated_annealing");
  assert.equal($("copyCommand").disabled, false);
  w.document.querySelector('[data-format="multiline"]').click();
  const expected = $("cliPreview").textContent;
  const fieldValues = {};
  w.document.querySelectorAll("#configForm input[id], #configForm select[id], #configForm textarea[id]").forEach(field => {
    fieldValues[field.id] = field.type === "checkbox" ? field.checked : field.value;
  });
  save("Zeta"); save("Alfa");
  assert.deepEqual(Array.from($("favoritesList").options, option => option.value), ["Alfa", "Zeta"]);
  assert.equal(app.store.size, 1, "probe must be removed");
  const archive = JSON.parse(app.store.get(key));
  if (family === "facility_location") {
    const changedCatalog = launch(new Map(), "normal", [{label: "other.txt", path: "other.txt", facilities: 16}]);
    await changedCatalog.importData(archive);
    assert.match(changedCatalog.$("favoritesMessage").textContent, /Valore incompatibile: instancePath/);
    assert.equal(changedCatalog.store.has(key), false);
    assert.equal(changedCatalog.$("instancePath").value, "other.txt");
    const noCatalog = launch(new Map(), "normal", []);
    await noCatalog.importData(archive);
    assert.match(noCatalog.$("favoritesMessage").textContent, /Valore incompatibile: instancePath/);
    assert.equal(noCatalog.$("copyCommand").disabled, true);
    assert.equal(noCatalog.$("saveFavorite").disabled, true);
    changedCatalog.dom.window.close();
    noCatalog.dom.window.close();
  }
  const readable = launch(new Map(app.store), "readOnly");
  assert.equal(readable.$("favoritesList").options.length, 2);
  assert.equal(readable.$("exportFavorites").disabled, false);
  assert.match(readable.$("favoritesStorage").textContent, /solo in memoria/);
  readable.dom.window.close();
  assert.equal(Array.from(app.store.keys())[0], key, "only this configurator's key is written");
  assert.equal(archive.entries.length, 2);
  assert.equal(archive.entries[0].format, "multiline");
  set("runId", "changed");
  if (family === "portfolio_sr") {
    set("lowerBound", "0");
    set("minSelectedAssets", "");
    set("maxPositions", "");
  }
  w.document.querySelector('[data-format="inline"]').click();
  select("Alfa"); $("loadFavorite").click();
  assert.equal($("cliPreview").textContent, expected);
  Object.entries(fieldValues).forEach(([id, value]) => {
    assert.equal($(id).type === "checkbox" ? $(id).checked : $(id).value, value, id);
  });
  w.confirm = () => false;
  set("runId", "not_saved"); save("Alfa");
  assert.equal(JSON.parse(app.store.get(key)).entries[0].fields.runId, "favorite_run");
  select("Alfa"); $("deleteFavorite").click();
  assert.equal(JSON.parse(app.store.get(key)).entries.length, 2);
  w.confirm = () => true;
  save("Alfa");
  assert.equal(JSON.parse(app.store.get(key)).entries[0].fields.runId, "not_saved");
  select("Zeta"); $("deleteFavorite").click();
  assert.equal(JSON.parse(app.store.get(key)).entries.length, 1);
  $("resetDefaults").click();
  assert.equal(JSON.parse(app.store.get(key)).entries.length, 1);
  set("runId", "");
  save("Invalid");
  assert.equal(JSON.parse(app.store.get(key)).entries.length, 1);

  const reopened = launch(app.store);
  assert.equal(reopened.$("favoritesList").options[0].value, "Alfa");
  assert.notEqual(reopened.$("runId").value, "not_saved", "no automatic loading");
  await reopened.importData(archive);
  assert.deepEqual(Array.from(reopened.$("favoritesList").options, option => option.value), ["Alfa", "Alfa (2)", "Zeta"]);
  const before = app.store.get(key);
  if (family !== "portfolio_sr") {
    const obsolete = JSON.parse(JSON.stringify(archive));
    const fields = obsolete.entries[0].fields;
    fields[family === "facility_location" ? "budget" : "endToEndBudget"] = fields.maxEndToEndRuntime;
    delete fields.maxEndToEndRuntime;
    const stored = reopened.store.get(key);
    await reopened.importData(obsolete);
    assert.match(reopened.$("favoritesMessage").textContent, /rifiutata/);
    assert.equal(reopened.store.get(key), stored);
  }
  for (const invalid of ["{", { ...archive, family: "other" }, { ...archive, version: 99 },
    { ...archive, entries: [{ ...archive.entries[0], name: "x".repeat(161) }] },
    { ...archive, entries: [archive.entries[0], archive.entries[0]] },
    { ...archive, entries: [{ ...archive.entries[0], fields: {} }] },
    { ...archive, entries: [{ ...archive.entries[0], fields: { ...archive.entries[0].fields, misSolver: "unregistered_backend" } }] },
    { ...archive, entries: [{ ...archive.entries[0], fields: { ...archive.entries[0].fields, runId: false } }] }]) {
    await reopened.importData(invalid);
    assert.equal(app.store.get(key), before);
    assert.match(reopened.$("favoritesMessage").textContent, /rifiutata/);
  }
  const oversized = new reopened.w.File(["x".repeat(5 * 1024 * 1024 + 1)], "large.json");
  Object.defineProperty(reopened.$("favoritesFile"), "files", { configurable: true, value: [oversized] });
  reopened.$("favoritesFile").dispatchEvent(new reopened.w.Event("change"));
  assert.match(reopened.$("favoritesMessage").textContent, /5 MiB/);
  assert.equal(app.store.get(key), before);
  let exported;
  reopened.w.URL.createObjectURL = blob => { exported = blob; return "blob:test"; };
  reopened.w.URL.revokeObjectURL = () => {};
  reopened.w.HTMLAnchorElement.prototype.click = function () {
    assert.equal(this.download, "qreduce-favorites-" + family + ".json");
  };
  reopened.$("exportFavorites").click();
  const content = await new Promise(resolve => {
    const reader = new reopened.w.FileReader();
    reader.onload = () => resolve(JSON.parse(reader.result));
    reader.readAsText(exported);
  });
  assert.equal(content.entries.length, 3);
  const otherBrowser = launch();
  await otherBrowser.importData(content);
  assert.equal(JSON.parse(otherBrowser.store.get(key)).entries.length, 3);
  // The command is an opaque historical snapshot, not the source for loading.
  const snapshotArchive = JSON.parse(JSON.stringify(content));
  snapshotArchive.entries = [snapshotArchive.entries[0]];
  snapshotArchive.entries[0].command = "comando storico non corrispondente";
  const snapshot = launch();
  await snapshot.importData(snapshotArchive);
  snapshot.select(snapshotArchive.entries[0].name);
  snapshot.$("loadFavorite").click();
  assert.notEqual(snapshot.$("cliPreview").textContent, snapshotArchive.entries[0].command);
  assert.equal(JSON.parse(snapshot.store.get(key)).entries[0].command, snapshotArchive.entries[0].command);
  let snapshotBlob;
  snapshot.w.URL.createObjectURL = blob => { snapshotBlob = blob; return "blob:snapshot"; };
  snapshot.w.URL.revokeObjectURL = () => {};
  snapshot.w.HTMLAnchorElement.prototype.click = () => {};
  snapshot.$("exportFavorites").click();
  const snapshotExport = await new Promise(resolve => {
    const reader = new snapshot.w.FileReader();
    reader.onload = () => resolve(JSON.parse(reader.result));
    reader.readAsText(snapshotBlob);
  });
  assert.equal(snapshotExport.entries[0].command, snapshotArchive.entries[0].command);
  snapshot.dom.window.close();
  const incompatible = { ...archive, version: 1 };
  const oldFormat = launch();
  await oldFormat.importData(incompatible);
  assert.match(oldFormat.$("favoritesMessage").textContent, /versione.*incompatibile/);
  assert.equal(oldFormat.store.has(key), false);
  oldFormat.dom.window.close();
  if (family === "portfolio_mv") {
    otherBrowser.set("numSourceMisCandidates", "7");
    otherBrowser.select("Zeta");
    otherBrowser.$("loadFavorite").click();
    assert.equal(otherBrowser.$("numSourceMisCandidates").value, "5");
    assert.match(otherBrowser.$("cliPreview").textContent, /--num-source-mis-candidates\s+5/);

    // Removed solvers are rejected by generic select validation, without migration.
    const legacyArchive = JSON.parse(JSON.stringify(archive));
    legacyArchive.entries[0].fields.misSolver = "pasqal_qpu";
    const historicalArchive = JSON.parse(JSON.stringify(legacyArchive));
    historicalArchive.entries[0].fields.pasqalQpuDevice = "old-device";
    historicalArchive.entries[0].fields.pasqalQpuShots = "100";
    const historical = launch();
    await historical.importData(historicalArchive);
    assert.match(historical.$("favoritesMessage").textContent, /rifiutata/);
    assert.equal(historical.store.has(key), false);
    historical.dom.window.close();
    const original = JSON.stringify(legacyArchive);
    const rejectedImport = launch(new Map([[key, before]]));
    await rejectedImport.importData(legacyArchive);
    assert.match(rejectedImport.$("favoritesMessage").textContent, /rifiutata.*(?:misSolver|Backend MIS incompatibile)/);
    assert.equal(rejectedImport.store.get(key), before);
    assert.equal(JSON.stringify(legacyArchive), original);
    rejectedImport.dom.window.close();

    const legacyStore = new Map([[key, original]]);
    const rejectedStorage = launch(legacyStore);
    assert.match(rejectedStorage.$("favoritesStorage").textContent, /incompatibile.*(?:misSolver|Backend MIS incompatibile)/);
    assert.equal(rejectedStorage.$("saveFavorite").disabled, true);
    assert.equal(rejectedStorage.$("importFavorites").disabled, true);
    rejectedStorage.save("Non salvare");
    assert.equal(legacyStore.get(key), original);
    assert.deepEqual(rejectedStorage.errors, []);
    rejectedStorage.dom.window.close();

    const concurrentStore = new Map([[key, before]]);
    const concurrent = launch(concurrentStore);
    concurrentStore.set(key, original);
    concurrent.save("Non salvare");
    assert.match(concurrent.$("favoritesMessage").textContent, /incompatibile.*misSolver/);
    assert.equal(concurrentStore.get(key), original);
    assert.equal(concurrent.$("favoritesList").options.length, 3);
    concurrent.dom.window.close();

    // Compatibility must not allow arbitrary missing or unknown fields.
    for (const invalidFields of [
      { ...archive.entries[0].fields, unexpected: "value" },
      Object.fromEntries(Object.entries(archive.entries[0].fields).filter(([id]) =>
        id !== "numSourceMisCandidates" && id !== "runId")),
      { ...archive.entries[0].fields, numSourceMisCandidates: false },
    ]) {
      const invalid = { ...archive, entries: [{ ...archive.entries[0], fields: invalidFields }] };
      const rejected = launch();
      await rejected.importData(invalid);
      assert.match(rejected.$("favoritesMessage").textContent, /rifiutata/);
      assert.equal(rejected.store.has(key), false);
      rejected.dom.window.close();
    }
  }

  const memory = launch(new Map(), "unavailable");
  memory.set("runId", "memory");
  if (family === "facility_location") memory.set("instancePath", "instance.txt");
  memory.save("Memory");
  assert.match(memory.$("favoritesStorage").textContent, /solo in memoria/);
  assert.equal(memory.$("exportFavorites").disabled, false);
  const corruptedStore = new Map([[key, "broken"]]);
  const corrupted = launch(corruptedStore);
  assert.equal(corrupted.$("saveFavorite").disabled, true);
  assert.equal(corrupted.$("importFavorites").disabled, true);
  assert.equal(corruptedStore.get(key), "broken");
  otherBrowser.failWrites();
  otherBrowser.save("Quota");
  assert.match(otherBrowser.$("favoritesStorage").textContent, /Scrittura non riuscita/);
  assert.equal(otherBrowser.$("favoritesList").options.length, 4);

  // A second window must not silently overwrite changes made after it opened.
  app.set("runId", "valid_again");
  if (family !== "facility_location") app.set("misSolver", "dwave_simulated_annealing");
  else app.set("instancePath", "instance.txt");
  app.save("Stale");
  assert.match(app.$("favoritesMessage").textContent, /altra finestra/);
  assert.equal(app.store.get(key), before);
  const tooLarge = launch();
  tooLarge.set("runId", "large");
  if (family === "facility_location") tooLarge.set("instancePath", "instance.txt");
  tooLarge.set("outputRoot", "x".repeat(3 * 1024 * 1024));
  tooLarge.save("Too large");
  assert.match(tooLarge.$("favoritesMessage").textContent, /oltre 5 MiB/);
  assert.equal(tooLarge.store.has(key), false);
  // Flush pending validation/favorites observers before destroying the DOM.
  await new Promise(resolve => tooLarge.w.setTimeout(resolve, 0));
  tooLarge.dom.window.close();
  for (const instance of [app, reopened, otherBrowser, memory, corrupted]) {
    assert.deepEqual(instance.errors, []);
    instance.dom.window.close();
  }
  console.log(JSON.stringify({ family, success: true }));
}
main().catch(error => { console.error(error); process.exit(1); });