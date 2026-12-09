/* Three independent comparison axes, usable without a DOM. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.QReduceComparisonMetrics = factory();
}(globalThis, function () {
  'use strict';
  const metrics = {
    sharpe: {unit: 'adimensionale', relative: 1e-6, absolute: 1e-8, sense: 'maximize'},
    mv: {unit: 'unità dell’obiettivo', relative: 1e-6, absolute: 1e-8},
    cost: {unit: 'unità di costo dell’istanza', relative: 1e-6, absolute: 1e-8, sense: 'minimize'}
  };
  const kinds = ['binary_free', 'integer_free', 'continuous_free'];
  const finite = value => Number.isFinite(value) ? value : null;
  const duration = value => Number.isFinite(value) && value >= 0 ? value : null;
  const count = value => Number.isInteger(value) && value >= 0 ? value : null;
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const recorded = (...values) => values.every(value => typeof value === 'string' && value.trim());
  const sense = value => ['min', 'minimize'].includes(value) ? 'minimize' : ['max', 'maximize'].includes(value) ? 'maximize' : null;
  function classicalPhase(result) {
    return {seconds: duration(result?.runtime_seconds), backend: result?.effective_solver_id,
      status: result?.classical_solver_status, gap: finite(result?.gap), terminalReason: result?.terminal_reason,
      timeLimited: result?.is_time_limited, preparationOnly: result?.solution_determined_by_preparation,
      parameters: result?.effective_solver_parameters};
  }
  function sameSettings(a, b) {
    if (object(a) && object(b)) {
      const keys = Object.keys(a);
      return keys.length === Object.keys(b).length && keys.every(key => Object.hasOwn(b, key) && sameSettings(a[key], b[key]));
    }
    if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((value, i) => sameSettings(value, b[i]));
    return a === b;
  }
  function timingConditions(a, b) {
    const reasons = [], warnings = [];
    if ([a, b].some(s => s.timeLimited === true || /^time_limit|timeout/i.test(s.status ?? '') ||
        /time_limit|timeout|budget.*exhaust/i.test(s.terminalReason ?? ''))) reasons.push('timeout');
    if (recorded(a.backend, b.backend) && a.backend !== b.backend) reasons.push('different_backend');
    if (typeof a.preparationOnly === 'boolean' && typeof b.preparationOnly === 'boolean' &&
        a.preparationOnly !== b.preparationOnly) reasons.push('different_execution_path');
    const completeSettings = s => object(s.parameters) && (s.parameters.time_limit_seconds === 'unlimited' || duration(s.parameters.time_limit_seconds) !== null);
    if (completeSettings(a) && completeSettings(b) && !sameSettings(a.parameters, b.parameters)) warnings.push('different_settings');
    const observedOutcome = s => s.timeLimited === false || ['optimal', 'feasible', 'infeasible'].includes(s.status);
    if (['not_run', 'failed', 'unavailable'].some(status => [a.status, b.status].includes(status))) reasons.push('solver_not_completed');
    if (!recorded(a.backend, b.backend) || ![a, b].every(s => completeSettings(s) && observedOutcome(s))) reasons.push('timing_conditions_unknown');
    if ([a, b].some(s => typeof s.preparationOnly !== 'boolean')) warnings.push('execution_path_unknown');
    return {reasons, warnings};
  }

  // role describes provenance; only complete final counts can prove an effective reduction.
  // identityReason is supplied by the domain adapter (null for a verified instance).
  function compare(baseline, comparison, identityReason) {
    const metric = Object.hasOwn(metrics, baseline.metric) ? metrics[baseline.metric] : null;
    const direction = sense(baseline.sense);
    const matchingMetric = metric && baseline.metric === comparison.metric && direction && direction === sense(comparison.sense) &&
      (!metric.sense || metric.sense === direction);
    const pairReasons = [identityReason, !matchingMetric && 'metric_unverified',
      baseline.role !== 'baseline' && 'baseline_not_verified_unreduced',
      !['attempted', 'reduced'].includes(comparison.role) && 'comparison_role_unverified'].filter(Boolean);

    const quality = {metric: baseline.metric, unit: metric?.unit, policy: metric, sense: direction,
      baseline: finite(baseline.quality), comparison: finite(comparison.quality), delta: null,
      percent: null, tolerance: null, outcome: null, reasons: [...pairReasons]};
    if (!baseline.verified || !comparison.verified) quality.reasons.push('invalid_solution');
    if (quality.baseline === null || quality.comparison === null) quality.reasons.push('quality_missing');
    if (!quality.reasons.length) {
      const delta = finite(quality.comparison - quality.baseline);
      if (delta === null) quality.reasons.push('quality_missing');
      else {
        quality.delta = delta;
        quality.tolerance = Math.max(metric.absolute, metric.relative * Math.max(Math.abs(quality.baseline), Math.abs(quality.comparison)));
        if (Math.abs(quality.baseline) > quality.tolerance) quality.percent = finite(delta / Math.abs(quality.baseline) * 100);
        quality.outcome = Math.abs(delta) <= quality.tolerance ? 'equivalent' :
          (direction === 'maximize' ? delta > 0 : delta < 0) ? 'improved' : 'worsened';
      }
    }

    const counts = kinds.map(kind => ({kind, original: count(comparison.original?.[kind]), residual: count(comparison.residual?.[kind])}));
    const total = field => counts.some(row => row[field] === null) ? null : finite(counts.reduce((sum, row) => sum + row[field], 0));
    const original = total('original'), residual = total('residual');
    const reduction = {counts, original, residual, unit: 'variabili logiche libere', delta: null,
      percent: null, outcome: null, role: comparison.role, reasons: [...pairReasons]};
    if (original === null || original <= 0 || residual === null) reduction.reasons.push('counts_missing');
    if (!reduction.reasons.length) {
      reduction.delta = residual - original;
      reduction.percent = -reduction.delta / original * 100 || 0;
      reduction.outcome = residual < original ? 'smaller' : residual > original ? 'larger' : 'unchanged';
      reduction.role = residual < original && comparison.role === 'reduced' ? 'reduced' : 'attempted';
    }

    const a = baseline.solver ?? {}, b = comparison.solver ?? {};
    const conditions = timingConditions(a, b);
    const incomparable = conditions.reasons.filter(reason => reason === 'timeout' || reason === 'different_backend');
    const solverTime = {baseline: duration(a.seconds), comparison: duration(b.seconds), delta: null, ratio: null,
      unit: 's', baselineSolver: a, comparisonSolver: b, outcome: null,
      reasons: [...pairReasons, ...incomparable], conditions};
    if (!incomparable.length && (solverTime.baseline === null || solverTime.comparison === null)) solverTime.reasons.push('time_missing');
    if (!solverTime.reasons.length) {
      solverTime.delta = solverTime.comparison - solverTime.baseline;
      if (solverTime.baseline > 0 && solverTime.comparison > 0) solverTime.ratio = finite(solverTime.baseline / solverTime.comparison);
      solverTime.outcome = solverTime.delta < 0 ? 'shorter' : solverTime.delta > 0 ? 'longer' : 'unchanged';
    }
    const reasons = [...new Set([...quality.reasons, ...reduction.reasons, ...solverTime.reasons, ...conditions.reasons,
      (comparison.role === 'attempted' || reduction.outcome && reduction.role !== 'reduced') && 'reduction_not_proven'].filter(Boolean))];
    return {baselineId: baseline.id, comparisonId: comparison.id, quality, reduction, solverTime,
      verdict: {available: reasons.length === 0, reasons}};
  }
  return {compare, classicalPhase, sense};
}));