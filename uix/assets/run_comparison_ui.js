/* Presentation of comparison data as text, never HTML. */
(function () {
  'use strict';
  const inputs = [document.getElementById('comparison-a'), document.getElementById('comparison-b')];
  if (!inputs[0] || !inputs[1]) return;
  const status = document.getElementById('comparison-status'), report = document.getElementById('comparison-report');
  const swap = document.getElementById('comparison-swap');
  const refresh = document.getElementById('comparison-refresh');
  const runs = [null, null], names = ['', ''], versions = [0, 0];
  const catalog = new Map();
  const missing = 'Dato non registrato';
  const fmt = v => v == null ? missing : typeof v === 'number' ? (Number.isFinite(v) ? String(Number(v.toFixed(8))) : missing) : typeof v === 'boolean' ? (v ? 'Sì' : 'No') : String(v);
  function el(parent, tag, text) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; parent.appendChild(e); return e; }
  function facts(parent, rows) {
    const list = el(parent, 'dl'); list.className = 'comparison-facts';
    for (const [label, value] of rows) {
      const pair = el(list, 'div');
      el(pair, 'dt', label);
      el(pair, 'dd', value);
    }
  }
  function note(parent, text) { el(parent, 'p', text).className = 'comparison-note'; }
  function dashboard(parent, r) {
    const d = r.dashboard;
    const card = (host, title) => { const section = el(host, 'section'); section.className = 'card comparison-card'; el(section, 'h3', title); return section; };
    const grid = el(parent, 'div'); grid.className = 'comparison-grid';
    QReduceComparisonSummary.render(grid, d.summary);
    if (r.warnings.length) { const warnings = card(grid, 'Avvisi'); const list = el(warnings, 'ul'); r.warnings.forEach(w => el(list, 'li', w)); }
    function bar(host, parts, total) {
      if (total == null || total < 0 || parts.some(p => p.value == null || p.value < 0)) { el(host, 'p', 'Dati del grafico non disponibili.'); return; }
      const chart = el(host, 'div'); chart.className = 'comparison-bar'; chart.setAttribute('role', 'img'); chart.setAttribute('aria-label', parts.map(p => p.label + ': ' + fmt(p.value)).join('; '));
      parts.forEach((p, i) => { const segment = el(chart, 'span'); segment.className = 'comparison-color-' + (i % 5); segment.style.width = (total ? p.value / total * 100 : 0) + '%'; });
      const list = el(host, 'ul'); list.className = 'comparison-legend';
      parts.forEach((p, i) => { const item = el(list, 'li'); const swatch = el(item, 'span'); swatch.className = 'comparison-swatch comparison-color-' + (i % 5); el(item, 'span', p.label + ': ' + fmt(p.value)); });
    }
    const domain = card(grid, 'Dominio prima e dopo');
    el(domain, 'p', 'Asset iniziali: ' + fmt(d.domain.initial) + '; mantenuti: ' + fmt(d.domain.final) + '.');
    bar(domain, [{label: 'Mantenuti', value: d.domain.final}, {label: 'Esclusi', value: d.domain.excluded}], d.domain.initial);
    facts(domain, [['Massimo configurato del dominio candidato', fmt(d.domain.cap)]]);
    note(domain, 'Distinto dal target di binarie e dal massimo di posizioni.');
    const reasonCard = card(grid, 'Motivi delle esclusioni');
    if (!d.rounds.length) {
      el(reasonCard, 'p', 'Nessun round disponibile.');
      QReduceCommon.renderMwisGraph(reasonCard, null, {headingTag: 'h4', notApplicable: r.comparison.reduction.state === 'not_applicable'});
    }
    else {
      const label = el(reasonCard, 'label', 'Round '), select = el(label, 'select');
      select.setAttribute('aria-label', 'Seleziona il round del confronto');
      d.rounds.forEach((round, index) => { const option = el(select, 'option', 'Round ' + fmt(round.index)); option.value = String(index); });
      const content = el(reasonCard, 'div');
      const names = {not_present_in_selected_candidates: 'Assenza dai candidati selezionati', candidate_domain_cap: 'Tetto del dominio', best_effort_protection_excluded_by_cap: 'Tetto del dominio nonostante la protezione facoltativa', undocumented: 'Non documentato'};
      function showRound() {
        content.replaceChildren();
        const round = d.rounds[Number(select.value) || 0];
        QReduceCommon.renderMwisGraph(content, round.graph, {headingTag: 'h4'});
        if (round.excluded === 0) { el(content, 'p', 'Nessuna esclusione nel round.'); return; }
        if (round.excluded == null) el(content, 'p', 'Totale delle esclusioni non verificabile; i conteggi documentati possono essere incompleti.');
        else {
          el(content, 'p', 'Esclusi nel round: ' + fmt(round.excluded) + '.');
          const donut = el(content, 'div'); donut.className = 'comparison-donut'; donut.setAttribute('aria-hidden', 'true');
          let offset = 0;
          const colors = Array.from({length: 5}, (_, i) => 'var(--comparison-color-' + i + ')');
          const stops = round.reasons.map((item, i) => { const start = offset; offset += item.percent || 0; return colors[i % colors.length] + ' ' + start + '% ' + offset + '%'; });
          donut.style.background = 'conic-gradient(' + stops.join(', ') + ')';
        }
        const list = el(content, 'ul'); list.className = 'comparison-legend';
        round.reasons.forEach((item, i) => { const li = el(list, 'li'); const swatch = el(li, 'span'); swatch.className = 'comparison-swatch comparison-color-' + (i % 5); const percent = QReduceCommon.formatObjectivePercent(item.percent); el(li, 'span', (names[item.reason] || 'Altro motivo registrato: ' + fmt(item.reason)) + ': ' + fmt(item.count) + (percent === null ? '' : ' (' + percent + ')')); });
      }
      select.addEventListener('change', showRound); showRound();
    }
    const positions = card(grid, 'Destinazione delle posizioni della baseline');
    const labels = {selected_both: 'Scelto in entrambi', available_not_selected: 'Disponibile ma non scelto', excluded_from_domain: 'Escluso dal dominio', domain_unknown: 'Stato sconosciuto'};
    if (!d.positions) el(positions, 'p', 'Composizione confrontabile non disponibile.');
    else { const parts = d.positions.map(x => ({label: labels[x.status] || x.status, value: x.count})); bar(positions, parts, parts.reduce((sum, x) => sum + x.value, 0)); }
  }

  function certificationPanels(parent, runs) {
    const grid = el(parent, 'div');
    grid.className = 'comparison-grid mv-certification';
    function panel(title) {
      const section = el(grid, 'section');
      section.className = 'card comparison-card';
      el(section, 'h3', title);
      return section;
    }
    const quality = panel('Certificazione della qualità');
    const exclusions = panel('Efficacia delle esclusioni');
    const unavailable = 'Non disponibile';
    const statuses = {
      verified: 'Verificato', insufficient_bound: 'Limite insufficiente',
      not_run: 'Non eseguita', reference_unavailable: 'Riferimento non disponibile',
      generation_failed: 'Generazione fallita', generation_timeout: 'Timeout di generazione',
      invalid_certificate: 'Certificato non valido', verification_timeout: 'Timeout di verifica',
      verifier_unavailable: 'Verificatore assente', unsupported_model: 'Modello non supportato'
    };
    const value = v => typeof v === 'string' && v.trim() || Number.isFinite(v) ? String(v) : unavailable;
    const count = v => Number.isSafeInteger(v) && v >= 0;
    // Display only. The decision and margin come from the exact Python check.
    function short(v) {
      const text = value(v);
      if (text.length < 20 || !/^-?\d+\/[1-9]\d*$/.test(text)) return text;
      const [a, b] = text.split('/').map(Number);
      const decimal = a / b;
      return Number.isFinite(decimal) && decimal !== 0 ? '≈ ' + decimal.toPrecision(7) : text;
    }
    function share(n, total) {
      if (!count(total) || !total || !count(n) || n > total) return unavailable;
      return (n / total).toLocaleString('it-IT', {style: 'percent', maximumFractionDigits: 2});
    }
    runs.forEach((run, i) => {
      const c = run.certification;
      const state = run.reduction.state === 'not_applicable' ? 'Non applicabile' :
        c?.verification_status === 'not_requested' ? 'Disattivata' :
        !c || typeof c !== 'object' || !Object.keys(c).length ? unavailable : null;
      for (const host of [quality, exclusions]) {
        el(host, 'h4', (i ? 'Confronto: ' : 'Baseline: ') + run.id);
        if (state) el(host, 'p', state);
      }
      if (state) return;

      const target = c.target === 'domain' ? 'dominio' : c.target === 'solution' ? 'soluzione' : null;
      const adoptedLoss = c.solution_witness_adopted === false ? null : c.certified_max_solution_loss;
      const bound = target && (c.target === 'domain' ? c.certified_max_domain_loss : adoptedLoss);
      const heuristic = c.adoption_action === 'adopt_heuristic';
      const insufficient = c.verification_status === 'insufficient_bound' || c.threshold_met === false;
      // Only the recorded decision establishes compliance; percentages are presentation only.
      let guarantee = unavailable;
      if (heuristic) guarantee = 'Risultato euristico, senza garanzia richiesta';
      else if (insufficient) guarantee = 'Rispetto della soglia non dimostrato';
      else if (c.adoption_action === 'adopt_certified' && c.verification_status === 'verified' && c.threshold_met === true && value(bound) !== unavailable) {
        guarantee = (c.mode === 'certified_exact' || bound === '0' ? 'Esatta' : 'Entro soglia') + ' (' + target + ')';
      }
      facts(quality, [
        ['Modalità richiesta', value(c.mode)], ['Oggetto', target || unavailable],
        ['Esito tecnico', Object.hasOwn(statuses, c.verification_status) ? statuses[c.verification_status] : value(c.verification_status)],
        ['Garanzia', guarantee], ['Politica richiesta', value(c.policy)],
        ['Esclusioni non certificate', value(c.uncertified_exclusion_policy)], ['Azione applicata', value(c.adoption_action)],
        ['Soglia assoluta MV', value(c.max_absolute_loss ?? c.allowed_absolute_loss)], ['Limite sul dominio', short(c.certified_max_domain_loss)],
        ['Limite sulla soluzione', short(adoptedLoss)],
        ['Limite sul riferimento razionale', short(c.certified_max_reference_solution_loss)]
      ]);
      if (c.solution_witness_adopted === false && c.solution_witness) {
        note(quality, 'Il riferimento razionale non è stato adottato. Il suo limite non certifica la soluzione numerica.');
      } else if (c.solution_witness) note(quality, 'Il limite sulla soluzione riguarda il portafoglio razionale verificato, non i valori arrotondati del solver.');
      if (c.adoption_action === 'fail') note(quality, 'Nessuna soluzione adottata.');
      if (c.adoption_action === 'restore_original') note(quality, 'Ripristinato il dominio originale senza adottare la riduzione.');
      if (insufficient) note(quality, 'Il rispetto della soglia non è dimostrato. Un limite insufficiente non dimostra una violazione.');
      if (value(bound) !== unavailable) {
        facts(quality, [['Margine', short(c.margin)]]);
        const pct = c.budget_percent;
        if (/^[1-9]\d*(?:\/[1-9]\d*)?$/.test(c.allowed_absolute_loss) && typeof pct === 'string' && /^\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(pct)) {
          const label = 'Budget: ' + pct + '% (limite superiore, non perdita effettiva)';
          el(quality, 'p', label);
          const bar = el(quality, 'progress');
          bar.max = 100;
          bar.value = Math.min(100, Number(pct));
          bar.setAttribute('aria-label', label);
        }
      }
      const details = el(quality, 'details');
      el(details, 'summary', 'Dettagli tecnici e tempi della certificazione');
      facts(details, [
        ['Soglia esatta', c.allowed_absolute_loss], ['Margine esatto', c.margin],
        ['Limite dominio esatto', c.certified_max_domain_loss], ['Limite soluzione esatto', adoptedLoss],
        ['Limite riferimento esatto', c.certified_max_reference_solution_loss], ['Certificato del riferimento', c.reference_certificate_reference],
        ['Fase insuccesso', c.failure_stage], ['Motivo', c.failure_reason],
        ['SHA-256 verificatore', c.verifier_sha256], ['Certificati (byte)', c.certificate_bytes],
        ['Avvio Lean incluso nella verifica (s)', c.startup_seconds],
        ['Bound primale', c.primal_bound], ['Bound globale', c.global_bound], ['Metodo', c.method],
        ['Bound condizionati generati', c.conditional_generated], ['Bound condizionati verificati', c.conditional_verified],
        ['Versione verificatore', c.verifier_version], ['Riferimento certificato', c.certificate_reference], ['Diagnostica', c.diagnostic],
        ['Grafo (s)', c.graph_seconds], ['MWIS (s)', c.mwis_seconds], ['Solve temporaneo (s)', c.temporary_solve_seconds],
        ['Generazione (s)', c.generation_seconds], ['Verifica Lean (s)', c.verification_seconds],
        ['Solve finale aggiuntivo (s)', c.final_solve_seconds], ['Durata effettiva complessiva (s)', c.total_seconds]
      ].map(([label, v]) => [label, value(v)]));

      const reduction = n => count(n) ? share(c.original_assets - n, c.original_assets) : unavailable;
      facts(exclusions, [
        ['Asset originali', value(c.original_assets)], ['Candidati MWIS', value(c.candidate_assets)],
        ['Asset certificati', value(c.certified_assets)], ['Asset finali', value(c.final_assets)],
        ['Esclusioni proposte', value(c.proposed_exclusions)], ['Esclusioni confermate', value(c.confirmed_exclusions)],
        ['Reinserimenti', value(c.reinsertions)], ['Riduzione euristica', reduction(c.candidate_assets)],
        ['Riduzione certificata', reduction(c.certified_assets)],
        ['Quota confermata', c.proposed_exclusions === 0 ? 'Non applicabile' : share(c.confirmed_exclusions, c.proposed_exclusions)]
      ]);
      if (heuristic) note(exclusions, 'Risultato finale euristico, distinto dal dominio certificato.');
      note(exclusions, 'Una prova globale riguarda il dominio nel suo insieme, non la dominanza di ogni singolo asset.');
    });
  }

  function render(r) {
    report.replaceChildren();
    dashboard(report, r);
    certificationPanels(report, [r.baseline, r.comparison]);
    const technical = el(report, 'details');
    technical.className = 'card comparison-technical';
    el(technical, 'summary', 'Dettagli tecnici');
    const output = el(technical, 'div');
    output.className = 'comparison-technical-body';
    let section;
    function heading(text) { section = el(output, 'section'); el(section, 'h3', text); }
    function paragraph(text) { el(section, 'p', text); }
    function table(headers, rows, parent) {
      const wrapper = el(parent || section, 'div'); wrapper.className = 'comparison-table-wrap';
      wrapper.tabIndex = 0;
      wrapper.setAttribute('role', 'region');
      wrapper.setAttribute('aria-label', headers[0]);
      const t = el(wrapper, 'table'), tr = el(el(t, 'thead'), 'tr');
      headers.forEach(x => { el(tr, 'th', x).scope = 'col'; });
      const body = el(t, 'tbody');
      rows.forEach(row => {
        const line = el(body, 'tr');
        el(line, 'th', fmt(row[0])).scope = 'row';
        row.slice(1).forEach(x => el(line, 'td', fmt(x)));
      });
    }
    function details(title, callback) { const d = el(section, 'details'); el(d, 'summary', title); callback(el(d, 'div')); }
    const a = r.baseline, b = r.comparison;
    const count = x => x.retained ? x.retained.length : x.reduction.state === 'not_applicable' ? x.originalCount : null;
    const diff = (x, y) => typeof x === 'number' && typeof y === 'number' ? y - x : null;
    const row = (label, x, y, comparable = true) => [label, x, y, comparable ? diff(x, y) : null];
    const timeRow = (label, x, y) => [label, ...[x, y, diff(x, y)].map(value =>
      Number.isFinite(value) ? QReduceComparisonSummary.timeNumber(value, '') : fmt(value))];
    heading('Sintesi');
    facts(section, [['Baseline', fmt(a.id)], ['Confronto', fmt(b.id)]]);
    paragraph(r.sameInstance ? 'Istanza identica: problem.json coincide byte per byte.' : 'Identità dell’istanza non verificata: i file possono differire anche solo nella serializzazione.');
    facts(section, [
      ['Dominio del confronto', fmt(count(b)) + ' asset su ' + fmt(b.originalCount)],
      ['Posizioni baseline escluse', r.baselineExcludedCount == null ? 'Non verificabile' : fmt(r.baselineExcludedCount)]
    ]);
    heading('Come ha operato la riduzione');
    const state = x => x.reduction.state === 'not_applicable' ? 'Riduzione non applicata' : x.reduction.state === 'available' ? 'Traccia disponibile' : missing;
    const na = 'Non applicabile';
    const investmentValue = range => !range ? null : range.min === range.max ? range.min :
      'Da ' + fmt(range.min) + ' a ' + fmt(range.max) + ' (varia per asset)';
    const investmentRow = (label, bound) => {
      const x = investmentValue(a.investment[bound]), y = investmentValue(b.investment[bound]);
      return typeof x === 'string' || typeof y === 'string' ? [label, x, y, na] : row(label, x, y);
    };
    const reductionValue = (run, value) => run.reduction.state === 'not_applicable' ? na : value;
    const reductionRow = (label, x, y) => [label, reductionValue(a, x), reductionValue(b, y), a.reduction.state === 'not_applicable' || b.reduction.state === 'not_applicable' ? na : diff(x, y)];
    const countLabel = (n, singular, plural) => fmt(n) + ' ' + (n === 1 ? singular : plural);
    const exclusionText = new Map([
      ['not_present_in_selected_candidates', 'per assenza dai candidati selezionati'],
      ['candidate_domain_cap', 'per il limite del dominio candidato'],
      ['best_effort_protection_excluded_by_cap', 'per il limite del dominio candidato nonostante la protezione facoltativa']
    ]);
    [a, b].forEach((run, i) => {
      const label = i ? 'Confronto' : 'Baseline', red = run.reduction;
      const block = el(section, 'section');
      el(block, 'h4', label);
      if (red.state === 'not_applicable') { note(block, 'Riduzione non applicata: il dominio originale resta disponibile.'); return; }
      facts(block, [['Dominio finale', fmt(count(run)) + ' su ' + fmt(run.originalCount) + ' asset'],
        ['Round eseguiti', fmt(red.roundCount) + ' su ' + fmt(red.maxRounds)], ['Motivo di arresto', fmt(red.stopReason)]]);
      red.rounds.forEach(round => {
        const parts = [];
        if (round.graph?.nodes != null) parts.push(countLabel(round.graph.nodes, 'nodo', 'nodi'));
        if (round.graph?.edges != null) parts.push(countLabel(round.graph.edges, 'arco', 'archi'));
        const evidence = parts.length ? ['grafo effettivo: ' + parts.join(', ')] : [];
        if (Array.isArray(round.retained)) evidence.push(countLabel(round.retained.length, 'asset mantenuto', 'asset mantenuti'));
        if (red.maxCandidateItems != null) evidence.push('massimo configurato: ' + fmt(red.maxCandidateItems) + ' asset');
        for (const group of round.reasons || []) {
          if (group.decision !== 'excluded') continue;
          const count = group.itemIds.length, reason = exclusionText.get(group.reason);
          evidence.push(countLabel(count, 'asset escluso', 'asset esclusi') + (reason ? ' ' + reason : ' (motivo registrato: ' + fmt(group.reason) + ')'));
        }
        if (evidence.length) {
          el(block, 'h5', 'Round ' + fmt(round.index));
          const list = el(block, 'ul');
          evidence.forEach(item => el(list, 'li', item));
        }
      });
      if (red.targetBinary === 0) note(block, 'Criterio di arresto sul target binario disabilitato (target 0).');
      else if (typeof red.targetBinary === 'number' && red.targetBinary > 0 && typeof red.residualBinary === 'number') {
        facts(block, [['Target binario', fmt(red.residualBinary) + ' binarie residue su ' + fmt(red.targetBinary) + (red.residualBinary <= red.targetBinary ? ' (raggiunto)' : ' (non raggiunto)')]]);
        note(block, 'Il target non è il limite di posizioni del portafoglio. Un target non raggiunto non spiega da solo l’arresto.');
      } else note(block, 'Raggiungimento del target binario non determinabile dai dati registrati.');
      if (!red.stopReason && red.roundCount === 1 && red.rounds.length === 1 && (run.status === 'success' || run.status === 'partial_success')) {
        note(block, 'Il primo round ha prodotto un esito positivo. La pipeline arresta l’iterazione al successo prima di verificare il target.');
      }
    });
    table(['Indicatore', 'Baseline', 'Confronto', 'Differenza'], [
      ['Stato riduzione', state(a), state(b), 'Non applicabile'],
      row('Asset originali', a.originalCount, b.originalCount, r.sameInstance), row('Asset mantenuti', count(a), count(b), r.sameInstance),
      reductionRow('Limite dominio candidato', a.reduction.maxCandidateItems, b.reduction.maxCandidateItems),
      row('Round eseguiti', a.reduction.roundCount, b.reduction.roundCount), reductionRow('Massimo round', a.reduction.maxRounds, b.reduction.maxRounds),
      reductionRow('Target binarie (arresto)', a.reduction.targetBinary, b.reduction.targetBinary), row('Binarie residue', a.reduction.residualBinary, b.reduction.residualBinary),
      row('Cardinalità minima portafoglio', a.cardinality.min, b.cardinality.min), row('Cardinalità massima portafoglio', a.cardinality.max, b.cardinality.max),
      investmentRow('Investimento minimo', 'lower'), investmentRow('Investimento massimo', 'upper'),
      ['Motivo arresto registrato', a.reduction.stopReason, b.reduction.stopReason, 'Non applicabile'],
      ['Tentativi di recupero', Array.isArray(a.reduction.recovery) ? a.reduction.recovery.length : null, Array.isArray(b.reduction.recovery) ? b.reduction.recovery.length : null, 'Non applicabile']
    ]);
    const policyFields = [
      ['Policy grafo', 'policy_id'], ['Modalità archi', 'edge_mode'],
      ['Soglia correlazione assoluta', 'correlation_absolute_threshold'],
      ['Differenza relativa massima rendimento', 'near_duplicate_max_relative_return_difference'],
      ['Differenza relativa massima varianza', 'near_duplicate_max_relative_variance_difference'],
      ['Policy peso nodi', 'node_weight_policy_id'], ['Formula peso nodi', 'node_weight_formula_description'],
      ['Normalizzazione peso nodi', 'node_weight_normalization']
    ];
    table(['Policy del grafo', 'Baseline', 'Confronto'], policyFields.map(([label, key]) => [label,
      a.reduction.state === 'not_applicable' ? 'Non applicabile' : a.reduction.policy?.[key],
      b.reduction.state === 'not_applicable' ? 'Non applicabile' : b.reduction.policy?.[key]]));
    details('Differenze di configurazione significative', parent => {
      const fields = [
        ['Solver MIS richiesto', 'mis_solver_id'], ['Penalità archi', 'lambda_edge'],
        ['Seed MIS', 'mis_execution.random_seed'],
        ['Riparazione abilitata', 'mis_execution.repair_enabled'], ['Letture', 'mis_execution.provider_parameters.num_reads'],
        ['Sweep', 'mis_execution.provider_parameters.num_sweeps'], ['Solver classico', 'classical_solve.classical_solver_id'],
        ['Limite tempo solver configurato', 'classical_solve.time_limit_seconds'], ['Seed solver', 'classical_solve.random_seed']
      ];
      const get = (obj, path) => path.split('.').reduce((value, key) => value?.[key], obj);
      const changes = fields.filter(([, key]) => get(a.config, key) !== get(b.config, key));
      if (changes.length) table(['Configurazione', 'Baseline', 'Confronto'], changes.map(([label, key]) => {
        const values = [get(a.config, key), get(b.config, key)];
        return key === 'classical_solve.time_limit_seconds' ?
          [label, ...values.map(value => QReduceComparisonSummary.limit(value, {zeroIsUnlimited: true}))] : [label, ...values];
      }), parent);
      else { el(parent, 'p', 'Nessuna differenza registrata nei campi esaminati.'); }
    });
    [a, b].forEach((run, i) => {
      details('Traccia per round - ' + (i ? 'Confronto' : 'Baseline'), parent => {
        if (run.reduction.state === 'not_applicable' || !run.reduction.rounds.length) {
          el(parent, 'p', state(run));
          QReduceCommon.renderMwisGraph(parent, null, {headingTag: 'h4', notApplicable: run.reduction.state === 'not_applicable'});
          return;
        }
        run.reduction.rounds.forEach(round => {
          const candidates = Array.isArray(round.candidates) ? round.candidates : null;
          const selected = candidates && candidates.filter(c => c.selection_status === 'selected');
          el(parent, 'h4', 'Round ' + fmt(round.index));
          QReduceCommon.renderMwisGraph(parent, round.graph);
          table(['Dato del round ' + fmt(round.index), 'Valore'], [
            ...(round.chainStrength ? [
              ['Politica forza delle catene', round.chainStrength.policy],
              ['Forza effettiva delle catene', round.chainStrength.effective == null ? null : String(round.chainStrength.effective)],
            ] : []),
            ['Backend', round.backend?.id], ['Provider', round.backend?.provider], ['Modalità', round.backend?.mode], ['Dispositivo', round.backend?.device],
            ['Presolve esatto applicato', round.audit?.presolve], ['Codifica dei pesi', round.audit?.weightEncoding],
            ['Strategia impulso', round.audit?.pulseStrategy], ['Minimi fisici indipendenti', round.audit?.physicalIndependent],
            ['Letture MIS effettive', round.sampling?.reads],
            ['Bitstring distinte ricevute', round.sampling?.received],
            ['Bitstring distinte elaborate', round.sampling?.processed],
            ['Candidati aggregati', round.sampling?.aggregated],
            ['Candidati registrati', candidates?.length], ['Candidati usati', selected?.length],
            ['Stato candidati usati', selected ? selected.map(c => fmt(c.repair_status)).join(', ') || 'Nessuno' : null],
            ['Dimensioni candidati selezionati', selected ? selected.map(c => fmt(c.num_selected)).join(', ') || 'Nessuno' : null],
            ['Archi violati prima della riparazione', selected ? selected.map(c => fmt(c.num_violated_edges_before_repair)).join(', ') || 'Nessuno' : null],
            ['Riparazioni registrate', selected ? selected.map(c => Array.isArray(c.repair_actions) ? c.repair_actions.length : missing).join(', ') || 'Nessuno' : null],
            ['Completamento classico applicato', selected ? selected.map(c => fmt(c.completion_applied)).join(', ') || 'Nessuno' : null],
            ['Aggiunte classiche registrate', selected ? selected.map(c => Array.isArray(c.completion_actions) ? c.completion_actions.length : missing).join(', ') || 'Nessuno' : null],
            ['Asset mantenuti', Array.isArray(round.retained) ? round.retained.length : null], ['Rapporto di riduzione', round.reductionRatio], ['Motivo arresto', round.terminalReason]
          ], parent);
          if (round.reasons) table(['Decisione', 'Motivo registrato', 'Numero asset', 'Asset'], round.reasons.map(g => [g.decision, g.reason, g.itemIds.length, g.itemIds.join(', ')]), parent);
          else { el(parent, 'p', 'Motivi delle decisioni: ' + missing); }
        });
      });
    });
    const scope = value => ({full: 'Problema completo', reduced: 'Residuo'})[value] ?? missing;
    heading('Effetto sulla soluzione');
    table(['Indicatore', 'Baseline', 'Confronto', 'Differenza'], [
      row('Obiettivo ricalcolato', a.solution?.objective, b.solution?.objective, r.dashboard.summary.quality.outcome !== null),
      row('Rendimento atteso', a.solution?.expectedReturn, b.solution?.expectedReturn, r.sameInstance),
      row('Volatilità', a.solution?.volatility, b.solution?.volatility, r.sameInstance),
      ['Status solver', a.classicalPhase.status, b.classicalPhase.status, 'Non applicabile'],
      row('Gap solver', a.solver.gap, b.solver.gap, false), ['Modello risolto (status e gap)', scope(a.solver.scope), scope(b.solver.scope), 'Non applicabile'],
      ['Ottimalità problema originale', a.solver.originalClaim, b.solver.originalClaim, 'Non applicabile'],
      ['Ottimalità problema residuo', a.solver.residualClaim, b.solver.residualClaim, 'Non applicabile']
    ]);
    paragraph('Il gap riguarda il modello risolto e non certifica automaticamente il problema originale. Le differenze non attribuiscono la causa al campionatore.');
    const labels = {selected_both: 'Scelto in entrambi', available_not_selected: 'Disponibile ma non scelto', excluded_from_domain: 'Escluso dal dominio', domain_unknown: 'Dominio non registrato', comparison_only: 'Solo confronto'};
    if (r.composition.length) table(['Asset', 'Peso baseline', 'Peso confronto', 'Stato'], r.composition.map(c => [c.id, c.baselineWeight, c.comparisonWeight, labels[c.status] || c.status]));
    else paragraph('Composizione confrontabile non disponibile.');
    heading('Dettagli sui tempi');
    const limits = r.dashboard.timeLimits;
    const limitText = x => QReduceComparisonSummary.limit(x.state === 'unlimited' ? 'unlimited' : x.seconds);
    details('Tempi e timeout effettivo (secondi)', parent => table(['Indicatore', 'Baseline', 'Confronto', 'Differenza'], [
      timeRow('End-to-end', a.timings.endToEnd, b.timings.endToEnd), timeRow('MIS', a.timings.mis, b.timings.mis),
      ['Limite temporale solver effettivo', limitText(limits.solver.baseline), limitText(limits.solver.comparison), 'Non applicabile'],
      ['Limite temporale pipeline end-to-end', limitText(limits.pipeline.baseline), limitText(limits.pipeline.comparison), 'Non applicabile']
    ], parent));
  }
  function update() {
    report.replaceChildren(); swap.disabled = !(runs[0] && runs[1]) || names[0] === names[1];
    if (!runs[0] || !runs[1]) return;
    if (names[0] === names[1]) { status.textContent = 'Scegli due run diversi.'; return; }
    try { render(window.QReduceComparison.compareRuns(runs[0], runs[1])); status.textContent = 'Confronto pronto.'; }
    catch (error) { status.textContent = 'Impossibile confrontare i run: ' + error.message; }
  }
  async function selectRun(index) {
    const version = ++versions[index], id = inputs[index].value;
    runs[index] = null; names[index] = id; update();
    if (!catalog.has(id)) { status.textContent = 'Seleziona due run dal catalogo.'; return; }
    status.textContent = 'Lettura del run ' + id + '…';
    try {
      const core = window.QReduceComparison;
      if (!core) throw new Error('Modulo di confronto non disponibile');
      const imported = await core.importRun(catalog.get(id));
      if (version !== versions[index]) return;
      if (imported.errors.length) throw new Error(imported.errors.join('; '));
      const run = core.adaptPortfolio(imported);
      if (run.id !== id) throw new Error('Il run-id non coincide con il catalogo.');
      runs[index] = run;
      status.textContent = 'Run caricato. Seleziona anche l’altro run.'; update();
    } catch (error) { if (version === versions[index]) status.textContent = 'Errore nel run ' + id + ': ' + error.message; }
  }
  inputs.forEach((input, index) => input.addEventListener('change', () => selectRun(index)));

  function loadCatalog() {
    return new Promise(resolve => {
      const script = document.createElement('script');
      const url = new URL('../outputs/portfolio_mv/run_catalog.js', document.baseURI);
      // Reload the local classic script; fetch() cannot read it from file://.
      url.searchParams.set('v', String(Date.now()));
      delete window.QReduceRunCatalog;
      function finish(entries) {
        delete window.QReduceRunCatalog;
        script.remove();
        resolve(entries);
      }
      script.onload = () => finish(window.QReduceRunCatalog);
      script.onerror = () => finish(undefined);
      script.src = url.href;
      document.head.appendChild(script);
    });
  }

  async function refreshCatalog(manual = false) {
    const selected = inputs.map(input => input.value);
    refresh.disabled = true;
    inputs.forEach((input, index) => {
      input.disabled = true;
      versions[index]++;
      runs[index] = null;
      names[index] = '';
    });
    update();
    status.textContent = 'Ricaricamento del catalogo locale…';
    try {
      const entries = await loadCatalog();
      catalog.clear();
      if (Array.isArray(entries)) for (const entry of entries) {
        if (typeof entry?.id === 'string' && entry.id && entry.files && typeof entry.files === 'object') catalog.set(entry.id, entry.files);
      }
      inputs.forEach((input, index) => {
        input.replaceChildren();
        el(input, 'option', 'Seleziona un run').value = '';
        for (const id of catalog.keys()) el(input, 'option', id).value = id;
        input.value = catalog.has(selected[index]) ? selected[index] : '';
      });
      if (catalog.size < 2) {
        const catalogMissingOrEmpty = !Array.isArray(entries);
        const catalogTooSmall = Array.isArray(entries) && entries.length < 2;
        let message = '';
        if (catalogMissingOrEmpty) {
          message = 'Catalogo locale non trovato o non valido.';
        } else if (catalogTooSmall) {
          message = 'Il catalogo contiene meno di due run (' + entries.length + ' run).';
        }
        message += ' Per generare o aggiornare il catalogo, esegui dalla root del workspace:';
        status.textContent = message;
        // Show the generation command
        const cmdNote = document.createElement('code');
        cmdNote.textContent = 'python -m qreduce.experiments.portfolio_mv --action catalog-runs';
        cmdNote.style.display = 'block';
        cmdNote.style.marginTop = '0.5em';
        cmdNote.style.fontSize = '0.85rem';
        status.appendChild(cmdNote);
        const refreshNote = document.createElement('span');
        refreshNote.textContent = 'Dopo la generazione, premi ↻ per ricaricare.';
        refreshNote.style.display = 'block';
        refreshNote.style.marginTop = '0.5em';
        status.appendChild(refreshNote);
        return;
      }
      status.textContent = (manual ? 'Catalogo ricaricato dal disco. ' : '') + 'Seleziona due run dal catalogo.';
      for (const [index, input] of inputs.entries()) {
        if (input.value) await selectRun(index);
      }
      if (manual && (status.textContent === 'Confronto pronto.' || status.textContent.startsWith('Run caricato.'))) {
        status.textContent = 'Catalogo ricaricato dal disco. ' + status.textContent;
      }
    } finally {
      refresh.disabled = false;
      for (const input of inputs) input.disabled = catalog.size < 2;
    }
  }
  swap.addEventListener('click', function () {
    versions[0]++; versions[1]++;
    [runs[0], runs[1]] = [runs[1], runs[0]]; [names[0], names[1]] = [names[1], names[0]];
    inputs.forEach((input, index) => { input.value = names[index]; }); update();
  });
  refresh.addEventListener('click', () => refreshCatalog(true));
  refreshCatalog();
}());


