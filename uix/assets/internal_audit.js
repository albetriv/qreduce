/** Configuratore CLI per qreduce.experiments.internal_audit. */
(function () {
  "use strict";

  const C = QReduceCommon;
  const $ = C.$;
  const dwave = "dwave_simulated_annealing";
  const instances = new Map();
  const instanceHelp = "Catalogo istanze mancante o vuoto. Dalla root del repository esegui " +
    "poetry run python -m qreduce.experiments.internal_audit --action catalog-instances, poi ricarica la pagina.";

  // [ID, CLI flag, min, max, integer, CLI default]. Empty optional fields use CLI defaults.
  const commonNumbers = [
    ["seed", "--seed", -Infinity, Infinity, true, 7],
    ["maxEndToEndRuntime", "--max-end-to-end-runtime-seconds", 0, Infinity],
    ["classicalTimeLimit", "--classical-time-limit-seconds", 0, Infinity],
  ];
  const reductionNumbers = [
    ["minItems", "--candidate-domain-min-items", 0, Infinity, true],
    ["maxItems", "--candidate-domain-max-items", 0, Infinity, true],
    ["targetBinary", "--target-binary-variables", 0, Infinity, true],
    ["numSourceMisCandidates", "--num-source-mis-candidates", 1, Infinity, true],
    ["minReductionRatio", "--min-reduction-ratio", 0, 1, false, 0.1],
  ];
  const graphNumbers = [
    ["overlapThreshold", "--overlap-threshold", Number.MIN_VALUE, 1, false, 0.5],
  ];
  const dwaveNumbers = [
    ["numReads", "--mis-num-reads", 1, Infinity, true],
    ["numSweeps", "--mis-num-sweeps", 1, Infinity, true],
  ];
  const recoveryPolicies = [
    ["recoveryDomainTooSmall", "--recovery-policy-on-domain-too-small"],
    ["recoveryInfeasible", "--recovery-policy-on-infeasible"],
  ];

  function populateInstances() {
    const catalog = window.QReduceInternalAuditInstances;
    if (Array.isArray(catalog)) {
      for (const entry of catalog) {
        if (entry && typeof entry.id === "string" && entry.id.trim() &&
            typeof entry.path === "string" && /^data\/benchmarks\/or_library\/set_covering\/[^/\\]+\.txt$/.test(entry.path) &&
            Number.isSafeInteger(entry.areas) && entry.areas > 0 &&
            Number.isSafeInteger(entry.interventions) && entry.interventions > 0) {
          const format = new Intl.NumberFormat("it-IT", {useGrouping: "always"});
          const file = entry.path.split("/").pop();
          const label = `${file} — ${format.format(entry.areas)} aree, ${format.format(entry.interventions)} interventi`;
          instances.set(entry.path, {label, interventions: entry.interventions});
        }
      }
    }
    const select = $("instancePath");
    for (const [path, {label}] of instances) {
      const option = new Option(label, path);
      option.defaultSelected = !select.options.length;
      select.add(option);
    }
    select.disabled = !instances.size;
  }

  function setCardEnabled(id, enabled) {
    $(id).querySelectorAll("input, select").forEach(field => { field.disabled = !enabled; });
  }

  function update() {
    const rounds = C.number("rounds");
    const reduced = rounds > 0;
    const usesDwave = reduced && $("misSolver").value === dwave;
    const recovering = reduced && recoveryPolicies.some(([id]) => $(id).value !== "fail");
    const numbers = commonNumbers.concat(reduced ? [...graphNumbers, ...reductionNumbers] : [], usesDwave ? dwaveNumbers : []);

    $("graphBaselineNote").style.display = reduced ? "none" : "";
    $("graphPolicyCard").style.opacity = reduced ? "1" : "0.6";
    setCardEnabled("graphPolicyCard", reduced);
    setCardEnabled("domainCard", reduced);
    setCardEnabled("recoveryCard", reduced);
    $("maxRecovery").disabled = !recovering;
    $("misSolver").disabled = !reduced;
    $("misParamsCard").hidden = !usesDwave;
    setCardEnabled("misParamsCard", usesDwave);
    const chain = C.chainStrengthState(reduced, usesDwave);
    C.updateChainStrengthControls(chain);

    if (typeof QReduceSolverInfo !== "undefined") {
      QReduceSolverInfo.renderMisPanel("misSolverInfoContainer", $("misSolver").value, {
        reductionActive: reduced,
        embeddingProfile: $("embeddingProfile").value,
      });
      QReduceSolverInfo.renderClassicalPanel("classicalSolverInfoContainer", $("solver").value);
    }

    C.clearErrors($("configForm"));
    let valid = true;
    function require(id, condition, message) {
      if (condition) return;
      C.setError(id, message);
      valid = false;
    }

    const path = $("instancePath").value;
    const instance = instances.get(path);
    const runId = C.value("runId");
    require("instancePath", Boolean(instance), instances.size ? "Seleziona un’istanza dal catalogo." : instanceHelp);
    require("runId", /^[^\s/\\]+$/.test(runId) && ![".", ".."].includes(runId),
      "Inserisci un ID del run senza spazi né separatori di percorso.");
    require("rounds", Number.isSafeInteger(rounds) && rounds >= 0, "Inserisci un intero >= 0.");
    require("misSolver", !reduced || usesDwave, "Seleziona un backend MIS (solo D-Wave locale).");
    require("misChainStrength", chain.valid, "Inserisci un valore finito e strettamente positivo.");

    for (const [id, , min, max, integer] of numbers) {
      const value = C.number(id);
      require(id, !$(id).validity.badInput && (value === null ||
        (Number.isFinite(value) && (!integer || Number.isSafeInteger(value)) && value >= min && value <= max)),
      "Inserisci un valore numerico valido per questo campo.");
    }
    const minItems = C.number("minItems") ?? 1;
    const maxItems = C.number("maxItems");
    $("maxItems").placeholder = instance ? String(instance.interventions) : "Totale interventi";
    if (reduced && maxItems !== null) {
      require("maxItems", maxItems >= minItems, "Il massimo deve essere almeno pari al minimo.");
      if (instance) require("maxItems", maxItems <= instance.interventions,
        `Il massimo non può superare ${instance.interventions} interventi.`);
    } else if (reduced && instance) {
      require("minItems", minItems <= instance.interventions,
        `Il minimo non può superare il massimo implicito (${instance.interventions} interventi).`);
    }
    const attempts = C.number("maxRecovery");
    require("maxRecovery", !recovering || (Number.isSafeInteger(attempts) && attempts >= 1),
      "Il recovery richiede almeno un tentativo.");

    const exportPath = C.value("modelExportPath");
    $("modelExportPath").disabled = !C.bool("modelExport");
    require("modelExportPath", !C.bool("modelExport") || !exportPath || /\.(lp|mps)$/i.test(exportPath),
      "Il percorso deve terminare in .lp o .mps.");

    if (valid) {
      const args = [{flag: "--action", value: "run"}, {flag: "--run-id", value: runId}];
      function add(flag, value) { args.push({flag, value}); }
      const root = C.value("outputRoot");
      const log = C.value("logConfig");
      const solver = $("solver").value;
      if (root && root !== "outputs/internal_audit") add("--output-root", root);
      if (log) add("--log-config", log);
      add("--instance", path);
      function emitNumbers(specs) {
        for (const [id, flag, , , , defaultValue] of specs) {
          const value = C.number(id);
          if (value !== null && value !== defaultValue) add(flag, value);
        }
      }
      emitNumbers(commonNumbers.slice(0, 1)); // Model: seed.
      if (reduced) {
        emitNumbers(graphNumbers);
        add("--max-reduction-rounds", rounds);
        emitNumbers(reductionNumbers);
      }
      if (C.bool("protectAll")) args.push({flag: "--protect-all", value: true, isFlag: true});
      emitNumbers(commonNumbers.slice(1, 2)); // Pipeline time limit.
      if (reduced) {
        add("--mis-solver-id", dwave);
        emitNumbers(dwaveNumbers);
        const profile = $("embeddingProfile").value;
        if (profile !== "none") add("--mis-embedding-profile", profile);
        if (chain.manual) add("--mis-chain-strength", chain.strength);
      }
      if (solver !== "scip") add("--classical-solver-id", solver);
      emitNumbers(commonNumbers.slice(2)); // Classical time limit.
      if (reduced) {
        for (const [id, flag] of recoveryPolicies) {
          if ($(id).value !== "fail") add(flag, $(id).value);
        }
        if (recovering) add("--max-recovery-attempts", attempts);
      }
      if (C.bool("modelExport")) args.push({flag: "--model-export", value: true, isFlag: true});
      if (C.bool("modelExport") && exportPath) add("--model-export-path", exportPath);
      $("cliPreview").textContent = C.buildCommand(
        "poetry run python -m qreduce.experiments.internal_audit", args, C.getFormat());
    } else {
      $("cliPreview").textContent = instances.size ? "Configurazione non valida: correggi i campi evidenziati." : instanceHelp;
    }

    $("summaryRunId").textContent = runId || "run ID mancante";
    $("summaryInstance").textContent = instance?.label || "—";
    $("summaryMode").textContent = rounds === 1 ? "single-pass" : rounds > 1 ? "multi-round" : "baseline";
    $("summaryReduction").textContent = (rounds ?? "—") + (rounds === 1 ? " round" : " rounds");
    $("summarySolver").textContent = $("solver").value;
    const runtime = C.number("maxEndToEndRuntime") ?? 60;
    $("summaryRuntime").textContent = runtime === 0 ? "Illimitato" : runtime + " s";
    C.updateValidationBadge(valid);
    C.updateValidationStatus(valid);
    C.setButtonsEnabled(valid, ["copyCommand"]);
  }

  document.addEventListener("DOMContentLoaded", function () {
    const form = $("configForm");
    populateInstances();
    form.addEventListener("input", update);
    form.addEventListener("change", update);
    C.setupTabs();
    C.setupFormatSelector(update);
    C.initTooltips();
    update();

    const favorites = C.setupFavorites("internal_audit", update);
    $("copyCommand").addEventListener("click", function () {
      update();
      if (!$("copyCommand").disabled) C.copy($("cliPreview").textContent, "Comando CLI copiato negli appunti.");
    });
    $("resetDefaults").addEventListener("click", function () {
      form.reset();
      if (favorites) favorites.resetNameTracking();
      update();
      C.toast("Ripristinati i default di audit interni.");
    });
  }, {once: true});
})();