/* Compare validated Facility Location run summaries, without invoking solvers. */
(() => {
  "use strict";
  const panel = document.getElementById("comparisonPanel");
  if (!panel) return;

  const runs = Array.isArray(window.QReduceFacilityLocationRuns) ? window.QReduceFacilityLocationRuns : [];
  const format = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 3 });
  const display = (value, suffix = "") => Number.isFinite(value) ? format.format(value) + suffix : "—";
  const seconds = value => Number.isFinite(value) ? display(Math.round(value) || 0, " s") : "—";
  const hash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  const refreshCommand = "poetry run python -m qreduce.experiments.facility_location.catalog runs";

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
  append(hint, "code", refreshCommand);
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

  function renderGraphRounds(parent, reduced) {
    const section = append(parent, "section");
    section.className = "card comparison-card";
    append(section, "h3", "Grafo della riduzione");
    append(section, "p", "Baseline: non applicabile (nessuna riduzione).").className = "help";
    const rounds = Array.isArray(reduced.graph_rounds) ? reduced.graph_rounds : [];
    if (!rounds.length) {
      QReduceCommon.renderMwisGraph(section, null, {headingTag: "h4"});
      return;
    }

    const label = append(section, "label", "Round");
    label.htmlFor = "comparisonGraphRound";
    const select = append(section, "select");
    select.id = label.htmlFor;
    for (const [index, round] of rounds.entries()) {
      append(select, "option", `Round ${round.index}`).value = String(index);
    }
    const content = append(section, "div");
    function showRound() {
      content.replaceChildren();
      QReduceCommon.renderMwisGraph(content, rounds[Number(select.value)]?.graph, {headingTag: "h4"});
    }
    select.addEventListener("change", showRound);
    showRound();
  }

  function render() {
    result.replaceChildren();
    const baseline = getBaseline();
    const reduced = getReduced();
    if (!baseline || !reduced) {
      append(result, "p", runs.length ? "Seleziona una baseline e un run con riduzione." : "Catalogo dei run mancante o vuoto.");
      return;
    }
    const a = normalize(baseline), b = normalize(reduced);
    QReduceComparisonSummary.render(result, QReduceComparisonMetrics.compare(a, b, identityReason(baseline, reduced)));
    const details = append(result, "details");
    details.className = "card comparison-technical";
    append(details, "summary", "Dettagli tecnici");
    const wrap = append(details, "div");
    wrap.tabIndex = 0;
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", "Metriche dei run Facility Location");
    wrap.className = "comparison-table-wrap";
    const table = append(wrap, "table");
    const header = append(append(table, "thead"), "tr");
    for (const label of ["Metrica", baseline.id, reduced.id]) append(header, "th", label).scope = "col";
    const body = append(table, "tbody");
    const countsText = (run, kind) => [run[`original_${kind}`], run[`residual_${kind}`]].map(displayCount).join(" → ");
    const displayCount = value => display(Number.isInteger(value) && value >= 0 ? value : null);
    const limit = run => run.classical_result?.effective_solver_parameters?.time_limit_seconds;
    const rows = [
      ["Post-check", run => run.postcheck_passed ? "Superato" : "Non superato"],
      ["Costo verificato", run => display(run.postcheck_passed === true ? run.objective : null)],
      ["Sedi aperte", run => display(run.postcheck_passed === true ? run.open_facilities : null)],
      ["Binarie libere", run => countsText(run, "binary_free")],
      ["Intere libere", run => countsText(run, "integer_free")],
      ["Continue libere", run => countsText(run, "continuous_free")],
      ["Tempo end-to-end della pipeline", run => seconds(run.end_to_end_seconds)],
      ["Status solver", run => run.classical_result?.classical_solver_status ?? "—"],
      ["Gap solver", run => QReduceComparisonSummary.number(run.classical_result?.gap)],
      ["Modello risolto (status e gap)", run => run.role === "baseline" ? "Problema completo" :
        run.role === "reduced" ? "Residuo" : "Modello finale non verificabile"],
      ["Limite temporale solver configurato", run => QReduceComparisonSummary.limit(run.configured_solver_time_limit_seconds, {zeroIsUnlimited: true})],
      ["Limite temporale solver effettivo", run => QReduceComparisonSummary.limit(limit(run))],
      ["Riferimento OR-Library", run => display(run.reference)],
    ];
    for (const [label, value] of rows) {
      const row = append(body, "tr");
      append(row, "th", label).scope = "row";
      for (const run of [baseline, reduced]) append(row, "td", value(run));
    }
    append(details, "p", "Il tempo end-to-end è arrotondato al secondo. Il gap riguarda il modello risolto, non certifica il problema originale.").className = "help";
    renderGraphRounds(result, reduced);
  }

  render();
})();