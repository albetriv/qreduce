"""Read-only QPU notebook presentation and metadata regressions."""

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from qreduce.notebooks.portfolio_mv import (
    ibm_qpu_job_rows,
    ibm_qpu_summary,
    plot_ibm_qaoa_trace,
)


def make_view(params=None, compilation=None):
    return SimpleNamespace(round_result={
        "mis_execution_result": {
            "effective_device_id": "offline-qpu", "completion_status": "completed",
            "effective_execution_parameters": params or {},
        },
        "mis_compilation_result": {"compiled_job": {
            "effective_compilation_parameters": compilation or {},
        }},
    })


def test_summary_preserves_evaluation_limit_stop_without_claiming_execution_failed():
    view = make_view({
        "qaoa_optimizer_success": False, "qaoa_optimizer_message": "MAXFUN",
        "qaoa_maxiter": 2, "qaoa_evaluations": 2, "shots": 100,
        "total_shots_submitted": 300, "maximum_total_shots": 300,
        "jobs": [{"submission_id": "eval:0"}, {"submission_id": "eval:1"},
                 {"submission_id": "final"}],
    }, {"algorithm": "variational_qaoa"})
    summary = ibm_qpu_summary(view)
    assert summary["completion_status"] == "completed"
    assert summary["qaoa_optimizer_success"] is False
    assert summary["qaoa_optimizer_message"] == "MAXFUN"
    assert summary["job_registrati"] == 3
    assert summary["total_shots_submitted"] == 300
    assert summary["algoritmo_registrato"] == "variational_qaoa"


def test_legacy_and_missing_metadata_do_not_fabricate_optimization():
    view = make_view({"job_id": "historical", "shots": 1000}, {"gamma": .8, "beta": .4})
    assert ibm_qpu_summary(view)["algoritmo_registrato"] == "fixed_parameters_legacy"
    assert ibm_qpu_summary(view)["qaoa_evaluations"] is None
    assert ibm_qpu_summary(view)["total_shots_submitted"] is None
    assert ibm_qpu_job_rows(view)[0]["objective"] is None
    assert ibm_qpu_job_rows(view, evaluations_only=True) == []
    assert ibm_qpu_summary(make_view())["algoritmo_registrato"] is None


def test_trace_distinguishes_evaluations_from_final_sampling():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    evaluations = [{"submission_id": "eval:0", "objective": -1.0},
                   {"submission_id": "eval:1", "objective": -3.0},
                   {"submission_id": "eval:2", "objective": -2.0}]
    final = {"submission_id": "final", "objective": -2.5}
    view = make_view({"evaluations": evaluations, "jobs": [*evaluations, final]})
    try:
        _, ax = plot_ibm_qaoa_trace(view)
        assert list(ax.lines[0].get_ydata()) == [-1, -3, -2]
        assert list(ax.lines[1].get_ydata()) == [-1, -3, -3]
        assert ax.collections[0].get_offsets().tolist() == [[3, -2.5]]
        assert len(ibm_qpu_job_rows(view, evaluations_only=True)) == 3
        assert len(ibm_qpu_job_rows(view)) == 4
        copied = ibm_qpu_job_rows(view)
        copied[0]["objective"] = 99
        assert evaluations[0]["objective"] == -1
        assert plot_ibm_qaoa_trace(make_view()) is None
        evaluations[0]["objective"] = float("nan")
        with pytest.raises(ValueError, match="finite"):
            plot_ibm_qaoa_trace(view)
    finally:
        plt.close("all")


def test_notebook_defaults_and_presentation_only_cells():
    root = Path(__file__).resolve().parents[1]
    notebook = json.loads((root / "notebooks/experiments/portfolio_mv/ptf_12_reduce_ibm_fez.ipynb").read_text())
    sources = []
    for cell in notebook["cells"]:
        source = "".join(cell["source"])
        sources.append(source)
        if cell["cell_type"] != "code":
            continue
        tree = ast.parse(source)
        assert not any(isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.For, ast.While))
                       for node in ast.walk(tree))
        assert not any(output.get("output_type") == "error" for output in cell["outputs"])
    source = "\n".join(sources)
    headings = [text.splitlines()[0] for text in sources if text.startswith("## ")]
    assert headings == [
        "## 1. Selezione del run e del confronto",
        "## 2. Problema originale e incompatibilità",
        "## 3. Grafo MWIS e diagnostica esatta",
        "## 4. Compilazione QUBO per QAOA",
        "## 5. Esecuzione IBM QPU: job e traccia QAOA",
        "## 6. Campioni MWIS e fattibilità del portafoglio",
        "## 7. Dominio residuo e allocazioni finali: FEZ vs baseline classica",
        "## 8. Interpretazione e limiti",
    ]
    assert 'RUN_ID = "ptf_12_reduce_ibm_fez"' in source
    assert 'BASELINE_RUN_ID = "ptf_12_classic"' in source
    assert "plot_allocations(view, baseline)" in source
    assert "ibm_qpu_summary(view)" in source
    assert "plot_ibm_qaoa_trace(view)" in source
    assert "exact_diagnostic(view, EXACT_MAX_NODES)" in source
    assert "plot_incompatibilities(view)" in source
    assert "candidate_domain_item_records" in source
    assert "portfolio_mv_braket" not in source
    assert "IBMRuntimeClient" not in source
    assert "run_portfolio_experiment" not in source