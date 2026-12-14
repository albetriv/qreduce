"""Exercise the two read-only Braket notebooks with hash-checked synthetic artifacts."""

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from qreduce.artifacts.metadata import sha256_hex
from qreduce.experiments.artifacts import ExperimentArtifactError
from qreduce.experiments.portfolio_mv.identity import portfolio_identity
from qreduce.notebooks.portfolio_mv import available_runs, load_run_view
from qreduce.notebooks.portfolio_mv_braket import (
    BASELINE_RUN,
    QPU_RECOVERED_RUN,
    QPU_RUN,
    SV1_ARN,
    SV1_RUN,
    braket_mwis_report,
    braket_partial_trace,
    braket_portfolio_report,
    braket_qpu_comparison_rows,
    braket_task_rows,
    comparison_rows,
    load_braket_ptf12,
    load_braket_qpu_prefer_recovered,
    load_optional_classical_baseline,
    plot_braket_partial_trace,
)

QPU_ARN = "arn:aws:braket:us-east-1::device/qpu/provider/test-device"
PREFIX = "arn:aws:braket:us-east-1:123456789012:"
ROUND_FILE = "round_00_result.json"
NODE_IDS = [f"a{i:02}" for i in range(12)]
INDEPENDENT = "101011111111"
CONFLICT = "110000000000"


def publish(root, run_id, *, metadata=None, classic=False):
    directory = root / run_id
    directory.mkdir()
    config = {
        "reduction": {"max_reduction_rounds": 0 if classic else 1},
        "classical_solve": {"random_seed": 7},
    }
    problem = {"asset_ids": NODE_IDS}
    result = {
        "run_result": {
            "adoption_status": "adopted",
            "classical_solver_status": "optimal",
        },
        "objective_sense": "minimize",
        "final_retained_item_ids": NODE_IDS[:7],
        "postcheck_result": {"postcheck_feasible": True, "objective_recomputed": -0.25},
        "classical_result": {
            "variable_values": {
                f"x__{n}": float(i == 0) for i, n in enumerate(NODE_IDS)
            }
        },
    }
    files = {
        "config_used.json": config,
        "problem.json": problem,
        "run_result.json": result,
        "experiment_metadata.json": {},
    }
    if not classic:
        edges = [NODE_IDS[:2], NODE_IDS[2:4]]
        weights = {n: 1.0 - i / 20 for i, n in enumerate(NODE_IDS)}
        graph = {
            "node_ids": NODE_IDS,
            "node_weights": weights,
            "edges": edges,
            "edge_reasons": {str(tuple(e)): "test" for e in edges},
            "graph_policy_id": "test",
            "graph_policy_version": "1",
        }
        qubo = {
            "node_order": NODE_IDS,
            "linear": {n: -v for n, v in weights.items()},
            "quadratic": {str(tuple(e)): 2.0 for e in edges},
            "offset": 0.0,
            "lambda_edge": 2.0,
            "proof_condition_satisfied": True,
        }
        execution = {
            "completion_status": "completed",
            "samples": [
                {
                    "raw_sample_id": bits,
                    "delta": list(map(int, bits)),
                    "occurrence_count": count,
                    "node_order": NODE_IDS,
                }
                for bits, count in [(INDEPENDENT, 8), (CONFLICT, 2)]
            ],
        }
        if metadata:
            execution.update(
                effective_provider_id="aws_braket",
                effective_backend_id="aws_braket_hybrid",
                effective_device_id=metadata["device_arn"],
                effective_execution_parameters={"aws_braket": metadata},
            )
        files[ROUND_FILE] = {
            "round_index": 0,
            "mis_execution_result": execution,
            "mis_compilation_result": {
                "compiled_job": {
                    "node_order": NODE_IDS,
                    "compiled_problem": {"graph": graph, "qubo": qubo},
                },
            },
        }
    files["run_manifest.json"] = {
        "artifact_schema_version": "1.1",
        "experiment_id": "synthetic-portfolio",
        "run_id": run_id,
        "run_status": "success",
        "created_at": "fixture",
        "round_count": int(not classic),
        "is_classical_only": classic,
        "files": {name: sha256_hex(data) for name, data in files.items()},
    }
    for name, data in files.items():
        (directory / name).write_text(json.dumps(data))
    if metadata is not None and "problem_identity" not in metadata:
        identity = asdict(portfolio_identity(directory))
        rewrite(
            directory,
            ROUND_FILE,
            lambda row: row["mis_execution_result"]["effective_execution_parameters"][
                "aws_braket"
            ].update(problem_identity=identity),
        )
    return directory


def metadata(device_type):
    device = SV1_ARN if device_type == "SIMULATOR" else QPU_ARN
    initial = [0.8, 0.4]
    return {
        "job_arn": PREFIX + "job/example",
        "job_state": "COMPLETED",
        "device_arn": device,
        "device_type": device_type,
        "qaoa": {
            "reps": 1,
            "max_evaluations": 2,
            "evaluation_shots": 5,
            "final_shots": 10,
            "initial_parameters": initial,
        },
        "result": {
            "schema_version": 1,
            "device_arn": device,
            "best_parameters": initial,
            "best_objective": -1.0,
            "optimizer_success": False,
            "optimizer_message": "budget",
            "evaluations": [
                {
                    "parameters": initial,
                    "shots": 5,
                    "objective": -1.0,
                    "task_arn": PREFIX + "quantum-task/one",
                }
            ],
            "final_counts": {INDEPENDENT: 8, CONFLICT: 2},
            "final_shots": 10,
            "final_task_arn": PREFIX + "quantum-task/final",
        },
    }


def rewrite(directory, filename, mutate, *, rehash=True):
    path = directory / filename
    data = json.loads(path.read_text())
    mutate(data)
    path.write_text(json.dumps(data))
    if rehash:
        manifest_path = directory / "run_manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["files"][filename] = sha256_hex(data)
        manifest_path.write_text(json.dumps(manifest))


@pytest.mark.parametrize("case", ["missing", "null", "bad_round", "bad_experiment", "legacy"])
def test_generic_braket_identity_fallback(tmp_path, case):
    directory = publish(tmp_path, SV1_RUN, metadata=metadata("SIMULATOR"))
    identity = asdict(portfolio_identity(directory))

    def set_round_identity(row):
        braket = row["mis_execution_result"]["effective_execution_parameters"]["aws_braket"]
        braket.pop("problem_identity")
        if case in {"null", "bad_experiment"}:
            braket["problem_identity"] = None
        elif case == "bad_round":
            braket["problem_identity"] = {**identity, "qubo_sha256": "wrong"}

    rewrite(directory, ROUND_FILE, set_round_identity)
    rewrite(directory, "experiment_metadata.json", lambda row: row.update({
        **({"braket_run_id": SV1_RUN} if case != "legacy" else {}),
        "problem_identity": {**identity, "graph_sha256": "wrong"}
        if case == "bad_experiment" else identity,
    }))
    run = load_braket_ptf12(tmp_path, SV1_RUN, device_type="SIMULATOR")
    assert run.status == ("validato" if case in {"missing", "null"} else "non validato")


def test_notebook_loads_only_supported_run_artifacts(tmp_path):
    current = publish(tmp_path, SV1_RUN, metadata=metadata("SIMULATOR"))
    legacy = publish(tmp_path, "legacy", metadata=metadata("SIMULATOR"))
    rewrite(legacy, "run_manifest.json", lambda row: row.update(artifact_schema_version="1.0"), rehash=False)

    view = load_run_view(tmp_path, SV1_RUN)
    assert view.round_result == json.loads((current / ROUND_FILE).read_text())
    assert available_runs(tmp_path) == [SV1_RUN]
    with pytest.raises(ExperimentArtifactError, match=r"Unsupported artifact schema version '1\.0'"):
        load_run_view(tmp_path, "legacy")


def test_missing_and_partial_are_explicit(tmp_path):
    assert (
        load_braket_ptf12(tmp_path, QPU_RUN, device_type="QPU").status == "non eseguito"
    )
    (tmp_path / QPU_RUN).mkdir()
    assert (
        load_braket_ptf12(tmp_path, QPU_RUN, device_type="QPU").status == "incompleto"
    )


@pytest.mark.parametrize("same_job", [True, False])
def test_prefers_terminal_recovery_only_for_same_job(tmp_path, same_job):
    original = metadata("QPU")
    recovery = {**original, "job_state": "CANCELLED"}
    if not same_job:
        recovery["job_arn"] += "-different"
    original["job_state"] = "RUNNING"
    for run_id, audit in ((QPU_RUN, original), (QPU_RECOVERED_RUN, recovery)):
        directory = publish(tmp_path, run_id, metadata=audit)
        rewrite(directory, "run_manifest.json", lambda row: row.update(run_status="failed"), rehash=False)
        rewrite(directory, ROUND_FILE, lambda row: row["mis_execution_result"].update(completion_status="failed"))
    run = load_braket_qpu_prefer_recovered(tmp_path, QPU_RUN)
    assert run.status == "incompleto" and run.view is None, run.message
    assert run.metadata["job_state"] == ("CANCELLED" if same_job else "RUNNING")


def test_valid_reports_and_comparison(tmp_path):
    publish(tmp_path, BASELINE_RUN, classic=True)
    publish(tmp_path, SV1_RUN, metadata=metadata("SIMULATOR"))
    qpu_meta = metadata("QPU")
    qpu_meta["qaoa"]["max_evaluations"] = 3
    publish(tmp_path, QPU_RUN, metadata=qpu_meta)
    run = load_braket_ptf12(tmp_path, QPU_RUN, device_type="QPU")
    assert run.status == "validato", run.message
    trace = braket_task_rows(run)
    assert [row["shots"] for row in trace] == [5, 10]
    assert trace[0]["objective"] == -1.0
    assert trace[-1]["objective"] is None
    report = braket_mwis_report(run)
    assert report["esatto"]["enumerated_assignment_count"] == 4096
    assert report["gap_peso_mwis"] == pytest.approx(0.0)
    assert report["campionamento"]["frazione_indipendente"] == 0.8
    assert braket_portfolio_report(run)["obiettivo_originale_ricalcolato"] == -0.25
    comparison = {
        row["run_id"]: row for row in comparison_rows(tmp_path, run, include_sv1=True)
    }
    assert comparison[BASELINE_RUN]["miglior_peso_mwis_raw"] is None
    assert comparison[SV1_RUN]["stesso_circuito_logico_e_punto_iniziale"] is True
    assert comparison[SV1_RUN]["differenze_budget"] == {
        "max_evaluations": {"target": 3, "riferimento": 2}
    }
    assert set(comparison) == {QPU_RUN, SV1_RUN, BASELINE_RUN}
    assert BASELINE_RUN not in {
        row["run_id"] for row in comparison_rows(tmp_path, run, baseline_id=None)
    }


def test_qpu_compares_recorded_sv1_and_canonical_peers(tmp_path):
    from qreduce.experiments.portfolio_mv.braket_ptf12 import PTF12_REDUCED_RUNS

    ionq_id, sv1_id = "ionq_new", "sv1_verified"
    directory = publish(tmp_path, ionq_id, metadata=metadata("QPU"))
    rewrite(directory, "experiment_metadata.json", lambda row: row.update(
        braket_sv1_reference=f"outputs/portfolio_mv/{sv1_id}",
    ))
    publish(tmp_path, sv1_id, metadata=metadata("SIMULATOR"))
    publish(tmp_path, PTF12_REDUCED_RUNS[0])
    publish(tmp_path, BASELINE_RUN, classic=True)
    run = load_braket_ptf12(tmp_path, ionq_id, device_type="QPU")
    rows = {row["run_id"]: row for row in braket_qpu_comparison_rows(tmp_path, run)}
    assert set(rows) == {ionq_id, sv1_id, *PTF12_REDUCED_RUNS, BASELINE_RUN}
    for run_id in (ionq_id, sv1_id, PTF12_REDUCED_RUNS[0], BASELINE_RUN):
        assert rows[run_id]["stato"] == "confrontabile"
    for run_id in PTF12_REDUCED_RUNS[1:]:
        assert rows[run_id]["stato"] == "non confrontabile"


def test_optional_baseline_with_different_problem_does_not_block_braket(tmp_path):
    publish(tmp_path, SV1_RUN, metadata=metadata("SIMULATOR"))
    directory = publish(tmp_path, BASELINE_RUN, classic=True)
    rewrite(directory, "problem.json", lambda problem: problem.update(risk_aversion=0.2))
    run = load_braket_ptf12(tmp_path, SV1_RUN, device_type="SIMULATOR")
    assert run.status == "validato"
    baseline, note = load_optional_classical_baseline(tmp_path, run)
    assert baseline is None
    assert "Problema originale diverso" in note


@pytest.mark.parametrize(
    "mutation, diagnostic",
    [
        ("device", "Tipo del device effettivo"),
        ("shots", "Conteggi finali"),
        ("task", "ARN distinti"),
        ("best", "ottimizzatore incompatibile"),
        ("identity", "identità registrata"),
        ("decoded", "campioni raw"),
        ("postcheck", "postchecked"),
        ("hash", "Content hash mismatch"),
    ],
)
def test_invalid_or_inconsistent_artifacts_rejected(tmp_path, mutation, diagnostic):
    meta = metadata("QPU" if mutation != "device" else "SIMULATOR")
    if mutation == "shots":
        meta["result"]["final_counts"][CONFLICT] = 3
    elif mutation == "task":
        meta["result"]["final_task_arn"] = meta["result"]["evaluations"][0]["task_arn"]
    elif mutation == "best":
        meta["result"]["best_parameters"] = [3.0, 4.0]
    elif mutation == "identity":
        meta["problem_identity"] = {"qubo_sha256": "invalid"}
    directory = publish(tmp_path, QPU_RUN, metadata=meta)
    if mutation == "decoded":
        rewrite(
            directory,
            ROUND_FILE,
            lambda d: d["mis_execution_result"]["samples"][0]["delta"].reverse(),
        )
    elif mutation in ("postcheck", "hash"):
        rewrite(
            directory,
            "run_result.json",
            lambda d: d["postcheck_result"].update(postcheck_feasible=False),
            rehash=mutation != "hash",
        )
    result = load_braket_ptf12(tmp_path, QPU_RUN, device_type="QPU")
    assert result.view is None
    assert result.status == "non validato"
    assert diagnostic.lower() in result.message.lower()


@pytest.mark.parametrize(
    "run_id,device_type", [(SV1_RUN, "SIMULATOR"), (QPU_RUN, "QPU")]
)
@pytest.mark.parametrize(
    "state", ["missing", "incomplete", "valid", "valid_without_baseline"]
)
def test_execute_notebook_cells_offline(
    tmp_path, monkeypatch, run_id, device_type, state
):
    pytest.importorskip("pandas")
    pytest.importorskip("IPython")
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    monkeypatch.setattr(plt, "show", lambda: None)
    if state.startswith("valid"):
        publish(tmp_path, run_id, metadata=metadata(device_type))
        if state == "valid":
            publish(tmp_path, BASELINE_RUN, classic=True)
    elif state == "incomplete":
        (tmp_path / run_id).mkdir()
    repo = Path(__file__).resolve().parents[1]
    filename = "ptf_12_reduce_aws_sv1.ipynb" if device_type == "SIMULATOR" else "ptf_12_reduce_aws_ionq.ipynb"
    notebook = repo / "notebooks/experiments/portfolio_mv" / filename
    code = [
        "".join(c["source"])
        for c in json.loads(notebook.read_text())["cells"]
        if c["cell_type"] == "code"
    ]
    monkeypatch.setattr(
        "qreduce.notebooks.portfolio_mv.find_repository_root", lambda: repo
    )
    displayed = []
    monkeypatch.setattr("IPython.display.display", displayed.append)

    def forbid_network(*args, **kwargs):
        pytest.fail("A read-only notebook attempted network access")

    monkeypatch.setattr("socket.socket.connect", forbid_network)
    namespace = {}
    try:
        exec(compile(code[0], str(notebook), "exec"), namespace)  # noqa: S102 -- checked-in notebook cells
        namespace["OUTPUT_ROOT"] = tmp_path
        for cell in code[1:]:
            if cell.startswith("RUN_ID = "):
                # Exercise the historical fixture ID with the current notebook template.
                _, _, remainder = cell.partition("\n")
                cell = f"RUN_ID = {run_id!r}\n{remainder}"
            exec(compile(cell, str(notebook), "exec"), namespace)  # noqa: S102 -- checked-in notebook cells
        assert (
            namespace["run"].status
            == {
                "missing": "non eseguito",
                "incomplete": "incompleto",
                "valid": "validato",
                "valid_without_baseline": "validato",
            }[state]
        )
        if state.startswith("valid"):
            with_baseline = state == "valid"
            assert namespace["BASELINE_RUN_ID"] == BASELINE_RUN
            assert (namespace["baseline"] is not None) == with_baseline
            assert any(
                "obiettivo" in getattr(table, "columns", ())
                and table["run_id"].tolist()
                == ([run_id, BASELINE_RUN] if with_baseline else [run_id])
                for table in displayed
            )
            allocation_ax = plt.gcf().axes[0]
            assert allocation_ax.get_legend_handles_labels()[1] == (
                [run_id, BASELINE_RUN] if with_baseline else [run_id]
            )
    finally:
        plt.close("all")


def test_notebooks_share_the_same_analysis_with_device_specific_presentation():
    root = Path(__file__).resolve().parents[1] / "notebooks/experiments/portfolio_mv"

    def sources(device):
        cells = json.loads((root / f"ptf_12_reduce_aws_{device}.ipynb").read_text())["cells"]
        return [
            (cell["id"], cell["cell_type"], "".join(
                "RUN_ID = RUN\n" if line.startswith("RUN_ID = ") else line
                for line in cell["source"]
            ))
            for cell in cells if cell["id"] != "intro"
        ]

    sv1, ionq = sources("sv1"), sources("ionq")
    assert [(cell_id, kind) for cell_id, kind, _ in sv1] == [(cell_id, kind) for cell_id, kind, _ in ionq]
    for (cell_id, _, sv1_source), (_, _, ionq_source) in zip(sv1, ionq, strict=True):
        if cell_id == "graph":
            assert "plot_mwis_graph(view, edge_curvature=0.35)" in sv1_source
        elif cell_id == "trace-note":
            # The trace commentary can differ, but the section and its code are shared.
            sv1_source, ionq_source = sv1_source.splitlines()[0], ionq_source.splitlines()[0]
        assert sv1_source == ionq_source, cell_id


def test_cancelled_qpu_trace_plots_only_historical_evaluations(tmp_path):
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    audit = {**metadata("QPU"), "job_state": "CANCELLED"}
    directory = publish(tmp_path, QPU_RUN, metadata=audit)
    rewrite(directory, "run_manifest.json", lambda row: row.update(run_status="failed"), rehash=False)
    run = load_braket_qpu_prefer_recovered(tmp_path, QPU_RUN)
    assert run.view is None
    from qreduce.notebooks.portfolio_mv_braket import QPU_HISTORICAL_REPORT

    assert braket_partial_trace(tmp_path, QPU_RUN, run) is None
    report_path = tmp_path / QPU_HISTORICAL_REPORT
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps({
        "scope": "historical_partial_evaluations",
        "summary": {"job_state": "CANCELLED"},
        "evaluations": [{"evaluation": 1, "mean_qubo": -1}, {"evaluation": 2, "mean_qubo": -2}],
    }), encoding="utf-8")
    partial = braket_partial_trace(tmp_path, QPU_RUN, run)
    assert partial["summary"]["fonte"] == "Resoconto storico"
    figure, ax = plot_braket_partial_trace(partial)
    try:
        assert list(ax.lines[0].get_xdata()) == [1, 2]
        assert not ax.collections
        assert "job cancellato" in ax.get_title()
    finally:
        plt.close(figure)
