/* Compare validated Facility Location run summaries, without invoking solvers. */
(() => {
  "use strict";
  const panel = document.getElementById("comparisonPanel");
  if (!panel) return;

  const runs = Array.isArray(window.QReduceFacilityLocationRuns) ? window.QReduceFacilityLocationRuns : [];
  const format = new Intl.NumberFormat("it-IT", { maximumFractionDigits: 3 });
  const number = value => Number.isFinite(value) && value >= 0;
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

  function counts(run, kind) {
    const before = run[`original_${kind}`];
    const after = run[`residual_${kind}`];
    return Number.isInteger(before) && Number.isInteger(after) && after >= 0 && before >= after ? [before, after] : null;
  }

  function reduction(run, kind) {
    const pair = counts(run, kind);
    if (!pair) return "—";
    const [before, after] = pair;
    return `${before} → ${after}${before ? ` (${display(100 * (after - before) / before, "%")})` : ""}`;
  }

  function judgment(baseline, reduced) {
    const unavailable = reason => `Giudizio non disponibile: ${reason}.`;
    if (reduced.role === "attempted") return unavailable("riduzione tentata, ma nessuna riduzione effettiva verificata");
    if (baseline.role !== "baseline" || reduced.role !== "reduced") return unavailable("ruoli dei run non confermati");
    if (!hash(baseline.instance_hash) || baseline.instance_hash !== reduced.instance_hash) return unavailable("istanze diverse o hash mancante");
    if (typeof baseline.formulation !== "string" || !baseline.formulation.trim() || baseline.formulation !== reduced.formulation) return unavailable("formulazioni diverse o mancanti");
    if (baseline.postcheck_passed !== true || reduced.postcheck_passed !== true) return unavailable("post-check non superato da entrambi i run");
    if (![baseline, reduced].every(run => number(run.objective) && number(run.end_to_end_seconds) &&
        Number.isInteger(run.open_facilities) && run.open_facilities >= 0 &&
        counts(run, "binary_free") && counts(run, "continuous_free"))) return unavailable("metriche mancanti o non valide");
    if (!["binary_free", "continuous_free"].some(kind => {
      const [before, after] = counts(reduced, kind);
      return after < before;
    })) return unavailable("nessuna riduzione effettiva verificata");

    const objectiveDelta = reduced.objective - baseline.objective;
    const objectivePercent = QReduceCommon.formatObjectivePercent(
      baseline.objective === 0 ? null : objectiveDelta / Math.abs(baseline.objective) * 100,
    ) ?? "percentuale non disponibile";
    const timeDelta = reduced.end_to_end_seconds - baseline.end_to_end_seconds;
    const tolerance = 1e-6 * Math.max(1, baseline.objective, reduced.objective);
    const cost = Math.abs(objectiveDelta) <= tolerance ? "costo equivalente entro la tolleranza" :
      objectiveDelta > 0 ? "costo maggiore" : "costo minore";
    return `Rispetto alla baseline: ${cost} (variazione ${display(objectiveDelta)}; ${objectivePercent}); ` +
      `variazione del tempo end-to-end ${seconds(timeDelta)}.`;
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
    const wrap = append(result, "div");
    wrap.className = "comparison-table-wrap";
    const table = append(wrap, "table");
    const header = append(append(table, "thead"), "tr");
    for (const label of ["Metrica", baseline.id, reduced.id]) append(header, "th", label).scope = "col";
    const body = append(table, "tbody");
    const rows = [
      ["Post-check", run => run.postcheck_passed ? "Superato" : "Non superato"],
      ["Costo verificato", run => display(run.postcheck_passed === true ? run.objective : null)],
      ["Sedi aperte", run => display(run.postcheck_passed === true ? run.open_facilities : null)],
      ["Binarie libere", run => reduction(run, "binary_free")],
      ["Continue libere", run => reduction(run, "continuous_free")],
      ["Tempo end-to-end della pipeline", run => seconds(run.end_to_end_seconds)],
      ["Riferimento OR-Library", run => display(run.reference)],
    ];
    for (const [label, value] of rows) {
      const row = append(body, "tr");
      append(row, "th", label).scope = "row";
      for (const run of [baseline, reduced]) append(row, "td", value(run));
    }
    append(result, "p", judgment(baseline, reduced));
    append(result, "p", "Durate e differenze sono arrotondate al secondo dopo il calcolo.").className = "help";
    renderGraphRounds(result, reduced);
  }

  render();
})();