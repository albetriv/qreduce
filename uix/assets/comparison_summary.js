/* Shared presentation for the three comparison panels. */
(() => {
  'use strict';
  const missing = 'Dato non disponibile';
  const decimal = new Intl.NumberFormat('it-IT', {maximumFractionDigits: 8});
  const scientific = new Intl.NumberFormat('it-IT', {notation: 'scientific', maximumSignificantDigits: 6});
  function number(value, suffix = '', signed = false) {
    if (!Number.isFinite(value)) return missing;
    const format = value && Math.abs(value) < 1e-6 ? scientific : decimal;
    return (signed && value > 0 ? '+' : '') + format.format(value) + suffix;
  }
  const labels = {
    sharpe: ['Sharpe ratio', 'Sharpe ratio migliore', 'Sharpe ratio peggiore'],
    mv: ['Obiettivo MV ricalcolato', 'Obiettivo migliore', 'Obiettivo peggiore'],
    cost: ['Costo ricalcolato', 'Costo minore', 'Costo maggiore']
  };
  const reasons = {
    instance_unverified: 'Identità dell’istanza non verificata.',
    facility_hash: 'Istanze diverse o hash mancante.',
    facility_formulation: 'Formulazioni diverse o mancanti.',
    metric_unverified: 'Metrica o verso di ottimizzazione non coerenti o non documentati.',
    baseline_not_verified_unreduced: 'Baseline senza riduzione non verificata.',
    comparison_role_unverified: 'Ruolo del run con riduzione non verificato.',
    invalid_solution: 'Post-check non superato o soluzione verificata non disponibile per entrambi i run.',
    quality_missing: 'Valori della metrica di qualità mancanti o non validi.',
    counts_missing: 'Conteggi finali incompleti o non validi, oppure totale iniziale nullo.',
    time_missing: 'Durate della fase classica mancanti o non valide.',
    timeout: 'Almeno una fase ha raggiunto un limite temporale.',
    different_backend: 'Backend classici differenti.',
    different_settings: 'Limiti effettivi o impostazioni del solver differenti: le durate sono osservate, non misurate a parità di condizioni.',
    different_execution_path: 'Una fase è risolta in preparazione e l’altra no.',
    solver_not_completed: 'Almeno una fase solver non è stata completata.',
    timing_conditions_unknown: 'Backend, limiti effettivi o esito temporale non documentati per entrambi i run.',
    execution_path_unknown: 'Uso del solver nativo non documentato per almeno un run.',
    reduction_not_proven: 'Riduzione tentata, ma nessuna riduzione effettiva verificata.'
  };
  const types = {binary_free: 'Binarie libere', integer_free: 'Intere libere', continuous_free: 'Continue libere'};
  const path = solver => solver.preparationOnly === true ? 'Risolto in preparazione, senza solve nativo' :
    solver.preparationOnly === false && ['optimal', 'feasible', 'infeasible', 'time_limit_with_feasible_incumbent',
      'time_limit_without_feasible_incumbent'].includes(solver.status) ? 'Non risolto in preparazione (fase con solver)' : null;

  function render(parent, {baselineId, comparisonId, quality: q, reduction: r, solverTime: t, verdict}) {
    function el(host, tag, text, cls) {
      const element = host.ownerDocument.createElement(tag);
      if (text !== undefined) element.textContent = text;
      if (cls) element.className = cls;
      host.appendChild(element);
      return element;
    }
    function facts(host, rows) {
      const list = el(host, 'dl', undefined, 'comparison-facts');
      for (const [label, value] of rows) {
        const pair = el(list, 'div');
        el(pair, 'dt', label);
        el(pair, 'dd', value);
      }
    }
    function messages(host, codes) {
      if (!codes.length) return;
      const list = el(host, 'ul', undefined, 'comparison-note');
      for (const code of new Set(codes)) el(list, 'li', reasons[code]);
    }
    const card = el(parent, 'section', undefined, 'card comparison-card comparison-summary comparison-wide');
    el(card, 'h3', 'Confronto con la baseline');
    facts(card, [['Run baseline', baselineId ?? missing], ['Run di confronto', comparisonId ?? missing]]);
    el(card, 'p', 'Barre: miglioramento verso destra, peggioramento verso sinistra.', 'comparison-note');
    const axes = el(card, 'div', undefined, 'comparison-axes');
    function axis(title, outcome, barValue, rows, limitation, codes) {
      const section = el(axes, 'section');
      el(section, 'h4', title);
      el(section, 'p', outcome ?? 'Non valutabile', 'comparison-verdict');
      if (Number.isFinite(barValue)) {
        const track = el(section, 'div', undefined, 'comparison-bar comparison-thermometer');
        track.setAttribute('aria-hidden', 'true');
        const fill = el(track, 'span', undefined, barValue < 0 ? 'is-negative' : '');
        const width = Math.min(1, Math.abs(barValue)) * 50;
        fill.style.width = `${width}%`;
        fill.style.left = `${barValue < 0 ? 50 - width : 50}%`;
      }
      if (rows.length) facts(section, rows);
      if (limitation) el(section, 'p', limitation, 'comparison-note');
      messages(section, codes);
    }

    const [metric, better, worse] = labels[q.metric] ?? ['Metrica non riconosciuta'];
    const quality = {equivalent: 'Qualità equivalente entro la tolleranza', improved: better, worsened: worse}[q.outcome];
    const scale = Math.max(Math.abs(q.baseline), Math.abs(q.comparison), q.policy?.absolute ?? 0);
    const qualityBar = q.delta === null ? null : q.outcome === 'equivalent' ? 0 :
      (q.sense === 'minimize' ? -q.delta : q.delta) / scale;
    axis('Qualità della soluzione verificata', quality, qualityBar, [
      ['Metrica', `${metric}${q.unit ? ` · ${q.unit}` : ''}${q.sense === 'maximize' ? ' · da massimizzare' : q.sense === 'minimize' ? ' · da minimizzare' : ''}`],
      ['Baseline', number(q.baseline)], ['Run di confronto', number(q.comparison)], ['Delta', number(q.delta, '', true)],
      ...(q.percent === null ? [] : [['Delta percentuale', number(q.percent, '%', true)]])
    ], q.policy && `Zero al centro; barra relativa alla scala dei valori. Equivalenza numerica: tolleranza relativa ${number(q.policy.relative)}, assoluta ${number(q.policy.absolute)}.`, q.reasons);

    const reduction = {smaller: 'Modello più piccolo', larger: 'Modello più grande', unchanged: 'Totale invariato'}[r.outcome];
    const pair = (a, b) => `${number(a)} → ${number(b)}`;
    axis('Riduzione delle variabili logiche libere', reduction, r.percent === null ? null : r.percent / 100, [
      ['Totale originale → residuo', pair(r.original, r.residual)],
      ...r.counts.map(({kind, original, residual}) => [types[kind], pair(original, residual)]),
      [r.outcome === 'larger' ? 'Aumento' : 'Riduzione', number(r.percent === null ? null : Math.abs(r.percent), '%')]
    ], 'Zero al centro; scala grafica fino al 100% per lato. La percentuale non misura la difficoltà del solve.', r.reasons);

    const time = {shorter: 'Fase solver più breve', longer: 'Fase solver più lunga', unchanged: 'Stessa durata registrata'}[t.outcome];
    const timeScale = Math.max(t.baseline, t.comparison);
    const timedOut = t.reasons.includes('timeout');
    const observedTime = time && (t.outcome === 'unchanged' ? time : `Durata osservata ${t.outcome === 'shorter' ? 'più breve' : 'più lunga'}`);
    axis('Tempo fase solver classico', timedOut ? 'Tempi non confrontabili' : observedTime,
      t.delta === null ? null : timeScale ? -t.delta / timeScale : 0, timedOut ? [] : [
        ['Baseline', number(t.baseline, ' s')], ['Run di confronto', number(t.comparison, ' s')],
        ['Delta', number(t.delta, ' s', true)], ['Rapporto baseline / confronto', number(t.ratio, '×')],
        ...[t.baselineSolver, t.comparisonSolver].flatMap((solver, index) => {
          const description = [solver.backend, path(solver)].filter(Boolean).join(' · ');
          return description ? [[index ? 'Esecuzione confronto' : 'Esecuzione baseline', description]] : [];
        })
      ], timedOut ? null : 'Zero al centro; barra relativa alla durata più lunga. La fase finale include preparazione e costruzione del modello, non solo il solve nativo.',
    [...t.reasons, ...t.conditions.reasons, ...t.conditions.warnings]);

    el(card, 'h4', 'Conclusione');
    const conclusionTime = t.conditions.warnings.includes('different_settings') ? observedTime : time;
    el(card, 'p', verdict.available ? `${reduction}, ${quality.toLocaleLowerCase('it-IT')} e ${conclusionTime.toLocaleLowerCase('it-IT')}.` :
      'Giudizio complessivo non disponibile', 'comparison-verdict');
    if (!verdict.available) messages(card, verdict.reasons);
    el(card, 'p', 'Il confronto descrive i run osservati e non dimostra un effetto causale.', 'comparison-note');
    return card;
  }
  window.QReduceComparisonSummary = {render, number};
})();