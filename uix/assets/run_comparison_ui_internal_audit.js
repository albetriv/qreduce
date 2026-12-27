/* Compare validated audit interni run summaries, without invoking solvers. */
(() => {
  "use strict";
  const panel = document.getElementById("comparisonPanel");
  if (!panel) return;

  const runs = Array.isArray(window.QReduceInternalAuditRuns) ? window.QReduceInternalAuditRuns : [];
  const format = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 3 });
  const display = (value, suffix = "") => Number.isFinite(value) ? format.format(value) + suffix : "—";
  const hash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  const refreshCommand = "poetry run python -m qreduce.experiments.internal_audit --action catalog-runs";

  function append(parent, tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    parent.append(node);
    return node;
  }

  function normalize(run) {
    const counts = stage => Object.fromEntries(["binary_free", "integer_free", "continuous_free"].map(kind => [kind, run[`${stage}_${kind}`]]));
    return {id: run.id, role: run.role, metric: "cost",
      // Historic catalogs only projected a verified cost for minimization.
      sense: Object.hasOwn(run, "objective_sense") ? run.objective_sense : "minimize",
      quality: Number.isFinite(run.objective) && run.objective >= 0 && run.postcheck_passed === true ? run.objective : null,
      verified: run.postcheck_passed === true, original: counts("original"), residual: counts("residual"),
      solver: QReduceComparisonMetrics.classicalPhase(run.classical_result)};
  }

  function identityReason(baseline, reduced) {
    if (!hash(baseline.instance_hash) || baseline.instance_hash !== reduced.instance_hash) return "facility_hash";
    if (typeof baseline.formulation !== "string" || !baseline.formulation.trim() || baseline.formulation !== reduced.formulation) return "facility_formulation";
    return null;
  }

  const heading = append(panel, "div");
  heading.className = "section-head";
  const title = append(heading, "div");
  append(title, "h2", "Confronto tra run");
  const hint = append(panel, "p", "Per aggiornare il catalogo esegui dalla root del repository e ricarica questa pagina: ");
  hint.className = "help";
  const command = append(hint, "code");
  const outputRoot = document.getElementById("outputRoot");
  function updateRefreshCommand() {
    const root = outputRoot.value.trim();
    const args = root && root !== "outputs/internal_audit"
      ? [{flag: "--output-root", value: root}] : [];
    command.textContent = QReduceCommon.buildCommand(refreshCommand, args, "inline");
  }
  outputRoot.addEventListener("input", updateRefreshCommand);
  outputRoot.addEventListener("change", updateRefreshCommand);
  document.querySelector('[data-tab="comparisonPanel"]').addEventListener("click", updateRefreshCommand);
  updateRefreshCommand();
  const selectors = append(panel, "div");
  selectors.className = "grid";

  function selector(label, roles, id) {
    const container = append(selectors, "div");
    const caption = append(container, "label", label);
    caption.htmlFor = id;
    const select = append(container, "select");
    select.id = id;
    const choices = runs.filter(run => roles.includes(run?.role) && typeof run.id === "string");
    append(select, "option", choices.length ? "Seleziona un run" : "Nessun run disponibile").value = "";
    for (const [index, run] of choices.entries()) {
      const label = run.role === "attempted" ? `${run.id} — riduzione tentata` : run.id;
      append(select, "option", label).value = String(index);
    }
    select.disabled = !choices.length;
    select.addEventListener("change", render);
    return () => select.value === "" ? null : choices[Number(select.value)];
  }

  const getBaseline = selector("Baseline", ["baseline"], "comparisonBaseline");
  const getReduced = selector("Run con riduzione", ["reduced", "attempted"], "comparisonReduced");
  const result = append(panel, "div");
  result.id = "comparisonResult";
  result.setAttribute("aria-live", "polite");

  function render() {
    result.replaceChildren();
    const baseline = getBaseline();
    const reduced = getReduced();
    if (!baseline || !reduced) {
      append(result, "p", runs.length ? "Seleziona una baseline e un run con riduzione." : "Catalogo dei run mancante o vuoto.");
      return;
    }
    if (identityReason(baseline, reduced)) {
      append(result, "p", "Confronto non disponibile: istanze o formulazioni diverse, oppure hash mancante.");
      return;
    }
    const a = normalize(baseline), b = normalize(reduced);
    QReduceComparisonSummary.render(result, QReduceComparisonMetrics.compare(a, b, null));
    const details = append(result, "details");
    details.className = "card comparison-technical";
    append(details, "summary", "Dettagli tecnici");
    const wrap = append(details, "div");
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", "Metriche dei run audit interni");
    wrap.className = "comparison-table-wrap";
    const table = append(wrap, "table");
    const header = append(append(table, "thead"), "tr");
    for (const label of ["Metrica", baseline.id, reduced.id]) append(header, "th", label).scope = "col";
    const body = append(table, "tbody");
    const countsText = (run, kind) => [run[`original_${kind}`], run[`residual_${kind}`]].map(displayCount).join(" → ");
    const displayCount = value => display(Number.isInteger(value) && value >= 0 ? value : null);
    const time = value => Number.isFinite(value) ? QReduceComparisonSummary.timeNumber(value) : "—";
    const rows = [
      ["Post-check", run => run.postcheck_passed ? "Superato" : "Non superato"],
      ["Costo verificato", run => display(run.postcheck_passed === true ? run.objective : null)],
      ["Interventi selezionati", run => run.postcheck_passed && Array.isArray(run.selected_audits) ? display(run.selected_audits.length) : "—"],
      ["Copertura (aree coperte / obbligatorie)", run => run.postcheck_passed ? `${display(run.covered_areas)} / ${display(run.areas)}` : "—"],
      ["Binarie libere", run => countsText(run, "binary_free")],
      ["Tempo end-to-end della pipeline", run => time(run.end_to_end_seconds)],
      ["Tempo solver", run => time(run.classical_result?.runtime_seconds)],
      ["Stato run", run => run.status ?? "—"],
      ["Status solver", run => run.classical_result?.classical_solver_status ?? "—"],
      ["Gap solver sul modello risolto", run => QReduceComparisonSummary.number(run.classical_result?.gap)],
      ["Tentativi di recovery", run => display(run.recovery_attempts?.length)],
      ["Diagnosi", run => run.diagnostic ?? run.terminal_reason ?? "—"],
      ["Ottimo di riferimento pubblicato", run => display(run.reference)],
      ["Differenza dall’ottimo di riferimento", run => display(run.difference_from_reference)],
    ];
    for (const [label, value] of rows) {
      const row = append(body, "tr");
      append(row, "th", label).scope = "row";
      for (const run of [baseline, reduced]) append(row, "td", value(run));
    }
    append(details, "p", "Il gap riguarda il modello risolto, non certifica il problema originale.").className = "help";
    for (const run of [baseline, reduced]) {
      if (!run.postcheck_passed || !Array.isArray(run.selected_audits)) continue;
      const plan = append(result, "details");
      plan.className = "card comparison-technical";
      append(plan, "summary", `Piano verificato — ${run.id}`);
      append(plan, "p", run.selected_audits.join(", "));
    }
  }

  render();
})();