"""Read-only, artifact-backed MWIS and Pasqal diagnostics for portfolio notebooks."""

import ast
import math
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from qreduce.experiments.artifacts import ExperimentArtifactError, load_experiment_run
from qreduce.experiments.portfolio_mv.analysis import (
    PortfolioSolutionAnalysis,
    load_portfolio_solution_analysis,
)
from qreduce.mwis import ReductionGraph, build_mwis_qubo
from qreduce.mwis.exact import solve_exact_mwis
from qreduce.mwis.validation import validate_binary_selection


def find_repository_root(start: str | Path | None = None) -> Path:
    """Find QReduce from the notebook working directory without changing cwd."""
    start = Path(start or Path.cwd()).resolve()
    for directory in (start, *start.parents):
        if (directory / "pyproject.toml").is_file() and (directory / "src/qreduce").is_dir():
            return directory
    raise FileNotFoundError("QReduce repository root not found; set REPOSITORY_ROOT explicitly.")


def available_runs(output_root: str | Path) -> list[str]:
    """List saved runs with valid, supported artifacts and matching run IDs."""
    runs = []
    for path in Path(output_root).iterdir():
        if not path.is_dir() or not (path / "run_manifest.json").is_file():
            continue
        try:
            artifacts = load_experiment_run(path)
        except ExperimentArtifactError:
            continue
        if artifacts.manifest["run_id"] == path.name:
            runs.append(path.name)
    return sorted(runs)


@dataclass
class PortfolioRunView:
    """Presentation data for one saved round, never executing a backend."""

    analysis: PortfolioSolutionAnalysis
    round_result: dict
    graph: ReductionGraph | None
    payload: dict

    @property
    def selected_ids(self) -> tuple[str, ...]:
        """Return the union of selected source candidates, before the domain cap."""
        return tuple(dict.fromkeys(node for sample in self.round_result.get("selected_mis_samples", [])
                                   for node, bit in zip(sample["node_order"], sample["delta"], strict=True) if bit))


def load_run_view(output_root: str | Path, run_id: str, round_index: int = 0) -> PortfolioRunView:
    """Load hash-validated artifacts and the persisted graph, not a regenerated graph."""
    if not run_id or Path(run_id).name != run_id or run_id in {".", ".."}:
        raise ValueError("run_id must identify a direct output subdirectory.")
    analysis = load_portfolio_solution_analysis(Path(output_root) / run_id)
    if analysis.artifacts.manifest["run_id"] != run_id:
        raise ValueError("Directory and manifest run IDs differ.")
    rounds = analysis.artifacts.round_results
    matches = [r for r in rounds if r.get("round_index") == round_index]
    if rounds and not matches:
        raise ValueError(f"Round {round_index} not recorded.")
    result = dict(matches[0]) if matches else {}
    job = (result.get("mis_compilation_result") or {}).get("compiled_job") or {}
    data = (job.get("compiled_problem") or {}).get("graph")
    graph = None
    if data:
        raw_reasons = data["edge_reasons"]
        reasons = ({tuple(ast.literal_eval(key)): value for key, value in raw_reasons.items()}
                   if isinstance(raw_reasons, dict) else
                   {tuple(record["edge"]): record["reason"] for record in raw_reasons})
        graph = ReductionGraph(tuple(data["node_ids"]), data["node_weights"],
                               tuple(tuple(edge) for edge in data["edges"]), reasons,
                               data["graph_policy_id"], data["graph_policy_version"])
    return PortfolioRunView(analysis, result, graph, job.get("provider_payload") or {})


def run_summary(view: PortfolioRunView) -> dict:
    """Distinguish original assets, MWIS candidates, retained domain and investments."""
    artifacts = view.analysis.artifacts
    result = artifacts.result
    return {
        "run_id": artifacts.manifest["run_id"],
        "stato": artifacts.manifest["run_status"],
        "diagnostica": result.get("run_result", {}).get("diagnostic_message"),
        "round": view.round_result.get("round_index"),
        **mis_sample_counts(view),
        "asset_originali": len(view.analysis.asset_ids),
        "nodi_grafo": len(view.graph.node_ids) if view.graph else None,
        "archi_grafo": len(view.graph.edges) if view.graph else None,
        "asset_unione_candidati_MWIS": len(view.selected_ids) if view.round_result else None,
        "cap_dominio": artifacts.config.get("reduction", {}).get("candidate_domain_max_items"),
        "asset_dominio_finale": len(view.analysis.retained_item_ids) if view.analysis.retained_item_ids is not None else None,
        "presolve": view.payload.get("presolve_applied"),
        "codifica_pesi": view.payload.get("weight_encoding_mode"),
        "ambito_verifica_fisica": view.payload.get("physical_validation_scope"),
        "soluzione": view.analysis.solution_summary(),
    }


def mis_sample_counts(view: PortfolioRunView) -> dict:
    """Present recorded MIS counters without treating historical raw rows as all reads."""
    metrics = view.round_result.get("metrics") or {}
    return {
        "letture_effettive": metrics.get("effective_mis_reads"),
        "bitstring_distinte_ricevute": metrics.get("received_distinct_sample_count"),
        "bitstring_elaborate": metrics.get("processed_unique_sample_count"),
        "candidati_aggregati": metrics.get("aggregated_candidate_count"),
    }


def ibm_execution_summary(view: PortfolioRunView) -> dict:
    """Present recorded execution metadata without inferring missing legacy values."""
    execution = view.round_result.get("mis_execution_result") or {}
    params = execution.get("effective_execution_parameters") or {}
    return {
        "completion_status": execution.get("completion_status"),
        "terminal_reason": execution.get("terminal_reason"),
        "diagnostic_message": execution.get("diagnostic_message"),
        "execution_mode": execution.get("execution_mode"),
        "runtime_seconds": execution.get("runtime_seconds"),
        "effective_execution_parameters": params,
        "qaoa_reps": params.get("qaoa_reps"),
        "qaoa_maxiter": params.get("qaoa_maxiter"),
        "qaoa_objective": params.get("qaoa_objective"),
        "qaoa_evaluations": params.get("qaoa_evaluations"),
    }


def ibm_qpu_summary(view: PortfolioRunView) -> dict:
    """Present saved hardware execution limits and optimizer status without contacting IBM."""
    execution = view.round_result.get("mis_execution_result") or {}
    params = execution.get("effective_execution_parameters") or {}
    job = (view.round_result.get("mis_compilation_result") or {}).get("compiled_job") or {}
    compilation = job.get("effective_compilation_parameters") or {}
    mode = compilation.get("algorithm")
    if mode is None and "gamma" in compilation and "beta" in compilation:
        mode = "fixed_parameters_legacy"
    return {
        "provider": execution.get("effective_provider_id"),
        "backend": execution.get("effective_backend_id"),
        "device": execution.get("effective_device_id"),
        "algoritmo_registrato": mode,
        "completion_status": execution.get("completion_status"),
        "terminal_reason": execution.get("terminal_reason"),
        "diagnostic_message": execution.get("diagnostic_message"),
        "runtime_seconds": execution.get("runtime_seconds"),
        "job_id": params.get("job_id"),
        "submission_id": params.get("submission_id"),
        "submission_state": params.get("submission_state"),
        "shots_per_job": params.get("shots"),
        "job_registrati": len(params["jobs"]) if "jobs" in params else None,
        "maximum_total_shots": params.get("maximum_total_shots"),
        "total_shots_submitted": params.get("total_shots_submitted"),
        "qaoa_reps": params.get("qaoa_reps"),
        "qaoa_maxiter": params.get("qaoa_maxiter"),
        "qaoa_evaluations": params.get("qaoa_evaluations"),
        "qaoa_objective": params.get("qaoa_objective"),
        "qaoa_optimizer": params.get("qaoa_optimizer"),
        "qaoa_optimizer_success": params.get("qaoa_optimizer_success"),
        "qaoa_optimizer_message": params.get("qaoa_optimizer_message"),
        "qaoa_optimization_seconds": params.get("qaoa_optimization_seconds"),
        "qaoa_parameter_names": params.get("qaoa_parameter_names"),
        "qaoa_initial_parameters": params.get("qaoa_initial_parameters"),
        "qaoa_optimal_parameters": params.get("qaoa_optimal_parameters"),
        "parametri_compilazione": compilation,
    }


def ibm_qpu_job_rows(view: PortfolioRunView, *, evaluations_only: bool = False) -> list[dict]:
    """Return recorded evaluation or job rows, preserving order and legacy gaps."""
    execution = view.round_result.get("mis_execution_result") or {}
    params = execution.get("effective_execution_parameters") or {}
    key = "evaluations" if evaluations_only else "jobs"
    records = params.get(key)
    if records is not None:
        return [dict(record) for record in records]
    if not evaluations_only and params.get("job_id"):
        return [{"submission_id": params.get("submission_id"),
                 "job_id": params["job_id"], "correlation_id": params.get("correlation_id"),
                 "shots": params.get("shots"), "objective": None, "parameters": None}]
    return []


def plot_ibm_qaoa_trace(view: PortfolioRunView):
    """Plot saved evaluation costs separately from the independent final sample."""
    import matplotlib.pyplot as plt

    rows = ibm_qpu_job_rows(view, evaluations_only=True)
    if not rows:
        print("Traccia variazionale non registrata; nessuna valutazione ricostruita.")
        return None
    objectives = [row.get("objective") for row in rows]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in objectives):
        raise ValueError("Recorded QAOA objectives must be finite numbers.")
    best = []
    for objective in objectives:
        best.append(min(best[-1], objective) if best else objective)
    indices = list(range(len(rows)))
    fig, ax = plt.subplots(figsize=(12, 5))
    ax.plot(indices, objectives, "o-", label="Costo QUBO medio misurato")
    ax.step(indices, best, where="post", label="Miglior costo osservato")
    final = next((row for row in ibm_qpu_job_rows(view) if row.get("submission_id") == "final"), None)
    if final is not None and final.get("objective") is not None:
        ax.scatter([len(rows)], [final["objective"]], marker="*", s=150,
                   label="Campionamento finale separato")
    ax.set(title="QAOA su QPU: valutazioni registrate (minimizzazione)",
           xlabel="Indice valutazione (da zero; finale separato a destra)",
           ylabel="Costo QUBO medio, offset incluso")
    ax.legend()
    ax.grid(alpha=.3)
    fig.tight_layout()
    return fig, ax


def incompatibility_rows(view: PortfolioRunView) -> list[dict]:
    """Expose saved edge reasons and node weights without interpreting correlations again."""
    if view.graph is None:
        return []
    return [{"asset_a": a, "asset_b": b, "motivo": view.graph.edge_reasons[(a, b)]}
            for a, b in view.graph.edges]


def geometry_report(view: PortfolioRunView) -> dict:
    """Recompute threshold edges from saved coordinates and report missing/extra edges."""
    graph, payload = view.graph, view.payload
    mapping = payload.get("mapping") or {}
    if graph is None or not payload.get("coordinates") or "radius" not in mapping:
        return {"disponibile": False, "motivo": "Layout Pasqal non registrato (baseline, presolve o compilazione fallita)."}
    order = tuple(payload.get("node_order", ()))
    coordinates = payload["coordinates"]
    if order != graph.node_ids or len(coordinates) != len(order):
        raise ValueError("Layout node order does not match the saved graph.")
    coords = dict(zip(order, coordinates, strict=True))
    if any(len(pair) != 2 or any(not math.isfinite(v) for v in pair) for pair in coords.values()):
        raise ValueError("Invalid saved 2D coordinates.")
    radius = mapping["radius"]
    if not isinstance(radius, (int, float)) or not math.isfinite(radius) or radius <= 0:
        raise ValueError("Invalid geometric radius.")
    geometric = {tuple(sorted((a, b))) for a, b in combinations(order, 2)
                 if math.dist(coords[a], coords[b]) <= radius}
    target = set(graph.edges)
    recorded = mapping.get("geometric_edges")
    return {"disponibile": True, "radius_um": radius, "coordinates": coords,
            "target_edges": sorted(target), "geometric_edges": sorted(geometric),
            "missing_edges": sorted(target - geometric), "extra_edges": sorted(geometric - target),
            "congruenti": target == geometric,
            "coerente_con_archi_persistiti": None if recorded is None else geometric == {tuple(e) for e in recorded},
            "geometry_diagnostics": payload.get("geometry_diagnostics"),
            "physical_vs_canonical": payload.get("physical_vs_canonical")}


def sampling_rows(view: PortfolioRunView) -> list[dict]:
    """Check graph independence and whether the fixed selection admits an allocation."""
    if view.graph is None:
        return []
    rows = []
    execution = view.round_result.get("mis_execution_result") or {}
    problem = view.analysis.artifacts.problem
    lower, upper = problem.get("lower_bounds"), problem.get("upper_bounds")
    min_k, max_k = problem.get("min_selected_assets"), problem.get("max_selected_assets")
    # With a fixed delta, budget feasibility is exactly sum(lower) <= 1 <=
    # sum(upper). Graph edges are not constraints of the original portfolio.
    tolerance = 1e-9
    for sample in execution.get("samples", []):
        if tuple(sample["node_order"]) != view.graph.node_ids:
            raise ValueError("Raw sample node order differs from the graph.")
        validation = validate_binary_selection(view.graph, sample["delta"])
        selected = [node for node, bit in zip(view.graph.node_ids, sample["delta"], strict=True) if bit]
        count = len(selected)
        reasons = []
        if min_k is not None and count < min_k:
            reasons.append("sotto_cardinalita_minima")
        if max_k is not None and count > max_k:
            reasons.append("sopra_cardinalita_massima")
        bounds_available = lower is not None and upper is not None
        if bounds_available:
            if sum(lower[node] for node in selected) > 1 + tolerance:
                reasons.append("minimi_oltre_budget")
            if sum(upper[node] for node in selected) < 1 - tolerance:
                reasons.append("massimi_insufficienti_per_budget")
        rows.append({"raw_sample_id": sample["raw_sample_id"],
                     "bitstring": "".join(str(bit) for bit in sample["delta"]),
                     "occorrenze": sample["occurrence_count"],
                     "indipendente": validation.is_independent_set,
                     "fattibile_portafoglio": not reasons if bounds_available or reasons else None,
                     "motivi_non_fattibilita": tuple(reasons),
                     "archi_violati": validation.num_violated_edges,
                     "asset_selezionati": validation.num_selected,
                     "peso_MWIS": validation.selection_weight,
                     "provider": sample.get("source_provider_id"),
                     "backend": sample.get("source_backend_id")})
    return sorted(rows, key=lambda row: (-row["occorrenze"], row["bitstring"]))


def sampling_summary(view: PortfolioRunView) -> dict:
    """Report raw occurrence statistics separately from candidate post-processing."""
    rows = sampling_rows(view)
    total = sum(row["occorrenze"] for row in rows)
    valid = sum(row["occorrenze"] for row in rows if row["indipendente"])
    return {**mis_sample_counts(view), "bitstring_distinti": len({row["bitstring"] for row in rows}), "occorrenze_raw": total,
            "occorrenze_indipendenti": valid, "occorrenze_non_indipendenti": total - valid,
            "occorrenze_indipendenti_fattibili": sum(row["occorrenze"] for row in rows
                if row["indipendente"] and row["fattibile_portafoglio"] is True),
            "occorrenze_indipendenti_non_fattibili": sum(row["occorrenze"] for row in rows
                if row["indipendente"] and row["fattibile_portafoglio"] is False),
            "frazione_indipendente": valid / total if total else None,
            "nota": "Presolve: occorrenze deterministiche, non shot fisici." if view.payload.get("presolve_applied") else "Campioni raw prima di repair/completamento."}


def exact_diagnostic(view: PortfolioRunView, max_nodes: int = 16) -> dict:
    """Compute bounded exact MWIS diagnostics without calling a provider or solver SDK."""
    if isinstance(max_nodes, bool) or not isinstance(max_nodes, int) or not 0 <= max_nodes <= 20:
        raise ValueError("Exact diagnostic limit must be an integer between 0 and 20.")
    if view.graph is None or len(view.graph.node_ids) > max_nodes:
        return {"disponibile": False, "motivo": f"Grafo assente o oltre il limite esplicito di {max_nodes} nodi."}
    graph = view.graph
    qubo = build_mwis_qubo(graph, max(graph.node_weights.values(), default=0) + 1)
    exact = solve_exact_mwis(graph, qubo, exact_solver_max_variables=max_nodes)
    return {"disponibile": True, **exact.to_dict(),
            "selected_ids": [node for node, bit in zip(graph.node_ids, exact.delta, strict=True) if bit]}


def allocation_rows(view: PortfolioRunView, baseline: PortfolioRunView | None = None) -> list[dict]:
    """Extract adopted, postchecked allocations; refuse comparisons across problems."""
    if baseline is not None and view.analysis.artifacts.problem != baseline.analysis.artifacts.problem:
        raise ValueError("Cannot compare allocations from different original problems.")
    values = {}
    for label, run in (("run", view), ("baseline", baseline)):
        if run is None:
            continue
        result = run.analysis.artifacts.result
        status = result.get("run_result") or {}
        postcheck = result.get("postcheck_result") or {}
        if status.get("adoption_status") != "adopted" or postcheck.get("is_feasible", postcheck.get("postcheck_feasible")) is not True:
            raise ValueError(f"{label}: no adopted, postchecked allocation is available.")
        variables = (result.get("classical_result") or {}).get("variable_values") or {}
        values[label] = variables
        if any(isinstance(variables.get(f"x__{node}"), bool)
               or not isinstance(variables.get(f"x__{node}"), (int, float))
               or not math.isfinite(variables[f"x__{node}"]) for node in run.analysis.asset_ids):
            raise ValueError(f"{label}: incomplete allocation vector.")
    return [{"asset": node, **{label: variables[f"x__{node}"] for label, variables in values.items()}}
            for node in view.analysis.asset_ids]


def plot_incompatibilities(view: PortfolioRunView):
    """Plot full-portfolio correlations, marking only persisted round edges."""
    from qreduce.notebooks.plots import plot_correlation_matrix

    analysis = view.analysis
    if analysis.correlation is None:
        print("Correlazioni non disponibili.")
        return None
    graph = view.graph
    if graph is not None and graph.node_ids != analysis.asset_ids:
        indices = [analysis.asset_ids.index(node) for node in graph.node_ids]
        correlation = tuple(tuple(analysis.correlation[i][j] for j in indices) for i in indices)
        return plot_correlation_matrix(graph.node_ids, correlation, graph, analysis.correlation_threshold)
    return plot_correlation_matrix(analysis.asset_ids, analysis.correlation, graph, analysis.correlation_threshold)


def plot_mwis_graph(view: PortfolioRunView, *, edge_curvature: float = 0.0):
    """Highlight the selected candidate union, optionally curving the saved edges."""
    from qreduce.notebooks.plots import plot_reduction_graph

    if view.graph is None:
        print("Grafo MWIS non registrato: nessun grafo inventato per la baseline.")
        return None
    return plot_reduction_graph(view.graph, view.selected_ids,
                                highlighted_label="Unione candidati scelti (prima del cap)",
                                title="Grafo MWIS target e selezione", edge_curvature=edge_curvature)


def plot_pasqal_geometry(view: PortfolioRunView, *, edge_curvature: float = 0.0):
    """Compare target and threshold graphs on the same saved physical coordinates."""
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    from qreduce.notebooks.plots import draw_graph_edge

    report = geometry_report(view)
    if not report["disponibile"]:
        print(report["motivo"])
        return None
    coordinates = report["coordinates"]
    target, geometric = set(report["target_edges"]), set(report["geometric_edges"])
    fig, axes = plt.subplots(1, 2, figsize=(16, 7))
    for ax, edges, title in zip(axes, (target, geometric),
                                ("Archi target sulle coordinate salvate", "Grafo geometrico Pasqal a soglia"), strict=True):
        for a, b in sorted(edges | (target - geometric)):
            color = "tab:red" if (a, b) not in geometric else "tab:orange" if (a, b) not in target else "0.4"
            style = "--" if (a, b) not in geometric else "-"
            draw_graph_edge(ax, coordinates[a], coordinates[b], curvature=edge_curvature,
                            color=color, linestyle=style, zorder=1)
        for node, (x_pos, y_pos) in coordinates.items():
            ax.scatter(x_pos, y_pos, s=250, color="#b7e4c7" if node in view.selected_ids else "white",
                       edgecolor="tab:blue", zorder=2)
            ax.annotate(node, (x_pos, y_pos), xytext=(5, 8), textcoords="offset points", fontsize=8)
        ax.set(title=title, xlabel="Posizione orizzontale (um)", ylabel="Posizione verticale (um)")
        ax.set_aspect("equal")
        ax.grid(alpha=.2)
    axes[1].legend(handles=[Line2D([], [], color="0.4", label="Arco comune"),
                            Line2D([], [], color="tab:red", linestyle="--", label="Target mancante"),
                            Line2D([], [], color="tab:orange", label="Arco extra")])
    fig.suptitle(f"Raggio geometrico = {report['radius_um']:g} um; non è un cutoff fisico delle interazioni")
    fig.tight_layout()
    return fig, axes


def plot_sampling(view: PortfolioRunView, top_k: int = 20):
    """Plot frequent raw bitstrings and per-node excitation frequencies."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise ValueError("top_k must be a positive integer.")
    rows = sampling_rows(view)
    if not rows:
        print("Nessun campione raw registrato.")
        return None
    total = sum(row["occorrenze"] for row in rows)
    top = rows[:top_k]
    styles = {
        (False, None): ("tab:orange", "Conflitti nel grafo MIS"),
        (True, False): ("tab:red", "MIS valido, portafoglio non fattibile"),
        (True, True): ("tab:green", "MIS valido e portafoglio fattibile"),
        (True, None): ("tab:gray", "MIS valido, fattibilità non disponibile"),
    }
    keys = [(row["indipendente"], row["fattibile_portafoglio"] if row["indipendente"] else None)
            for row in top]
    fig, axes = plt.subplots(2, 1, figsize=(14, 10))
    bars = axes[0].bar(range(len(top)), [row["occorrenze"] for row in top],
                       color=[styles[key][0] for key in keys])
    axes[0].bar_label(bars, labels=[f"{row['asset_selezionati']} asset" for row in top],
                      padding=3, fontsize=8)
    axes[0].margins(y=.15)
    axes[0].set_xticks(range(len(top)), [row["bitstring"] for row in top], rotation=70)
    axes[0].set(title=f"Top {len(top)} campioni raw per frequenza",
                ylabel="Occorrenze (non rinormalizzate sul top)")
    axes[0].legend(handles=[Patch(color=color, label=label)
                            for key, (color, label) in styles.items()
                            if key != (True, None) or key in keys])
    frequencies = [sum(row["occorrenze"] * int(row["bitstring"][i]) for row in rows) / total
                   for i in range(len(view.graph.node_ids))]
    axes[1].bar(view.graph.node_ids, frequencies, color="tab:blue")
    axes[1].tick_params(axis="x", rotation=65)
    axes[1].set(title="Frequenza raw di selezione per asset (tutti i campioni)", ylabel="Frequenza", ylim=(0, 1))
    fig.tight_layout()
    return fig, axes


def plot_allocations(view: PortfolioRunView, baseline: PortfolioRunView | None = None):
    """Plot complete final continuous allocations without renormalizing weights."""
    import matplotlib.pyplot as plt

    try:
        rows = allocation_rows(view, baseline)
    except ValueError as error:
        print(f"Allocazioni non confrontabili: {error}")
        return None
    fig, ax = plt.subplots(figsize=(14, 5))
    positions = list(range(len(rows)))
    width = .38 if baseline else .7
    ax.bar([i - width / 2 if baseline else i for i in positions], [r["run"] for r in rows],
           width, label=str(view.analysis.artifacts.manifest["run_id"]))
    if baseline:
        ax.bar([i + width / 2 for i in positions], [r["baseline"] for r in rows], width,
               label=str(baseline.analysis.artifacts.manifest["run_id"]))
    ax.set_xticks(positions, [r["asset"] for r in rows], rotation=60)
    ax.set(title="Allocazioni finali adottate e postchecked", ylabel="Peso continuo x")
    ax.legend()
    ax.grid(axis="y", alpha=.3)
    fig.tight_layout()
    return fig, ax


def comparison_table(rows: list[dict]):
    """Build a compact comparison table without changing the source records."""
    import pandas as pd

    return pd.DataFrame(rows).drop(
        columns=[
            "tolerances", "ottimalita_originale", "ottimalita_residuo",
            "runtime_totale_s", "valid_count", "invalid_count", "is_complete",
        ],
        errors="ignore",
    )


def comparison_summary(view: PortfolioRunView, baseline: PortfolioRunView | None = None) -> list[dict]:
    """Compare saved objectives only for identical problems and valid allocations."""
    try:
        allocation_rows(view, baseline)
    except ValueError as error:
        return [{"confrontabile": False, "motivo": str(error)}]
    rows = []
    for run in (view, baseline):
        if run is None:
            continue
        result = run.analysis.artifacts.result
        classical = result["classical_result"]
        rows.append({"run_id": run.analysis.artifacts.manifest["run_id"],
                     "obiettivo": classical.get("objective_value"),
                     "ottimalita_originale": result.get("original_problem_optimality_claim"),
                     "ottimalita_residuo": result.get("residual_problem_optimality_claim"),
                     "runtime_totale_s": result.get("metrics", {}).get("end_to_end_runtime_seconds"),
                     **run.analysis.solution_summary()})
    return rows