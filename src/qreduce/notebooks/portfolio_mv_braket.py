"""Read and validate local, published PTF12 Braket artifacts; no AWS imports or calls."""

import json
import math
import re
from dataclasses import asdict, dataclass
from itertools import accumulate
from pathlib import Path

from qreduce.experiments.artifacts import (
    ExperimentArtifactError,
    first_round_canonical_problem,
)
from qreduce.experiments.portfolio_mv.identity import (
    portfolio_identity,
    require_matching_identity,
)
from qreduce.mwis import build_mwis_qubo
from qreduce.mwis.energy import qubo_energy
from qreduce.mwis.exact import solve_exact_mwis
from qreduce.notebooks.portfolio_mv import (
    PortfolioRunView,
    allocation_rows,
    load_run_view,
    sampling_rows,
    sampling_summary,
)

SV1_ARN = "arn:aws:braket:::device/quantum-simulator/amazon/sv1"
BASELINE_RUN = "ptf_12_classic"
SV1_RUN = "ptf_12_aws_braket_sv1"
QPU_RUN = "ptf_12_aws_braket_qpu"
QPU_RECOVERED_RUN = "ptf_12_aws_braket_qpu_recovered"
QPU_HISTORICAL_REPORT = Path("docs/experiments/evidence/ptf12_braket_qpu_2026-12-02.json")


@dataclass(frozen=True, slots=True)
class BraketNotebookRun:
    """Explicit absence or a complete, validated local run ready for presentation."""

    status: str
    message: str
    view: PortfolioRunView | None = None
    metadata: dict | None = None


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _positive_int(value):
    return type(value) is int and value > 0


def _arn(value, resource):
    return (
        isinstance(value, str)
        and re.fullmatch(
            rf"arn:aws(?:-[a-z]+)*:braket:[\w-]+:[0-9]{{12}}:{resource}/[^\s]+",
            value,
        )
        is not None
    )


def _is_qpu_arn(value):
    return isinstance(value, str) and re.fullmatch(
        r"arn:aws(?:-[a-z]+)*:braket:[\w-]+::device/qpu/[^/\s]+/[^\s]+", value,
    ) is not None


def _point(values, reps):
    return (
        isinstance(values, list)
        and len(values) == 2 * reps
        and all(map(_number, values))
    )


def _validate_worker(view, metadata):
    qaoa, result = metadata["qaoa"], metadata["result"]
    if type(result["schema_version"]) is not int or result["schema_version"] != 1:
        raise ValueError("Versione del risultato worker non supportata.")
    if result["device_arn"] != metadata["device_arn"]:
        raise ValueError("Device del worker diverso dal device effettivo dichiarato.")
    reps, budget = qaoa["reps"], qaoa["max_evaluations"]
    eval_shots, final_shots = qaoa["evaluation_shots"], qaoa["final_shots"]
    if not all(map(_positive_int, (reps, budget, eval_shots, final_shots))):
        raise ValueError("Budget QAOA non valido.")
    evaluations = result["evaluations"]
    if not isinstance(evaluations, list) or not 1 <= len(evaluations) <= budget:
        raise ValueError("Traccia QAOA mancante o oltre il budget di valutazioni.")
    tasks = []
    for row in evaluations:
        if (
            not _point(row["parameters"], reps)
            or not _number(row["objective"])
            or not _positive_int(row["shots"])
            or row["shots"] != eval_shots
            or not _arn(row["task_arn"], "quantum-task")
        ):
            raise ValueError(
                "Parametri, costo, shot o ARN non validi nella traccia QAOA."
            )
        tasks.append(row["task_arn"])
    initial = qaoa.get("initial_parameters")
    if initial is not None and (
        not _point(initial, reps) or initial != evaluations[0]["parameters"]
    ):
        raise ValueError(
            "Il primo punto valutato non coincide con l'inizializzazione registrata."
        )
    best = min(row["objective"] for row in evaluations)
    if (
        not _number(result["best_objective"])
        or result["best_objective"] != best
        or not _point(result["best_parameters"], reps)
        or not any(
            row["objective"] == best and row["parameters"] == result["best_parameters"]
            for row in evaluations
        )
        or type(result["optimizer_success"]) is not bool
        or not isinstance(result["optimizer_message"], str)
    ):
        raise ValueError("Risultato dell'ottimizzatore incompatibile con la traccia.")
    final_task = result["final_task_arn"]
    if (
        not _arn(final_task, "quantum-task")
        or len({*tasks, final_task}) != len(tasks) + 1
    ):
        raise ValueError("Servono ARN distinti per valutazioni e campionamento finale.")
    counts = result["final_counts"]
    if (
        not isinstance(counts, dict)
        or not _positive_int(result["final_shots"])
        or result["final_shots"] != final_shots
        or any(
            not isinstance(bits, str)
            or len(bits) != len(view.graph.node_ids)
            or set(bits) - {"0", "1"}
            or not _positive_int(count)
            for bits, count in counts.items()
        )
        or sum(counts.values()) != final_shots
    ):
        raise ValueError(
            "Conteggi finali incompatibili con ordine binario o budget shot."
        )
    rows = sampling_rows(
        view
    )  # checks the persisted sample order against the canonical graph
    if (
        len(rows) != len(counts)
        or any(
            row["bitstring"] not in counts
            or not _positive_int(row["occorrenze"])
            or counts[row["bitstring"]] != row["occorrenze"]
            for row in rows
        )
        or {row["bitstring"] for row in rows} != counts.keys()
    ):
        raise ValueError(
            "Campioni raw non corrispondenti ai conteggi worker in ordine canonico."
        )


def _canonical_qubo(view):
    raw = first_round_canonical_problem(view.analysis.artifacts)["qubo"]
    return build_mwis_qubo(
        view.graph, raw["lambda_edge"], allow_noncertifying_penalty=True
    )


def _validate_saved_identity(view, metadata):
    if (
        view.graph is None
        or len(view.graph.node_ids) != 12
        or len(view.graph.edges) != 2
        or _canonical_qubo(view).lambda_edge != 2.0
    ):
        raise ValueError(
            "Il run non ha la struttura PTF12 attesa (12 nodi, 2 archi, lambda_edge=2)."
        )
    artifacts = view.analysis.artifacts
    identity = asdict(portfolio_identity(artifacts.run_directory))
    recorded = metadata.get("problem_identity")
    experiment = artifacts.experiment_metadata or {}
    if recorded is None and experiment.get("braket_run_id"):
        # Generic Braket publications store the first-round identity at run level.
        recorded = experiment.get("problem_identity")
    if recorded is None:
        raise ValueError("Identità Braket mancante negli artefatti locali.")
    if recorded != identity:
        raise ValueError(
            "L'identità registrata dal job non coincide con problema, grafo e QUBO locali."
        )
    if experiment.get("braket_run_id") and experiment.get("problem_identity") != identity:
        raise ValueError("L'identità dell'esperimento Braket non coincide con gli artefatti locali.")


def _same_reduced_policies(view, other):
    config, other_config = (
        view.analysis.artifacts.config,
        other.analysis.artifacts.config,
    )
    for key in ("reduction", "classical_solve"):
        if (
            key not in config
            or key not in other_config
            or config[key] != other_config[key]
        ):
            raise ValueError(f"Policy diversa: {key}.")


def _portfolio_record(view):
    allocation_rows(view)  # verifies an adopted allocation and a positive post-check
    artifact = view.analysis.artifacts
    result = artifact.result
    if artifact.manifest.get("run_status") != "success":
        raise ValueError("Il run del portafoglio non è completato con successo.")
    objective = result["postcheck_result"]["objective_recomputed"]
    if not _number(objective) or result["objective_sense"] != "minimize":
        raise ValueError(
            "Obiettivo originale ricalcolato non disponibile o verso inatteso."
        )
    return {
        "obiettivo_originale_ricalcolato": objective,
        "stato_solver_classico": result["run_result"].get("classical_solver_status"),
        "ottimalita_originale": result.get("original_problem_optimality_claim"),
        "ottimalita_residuo": result.get("residual_problem_optimality_claim"),
        "conteggi_originali": result.get("original_variable_counts"),
        "conteggi_residui": result.get("residual_variable_counts"),
        "dominio_finale": view.analysis.retained_item_ids,
        "postcheck": result["postcheck_result"],
    }


def load_braket_ptf12(output_root, run_id, *, device_type=None):
    """Validate complete PTF12 results using only the selected run's artifacts."""
    if device_type not in {None, "SIMULATOR", "QPU"}:
        raise ValueError("device_type must be SIMULATOR or QPU")
    root = Path(output_root)
    if not run_id or Path(run_id).name != run_id or run_id in {".", ".."}:
        raise ValueError("run_id must identify a direct output subdirectory.")
    directory = root / run_id
    if not directory.exists():
        return BraketNotebookRun(
            "non eseguito",
            "Nessun artefatto locale; questa assenza non attesta lo stato su AWS.",
        )
    if not (directory / "run_manifest.json").is_file():
        return BraketNotebookRun(
            "incompleto", "Manifest di pubblicazione locale non disponibile."
        )
    try:
        view = load_run_view(root, run_id)
        execution = view.round_result.get("mis_execution_result") or {}
        metadata = (execution.get("effective_execution_parameters") or {}).get(
            "aws_braket"
        ) or {}
        manifest = view.analysis.artifacts.manifest
        if (
            manifest["run_status"] != "success"
            or execution.get("completion_status") != "completed"
        ):
            state = (
                manifest["run_status"],
                execution.get("completion_status"),
                metadata.get("job_state"),
            )
            return BraketNotebookRun(
                "incompleto", f"Run, solve MWIS, stato Braket: {state}.", metadata=metadata,
            )
        if metadata.get("job_state") != "COMPLETED" or not metadata.get("result"):
            return BraketNotebookRun(
                "incompleto",
                "Metadati del job completato o risultato worker non disponibili.",
            )
        actual_type = metadata["device_type"]
        if actual_type not in {"SIMULATOR", "QPU"} or (
            device_type is not None and actual_type != device_type
        ):
            raise ValueError(
                "Tipo del device effettivo diverso da quello richiesto dal notebook."
            )
        device = metadata["device_arn"]
        if (
            device != execution["effective_device_id"]
            or not _arn(metadata["job_arn"], "job")
            or (actual_type == "SIMULATOR" and device != SV1_ARN)
            or (
                actual_type == "QPU"
                and not _is_qpu_arn(device)
            )
        ):
            raise ValueError(
                "Identificatori del device effettivo o del job Braket incompatibili."
            )
        _validate_saved_identity(view, metadata)
        _validate_worker(view, metadata)
        _portfolio_record(view)
        return BraketNotebookRun(
            "validato",
            "Identità, risultati e post-check coerenti negli artefatti locali Braket.",
            view,
            metadata,
        )
    except (
        ExperimentArtifactError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as error:
        return BraketNotebookRun("non validato", str(error))


def load_braket_qpu_prefer_recovered(output_root, run_id):
    """For the original pilot, prefer a newer published recovery to stale local status."""
    run = load_braket_ptf12(output_root, run_id, device_type="QPU")
    if run_id != QPU_RUN or run.status == "validato":
        return run
    recovered = load_braket_ptf12(
        output_root, QPU_RECOVERED_RUN, device_type="QPU",
    )
    primary = (run.metadata or {}).get("job_arn")
    recovery = recovered.metadata or {}
    if (
        recovery.get("job_arn")
        and (primary == recovery["job_arn"] or run.status == "non eseguito")
        and (recovered.status == "validato" or recovery.get("job_state") in {"FAILED", "CANCELLED"})
    ):
        return recovered
    return run


def load_braket_notebook_run(output_root, run_id):
    """Select a local run and prefer the correlated recovery for the QPU pilot."""
    if run_id == QPU_RUN:
        return load_braket_qpu_prefer_recovered(output_root, run_id)
    return load_braket_ptf12(output_root, run_id)


def braket_qpu_historical_report(repository_root, run_id):
    """Return the checked-in historical report, never a Portfolio run or sample source."""
    if run_id not in {QPU_RUN, QPU_RECOVERED_RUN}:
        return None
    with (Path(repository_root) / QPU_HISTORICAL_REPORT).open(encoding="utf-8") as source:
        report = json.load(source)
    if report["scope"] != "historical_partial_evaluations":
        raise ValueError("Il resoconto storico non è un risultato Portfolio MV.")
    return report


def braket_partial_trace(repository_root, run_id, run):
    """Return checkpoint evidence or the separately labelled historical report."""
    metadata = run.metadata or {}
    if run.view is not None or run.status != "incompleto":
        return None
    if rows := metadata.get("partial_evaluations"):
        return {
            "summary": {"fonte": "Checkpoint locale", "job_state": metadata.get("job_state")},
            "evaluations": rows,
        }
    if metadata.get("job_state") == "CANCELLED":
        try:
            report = braket_qpu_historical_report(repository_root, run_id)
        except FileNotFoundError:
            return None
        if report is not None:
            return {**report, "summary": {"fonte": "Resoconto storico", **report["summary"]}}
    return None


def braket_run_summary(run):
    """Present verified run status and distinguish configured and observed resource use."""
    if run.view is None:
        metadata = run.metadata or {}
        return {"stato": run.status, "nota": run.message, **{
            key: metadata[key] for key in (
                "job_state", "device_arn", "poll_error_category", "partial_diagnostic",
            ) if metadata.get(key) is not None
        }}
    meta = run.metadata
    result = meta["result"]
    execution = run.view.round_result["mis_execution_result"]
    return {
        "stato": run.status,
        "nota": run.message,
        "job_arn": meta["job_arn"],
        "job_state": meta["job_state"],
        "device_arn": meta["device_arn"],
        "device_type": meta["device_type"],
        "provider_effettivo": execution.get("effective_provider_id"),
        "backend_effettivo": execution.get("effective_backend_id"),
        "identita_ptf12": meta["problem_identity"],
        "qaoa": meta["qaoa"],
        "inizializzazione_osservata": result["evaluations"][0]["parameters"],
        "valutazioni_registrate": len(result["evaluations"]),
        "shot_valutazioni": sum(row["shots"] for row in result["evaluations"]),
        "shot_finali": result["final_shots"],
        "miglior_punto_valutato": result["best_parameters"],
        "miglior_costo_misurato": result["best_objective"],
        "optimizer_success": result["optimizer_success"],
        "optimizer_message": result["optimizer_message"],
        "stima_risorse": meta.get("resource_estimate"),
        "costo_effettivo": meta.get("actual_cost"),
    }


def braket_task_rows(run):
    """List all saved task IDs, keeping the final sampling independent of the QAOA trace."""
    if run.view is None:
        return []
    result = run.metadata["result"]
    return [
        {"fase": "valutazione", "indice": i, **row}
        for i, row in enumerate(result["evaluations"])
    ] + [
        {
            "fase": "campionamento finale",
            "indice": None,
            "task_arn": result["final_task_arn"],
            "parameters": result["best_parameters"],
            "shots": result["final_shots"],
            "objective": None,
        },
    ]


def braket_mwis_report(run):
    """Use the canonical QUBO and compare final raw samples to the exact small-instance solution."""
    if run.view is None:
        return {"stato": run.status, "nota": run.message}
    view = run.view
    qubo = _canonical_qubo(view)
    exact = solve_exact_mwis(view.graph, qubo, exact_solver_max_variables=12)
    rows = sampling_rows(view)
    counts = run.metadata["result"]["final_counts"]
    energies = {bits: qubo_energy(qubo, tuple(map(int, bits))) for bits in counts}
    best_weight = max(
        (row["peso_MWIS"] for row in rows if row["indipendente"]), default=None
    )
    return {
        "qubo_canonica": qubo.to_dict(),
        "esatto": exact.to_dict(),
        "campionamento": sampling_summary(view),
        "peso_indipendente_raw_migliore": best_weight,
        "gap_peso_mwis": max(0.0, exact.selection_weight - best_weight)
        if best_weight is not None and exact.is_certified_mwis_optimum
        else None,
        "costo_raw_minimo": min(energies.values()),
        "gap_costo_qubo": min(energies.values()) - exact.qubo_energy,
        "costo_medio_campionamento_finale": sum(
            energy * counts[bits] for bits, energy in energies.items()
        )
        / run.metadata["result"]["final_shots"],
    }


def braket_portfolio_report(run):
    """Present the saved residual solve and positive original-problem post-check."""
    if run.view is None:
        return {"stato": run.status, "nota": run.message}
    return _portfolio_record(run.view)


def plot_braket_partial_trace(evidence):
    """Plot only recorded evaluations; never add a final sampling point."""
    rows = evidence["evaluations"]
    indices = [row.get("evaluation", i) for i, row in enumerate(rows, start=1)]
    costs = [row.get("objective", row.get("mean_qubo")) for row in rows]
    if not costs or not all(map(_number, costs)):
        return None
    state = evidence["summary"].get("job_state")
    title = "Traccia parziale — job cancellato" if state == "CANCELLED" else "Traccia parziale QAOA"
    return _plot_braket_costs(indices, costs, title=title)


def plot_braket_trace(run):
    """Plot measured QAOA costs, observed running minimum and separate final mean."""
    if run.view is None:
        return None
    result = run.metadata["result"]
    costs = [row["objective"] for row in result["evaluations"]]
    qubo = _canonical_qubo(run.view)
    final_mean = (
        sum(
            qubo_energy(qubo, tuple(map(int, bits))) * count
            for bits, count in result["final_counts"].items()
        )
        / result["final_shots"]
    )
    return _plot_braket_costs(range(len(costs)), costs, final_mean=final_mean)


def _plot_braket_costs(indices, costs, *, final_mean=None, title=None):
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(indices, costs, "o-", label="Valutazioni QAOA")
    ax.step(
        indices,
        list(accumulate(costs, min)),
        where="post",
        label="Minimo osservato",
    )
    if final_mean is not None:
        ax.scatter(
            len(costs), final_mean, marker="*", s=130, label="Campionamento finale separato"
        )
    if title:
        ax.set_title(title)
    ax.set(
        xlabel="Indice valutazione" if final_mean is None else "Indice valutazione (da zero; finale a destra)",
        ylabel="Costo medio QUBO (offset incluso)",
    )
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    return fig, ax


def comparison_rows(
    output_root,
    run,
    *,
    sv1_id=SV1_RUN,
    include_sv1=False,
    baseline_id=BASELINE_RUN,
    reduced_ids=(),
    sv1_root=None,
):
    """Compare locally validated Braket, reduced and classical runs."""
    if run.view is None:
        return [{"stato": run.status, "nota": run.message}]
    target = run.view
    target_id = target.analysis.artifacts.manifest["run_id"]
    target_identity = portfolio_identity(target.analysis.artifacts.run_directory)
    target_qaoa = run.metadata["qaoa"]
    scenarios = list(reduced_ids)
    if baseline_id:
        scenarios.append(baseline_id)
    if include_sv1:
        scenarios.insert(0, sv1_id)
    rows = []
    for run_id in dict.fromkeys([target_id, *scenarios]):
        record = {"run_id": run_id}
        try:
            braket = run if run_id == target_id else None
            if run_id != target_id and include_sv1 and run_id == sv1_id:
                braket = load_braket_ptf12(
                    sv1_root if sv1_root is not None else output_root,
                    run_id,
                    device_type="SIMULATOR",
                )
                if braket.view is None:
                    rows.append(
                        {**record, "stato": braket.status, "nota": braket.message}
                    )
                    continue
            other = braket.view if braket else load_run_view(output_root, run_id)
            _compare_portfolio(
                target, other, target_identity, baseline=run_id == baseline_id
            )
            portfolio = _portfolio_record(other)
            samples = sampling_rows(other)
            best_weight = max(
                (row["peso_MWIS"] for row in samples if row["indipendente"]),
                default=None,
            )
            record.update(
                stato="confrontabile",
                obiettivo_originale_ricalcolato=portfolio[
                    "obiettivo_originale_ricalcolato"
                ],
                dominio_finale=portfolio["dominio_finale"],
                ottimalita_originale=portfolio["ottimalita_originale"],
                stato_solver_classico=portfolio["stato_solver_classico"],
                miglior_peso_mwis_raw=best_weight,
                frazione_indipendente=sampling_summary(other)["frazione_indipendente"] if samples else None,
            )
            if braket and run_id != target_id:
                record.update(_braket_settings_comparison(run, target_qaoa, braket))
            rows.append(record)
        except (
            ExperimentArtifactError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as error:
            rows.append(
                {"run_id": run_id, "stato": "non confrontabile", "nota": str(error)}
            )
    return rows


def braket_qpu_comparison_rows(output_root, run, *, baseline_id=BASELINE_RUN):
    """Compare a validated QPU run with its recorded SV1 and canonical peers."""
    from qreduce.experiments.portfolio_mv.braket_ptf12 import ptf12_reference_runs

    if run.view is not None and run.metadata["device_type"] != "QPU":
        return []
    if run.view is None:
        return [{"stato": run.status, "nota": run.message}]
    reference = run.view.analysis.artifacts.experiment_metadata.get("braket_sv1_reference")
    reference_path = Path(reference) if reference else None
    # Prefer the declared path if it is still available; artifacts may also
    # have been relocated together for offline analysis.
    reference_root = reference_path.parent if reference_path and reference_path.is_dir() else output_root
    return comparison_rows(
        output_root, run, sv1_id=reference_path.name if reference_path else SV1_RUN,
        include_sv1=True, baseline_id=baseline_id, reduced_ids=ptf12_reference_runs(output_root),
        sv1_root=reference_root,
    )


def _compare_portfolio(target, other, identity, *, baseline):
    if target.analysis.artifacts.problem != other.analysis.artifacts.problem:
        raise ValueError("Problema originale diverso.")
    if baseline:
        if (
            not other.analysis.artifacts.is_classical_only
            or other.analysis.artifacts.round_results
        ):
            raise ValueError("La baseline indicata non è classica senza riduzione.")
        return
    require_matching_identity(
        identity, portfolio_identity(other.analysis.artifacts.run_directory)
    )
    _same_reduced_policies(target, other)


def load_optional_classical_baseline(output_root, run, baseline_id=BASELINE_RUN):
    """Return a compatible classical-only view or a diagnostic, without blocking Braket analysis."""
    if run.view is None or not baseline_id:
        return None, None
    try:
        baseline = load_run_view(output_root, baseline_id)
        _compare_portfolio(run.view, baseline, None, baseline=True)
        _portfolio_record(baseline)
    except (ExperimentArtifactError, ValueError, KeyError, TypeError, AttributeError) as error:
        return None, f"Baseline {baseline_id} non disponibile o non confrontabile: {error}"
    return baseline, None


def _braket_settings_comparison(target, target_qaoa, other):
    other_qaoa = other.metadata["qaoa"]
    same_initial = (
        target.metadata["result"]["evaluations"][0]["parameters"]
        == other.metadata["result"]["evaluations"][0]["parameters"]
    )
    return {
        "stesso_circuito_logico_e_punto_iniziale": same_initial
        and target_qaoa["reps"] == other_qaoa["reps"],
        "differenze_budget": {
            key: {"target": target_qaoa[key], "riferimento": other_qaoa[key]}
            for key in ("max_evaluations", "evaluation_shots", "final_shots")
            if target_qaoa[key] != other_qaoa[key]
        },
    }
