/* Shared presentation for the three comparison panels. */
(() => {
  'use strict';
  const missing = 'Dato non disponibile';
  const decimal = new Intl.NumberFormat('it-IT', {maximumFractionDigits: 8});
  const tenths = new Intl.NumberFormat('it-IT', {maximumFractionDigits: 1});
  const scientific = new Intl.NumberFormat('it-IT', {notation: 'scientific', maximumSignificantDigits: 6});
  const percentText = (value, signed = false) => QReduceCommon.formatObjectivePercent(value, signed) ?? missing;
  function number(value, suffix = '', signed = false) {
    if (!Number.isFinite(value)) return missing;
    const format = value && Math.abs(value) < 1e-6 ? scientific : decimal;
    return (signed && value > 0 ? '+' : '') + format.format(value) + suffix;
  }
  function timeNumber(value, suffix = ' s', signed = false) {
    if (!Number.isFinite(value)) return missing;
    const sign = signed && value > 0 ? '+' : '';
    if (value !== 0 && Math.abs(value) < 0.05) {
      return (value < 0 ? '>−' : '<') + tenths.format(0.1) + suffix;
    }
    return sign + tenths.format(value || 0) + suffix;
  }
  function limit(value, {zeroIsUnlimited = false} = {}) {
    if (value === 'unlimited' || (zeroIsUnlimited && value === 0)) return 'illimitato';
    return timeNumber(Number.isFinite(value) && value >= 0 ? value : null);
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
    different_execution_path: 'Una fase è risolta in preparazione e l’altra no.',
    solver_not_completed: 'Almeno una fase solver non è stata completata.',
    timing_conditions_unknown: 'Backend, limiti effettivi o esito temporale non documentati per entrambi i run.',
    execution_path_unknown: 'Uso del solver nativo non documentato per almeno un run.',
    reduction_not_proven: 'Riduzione tentata, ma nessuna riduzione effettiva verificata.'
  };
  const types = {binary_free: 'Binarie libere', integer_free: 'Intere libere', continuous_free: 'Continue libere'};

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
    const axes = el(card, 'div', undefined, 'comparison-axes');
    const tone = value => value < 0 ? 'is-negative' : value > 0 ? 'is-positive' : 'is-neutral';
    function axis(title, outcome, barValue, rows, codes) {
      const section = el(axes, 'section');
      el(section, 'h4', title);
      el(section, 'p', outcome ?? 'Non valutabile', `comparison-verdict ${tone(barValue)}`);
      if (Number.isFinite(barValue)) {
        const track = el(section, 'div', undefined, 'comparison-bar comparison-thermometer');
        const displayed = Math.max(-1, Math.min(1, barValue));
        const percent = percentText(displayed * 100, true);
        track.title = `Scala termometro: ${percent}${displayed !== barValue ? ' (fondoscala)' : ''}`;
        track.setAttribute('role', 'img');
        track.setAttribute('aria-label', `${title} — ${track.title}`);
        const fill = el(track, 'span', undefined, tone(barValue));
        const width = Math.abs(displayed) * 50;
        fill.style.width = `${width}%`;
        fill.style.left = `${barValue < 0 ? 50 - width : 50}%`;
      }
      if (rows.length) facts(section, rows);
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
      ...(q.percent === null ? [] : [['Delta percentuale', percentText(q.percent, true)]])
    ], q.reasons);

    const reduction = {smaller: 'Modello più piccolo', larger: 'Modello più grande', unchanged: 'Totale invariato'}[r.outcome];
    const pair = (a, b) => `${number(a)} → ${number(b)}`;
    axis('Riduzione delle variabili logiche libere', reduction, r.percent === null ? null : r.percent / 100, [
      ['Totale originale → residuo', pair(r.original, r.residual)],
      ...r.counts.map(({kind, original, residual}) => [types[kind], pair(original, residual)]),
      [r.outcome === 'larger' ? 'Aumento' : 'Riduzione', percentText(r.percent === null ? null : Math.abs(r.percent))]
    ], r.reasons);

    const time = {shorter: 'Fase solver più breve', longer: 'Fase solver più lunga', unchanged: 'Stessa durata registrata'}[t.outcome];
    const timeScale = Math.max(t.baseline, t.comparison);
    const timeBar = t.delta === null ? null : timeScale ? -t.delta / timeScale : 0;
    const incomparable = t.reasons.some(reason => reason === 'timeout' || reason === 'different_backend');
    const backend = t.baselineSolver.backend;
    const commonBackend = typeof backend === 'string' && backend.trim() && backend === t.comparisonSolver.backend;
    const observedTime = time && (t.outcome === 'unchanged' ? time : `Durata osservata ${t.outcome === 'shorter' ? 'più breve' : 'più lunga'}`);
    axis('Tempo fase solver classico', incomparable ? 'Tempi non confrontabili' : observedTime,
      timeBar, incomparable ? [] : [
        ...(commonBackend ? [['Solver', backend]] : []),
        ['Baseline', timeNumber(t.baseline)], ['Run di confronto', timeNumber(t.comparison)],
        ['Delta', timeNumber(t.delta, ' s', true)], ['Rapporto baseline / confronto', timeNumber(t.ratio, '×')],
      ], [...t.reasons, ...t.conditions.reasons, ...t.conditions.warnings.filter(reason => reason !== 'different_settings')]);

    el(card, 'h4', 'Conclusione');
    const conclusionTime = t.conditions.warnings.includes('different_settings') ? observedTime : time;
    const bars = [qualityBar, r.percent, timeBar];
    const conclusionTone = !verdict.available ? 'is-neutral' :
      bars.some(value => value > 0) && bars.some(value => value < 0) ? 'is-neutral' :
      tone(bars.find(value => value !== 0));
    el(card, 'p', verdict.available ? `${reduction}, ${quality.toLocaleLowerCase('it-IT')} e ${conclusionTime.toLocaleLowerCase('it-IT')}.` :
      'Giudizio complessivo non disponibile', `comparison-verdict ${conclusionTone}`);
    if (!verdict.available) messages(card, verdict.reasons);
    return card;
  }
  window.QReduceComparisonSummary = {render, number, timeNumber, limit};
})();