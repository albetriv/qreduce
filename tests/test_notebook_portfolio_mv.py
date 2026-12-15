"""Artifact-backed portfolio notebook regression tests without solver execution."""

import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from qreduce.mwis import ReductionGraph
from qreduce.notebooks import portfolio_mv_classic as classic
from qreduce.notebooks.portfolio_mv import (
    PortfolioRunView,
    allocation_rows,
    comparison_table,
    exact_diagnostic,
    geometry_report,
    ibm_execution_summary,
    load_run_view,
    plot_allocations,
    plot_mwis_graph,
    plot_pasqal_geometry,
    plot_sampling,
    sampling_rows,
    sampling_summary,
)


def make_view():
    graph = ReductionGraph(("a", "b", "c"), {"a": 2., "b": 1., "c": 3.},
                           (("a", "b"),), {("a", "b"): "test"}, "test", "1")
    result = {"mis_execution_result": {"samples": [
        {"raw_sample_id": "valid", "node_order": ["a", "b", "c"], "delta": [1, 0, 1], "occurrence_count": 8},
        {"raw_sample_id": "invalid", "node_order": ["a", "b", "c"], "delta": [1, 1, 0], "occurrence_count": 2},
    ]}, "selected_mis_samples": [{"node_order": ["a", "b", "c"], "delta": [1, 0, 1]}]}
    analysis = SimpleNamespace(asset_ids=("a", "b", "c"), artifacts=SimpleNamespace(
        manifest={"run_id": "example"}, problem={"asset_ids": ["a", "b", "c"]},
        result={"run_result": {"adoption_status": "adopted"}, "postcheck_result": {"postcheck_feasible": True},
                "classical_result": {"variable_values": {"x__a": .4, "x__b": 0., "x__c": .6}}}))
    return PortfolioRunView(analysis, result, graph,
                            {"node_order": ["a", "b", "c"], "coordinates": [[0., 0.], [5., 0.], [25., 0.]],
                             "mapping": {"radius": 10., "geometric_edges": [["a", "b"]]}})


def test_comparison_table_hides_only_diagnostic_columns():
    pytest.importorskip("pandas")
    diagnostics = {
        "tolerances": {}, "ottimalita_originale": "none",
        "ottimalita_residuo": "certified_optimal", "runtime_totale_s": 1.0,
        "valid_count": 12, "invalid_count": 0, "is_complete": True,
    }
    summary = {"run_id": "example", "obiettivo": -0.5, "total_assets": 12}
    row = {**summary, **diagnostics}
    assert comparison_table([row]).to_dict("records") == [summary]
    assert row == {**summary, **diagnostics}
    error = {"confrontabile": False, "motivo": "Problema originale diverso."}
    assert comparison_table([error]).to_dict("records") == [error]


def test_geometry_recomputed_and_mismatches_exposed():
    view = make_view()
    report = geometry_report(view)
    assert report["congruenti"]
    assert report["coerente_con_archi_persistiti"]
    view.payload["coordinates"][2] = [5., 1.]
    report = geometry_report(view)
    assert not report["congruenti"]
    assert set(report["extra_edges"]) == {("a", "c"), ("b", "c")}
    view.payload["coordinates"][1] = [50., 0.]
    assert ("a", "b") in geometry_report(view)["missing_edges"]


def test_sample_statistics_use_all_raw_occurrences():
    view = make_view()
    assert sampling_summary(view)["frazione_indipendente"] == .8
    assert sampling_rows(view)[0]["peso_MWIS"] == 5.
    assert sampling_rows(view)[1]["archi_violati"] == 1
    view.round_result["mis_execution_result"]["samples"][0]["node_order"] = ["b", "a", "c"]
    with pytest.raises(ValueError, match="order"):
        sampling_rows(view)


def test_sampling_summary_uses_recorded_round_counters_without_inferring_legacy_reads():
    view = make_view()
    assert sampling_summary(view)["letture_effettive"] is None
    view.round_result["metrics"] = {
        "effective_mis_reads": 0,
        "received_distinct_sample_count": 2,
        "processed_unique_sample_count": 1,
        "aggregated_candidate_count": 1,
    }
    summary = sampling_summary(view)
    assert summary["letture_effettive"] == 0
    assert summary["bitstring_distinte_ricevute"] == 2
    assert summary["bitstring_elaborate"] == 1
    assert summary["candidati_aggregati"] == 1


def test_original_portfolio_feasibility_is_distinct_from_graph_independence():
    view = make_view()
    view.analysis.artifacts.problem.update(
        lower_bounds={"a": .1, "b": .1, "c": .1},
        upper_bounds={"a": .6, "b": .6, "c": .6},
        min_selected_assets=2,
        max_selected_assets=2,
    )
    samples = view.round_result["mis_execution_result"]["samples"]
    samples.append(dict(samples[0], raw_sample_id="one", delta=[0, 0, 1], occurrence_count=3))

    rows = {row["raw_sample_id"]: row for row in sampling_rows(view)}
    assert rows["valid"]["indipendente"] and rows["valid"]["fattibile_portafoglio"]
    assert not rows["invalid"]["indipendente"] and rows["invalid"]["fattibile_portafoglio"]
    assert rows["one"]["indipendente"] and not rows["one"]["fattibile_portafoglio"]
    assert rows["one"]["motivi_non_fattibilita"] == (
        "sotto_cardinalita_minima", "massimi_insufficienti_per_budget",
    )
    summary = sampling_summary(view)
    assert summary["occorrenze_indipendenti_fattibili"] == 8
    assert summary["occorrenze_indipendenti_non_fattibili"] == 3
    assert summary["occorrenze_non_indipendenti"] == 2


def test_sampling_legend_always_shows_three_categories_and_gray_only_when_needed():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgba

    view = make_view()
    view.analysis.artifacts.problem.update(
        lower_bounds={"a": 0.1, "b": 0.1, "c": 0.1},
        upper_bounds={"a": 0.6, "b": 0.6, "c": 0.6},
        min_selected_assets=2,
        max_selected_assets=2,
    )
    try:
        _, axes = plot_sampling(view, 1)
        legend = axes[0].get_legend()
        assert [text.get_text() for text in legend.get_texts()] == [
            "Conflitti nel grafo MIS",
            "MIS valido, portafoglio non fattibile",
            "MIS valido e portafoglio fattibile",
        ]
        assert [handle.get_facecolor() for handle in legend.legend_handles] == [
            to_rgba("tab:orange"), to_rgba("tab:red"), to_rgba("tab:green"),
        ]
        assert axes[0].patches[0].get_facecolor() == to_rgba("tab:green")

        view.analysis.artifacts.problem = {"asset_ids": ["a", "b", "c"]}
        _, axes = plot_sampling(view, 1)
        assert [text.get_text() for text in axes[0].get_legend().get_texts()][-1] == (
            "MIS valido, fattibilità non disponibile"
        )
        assert axes[0].patches[0].get_facecolor() == to_rgba("tab:gray")
    finally:
        plt.close("all")


def test_exact_is_bounded_and_matches_candidate():
    view = make_view()
    assert exact_diagnostic(view)["selected_ids"] == ["a", "c"]
    assert not exact_diagnostic(view, max_nodes=2)["disponibile"]


def test_ibm_execution_summary_preserves_recorded_and_legacy_metadata():
    view = make_view()
    execution = view.round_result["mis_execution_result"]
    assert ibm_execution_summary(view)["qaoa_reps"] is None
    execution["effective_execution_parameters"] = {
        "shots": 5000, "qaoa_reps": 2, "qaoa_maxiter": 100,
        "qaoa_objective": -1.25, "qaoa_evaluations": 42,
    }
    summary = ibm_execution_summary(view)
    assert summary["qaoa_reps"] == 2
    assert summary["qaoa_maxiter"] == 100
    assert summary["qaoa_objective"] == -1.25
    assert summary["qaoa_evaluations"] == 42
    assert summary["effective_execution_parameters"]["shots"] == 5000
    view.round_result = {}
    assert ibm_execution_summary(view)["qaoa_objective"] is None


def test_ibm_notebook_reads_saved_run_and_uses_exact_diagnostic():
    path = Path("notebooks/experiments/portfolio_mv/ptf_12_reduce_ibm_aer.ipynb")
    notebook = json.loads(path.read_text())
    source = "\n".join("".join(cell["source"]) for cell in notebook["cells"])
    assert 'RUN_ID = "ptf_12_reduce_ibm_aer"' in source
    assert "load_run_view(OUTPUT_ROOT, RUN_ID, ROUND_INDEX)" in source
    assert "exact_diagnostic(view, EXACT_MAX_NODES)" in source
    assert "ibm_execution_summary(view)" in source


def test_baseline_and_missing_layout_are_not_fabricated():
    view = make_view()
    view.graph = None
    view.payload = {}
    assert not geometry_report(view)["disponibile"]
    assert not exact_diagnostic(view)["disponibile"]
    assert sampling_rows(view) == []


def test_allocations_refuse_unadopted_different_and_incomplete_results():
    view, baseline = make_view(), make_view()
    assert sum(row["run"] for row in allocation_rows(view, baseline)) == 1.
    baseline.analysis.artifacts.problem = {"other": True}
    with pytest.raises(ValueError, match="different"):
        allocation_rows(view, baseline)
    view.analysis.artifacts.result["run_result"]["adoption_status"] = "rejected"
    with pytest.raises(ValueError, match="adopted"):
        allocation_rows(view)
    view.analysis.artifacts.result["run_result"]["adoption_status"] = "adopted"
    del view.analysis.artifacts.result["classical_result"]["variable_values"]["x__a"]
    with pytest.raises(ValueError, match="incomplete"):
        allocation_rows(view)


def test_all_plots_without_display_or_backend():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.path import Path as MplPath

    view = make_view()
    try:
        assert plot_mwis_graph(view) is not None
        _, ax = plot_mwis_graph(view, edge_curvature=0.35)
        assert not ax.lines
        assert len(ax.patches) == len(view.graph.edges) > 0
        for patch in ax.patches:
            path = patch.get_path()
            start, control, end = path.vertices
            assert list(path.codes) == [MplPath.MOVETO, MplPath.CURVE3, MplPath.CURVE3]
            assert control != pytest.approx((start + end) / 2)
        assert plot_pasqal_geometry(view) is not None
        _, geometry_axes = plot_pasqal_geometry(view, edge_curvature=0.35)
        report = geometry_report(view)
        for geometry_ax, edges in zip(geometry_axes, ("target_edges", "geometric_edges"), strict=True):
            assert not geometry_ax.lines
            assert len(geometry_ax.patches) == len(set(report[edges]) | set(report["missing_edges"])) > 0
            for patch in geometry_ax.patches:
                assert list(patch.get_path().codes) == [MplPath.MOVETO, MplPath.CURVE3, MplPath.CURVE3]
        _, axes = plot_sampling(view, 2)
        assert [text.get_text() for text in axes[0].texts] == ["2 asset", "2 asset"]
        assert [bar.get_height() for bar in axes[0].patches] == [8, 2]
        assert plot_allocations(view) is not None
    finally:
        plt.close("all")


@pytest.mark.parametrize(
    "filename",
    [
        "ptf_250_data.ipynb",
        "ptf_500_data.ipynb",
        "ptf_12_reduce_pasqual_pulser.ipynb",
        "ptf_12_reduce_pasqual_emu.ipynb",
    ],
)
def test_notebook_code_is_presentation_only(filename):
    import ast

    root = Path(__file__).resolve().parents[1]
    notebook = root / "notebooks/experiments/portfolio_mv" / filename
    data = json.loads(notebook.read_text())
    for cell in data["cells"]:
        if cell["cell_type"] == "code":
            tree = ast.parse("".join(cell["source"]))
            assert not any(isinstance(node, (ast.FunctionDef, ast.ClassDef)) for node in ast.walk(tree))
            # Saved tables and plots are presentation, not business logic.
            assert not any(output["output_type"] == "error" for output in cell["outputs"])


def test_classic_disclosure_rejects_reduced_baseline(monkeypatch, tmp_path):
    view = make_view()
    view.analysis.is_classical_only = False
    monkeypatch.setattr(classic, "load_run_view", lambda *_: view)
    with pytest.raises(ValueError, match="classical-only"):
        classic.load_classic_view(tmp_path, "reduced")
    view.analysis.is_classical_only = True
    assert classic.load_classic_view(tmp_path, "classic") is view


def test_classic_input_rows_follow_saved_asset_order():
    view = make_view()
    view.analysis.asset_ids = ("b", "a")
    view.analysis.artifacts.problem.update(
        covariance=[[0.04, 0.01], [0.01, 0.09]],
        expected_returns={"a": 0.05, "b": 0.07},
        lower_bounds={"a": 0.1, "b": 0.2},
        upper_bounds={"a": 0.8, "b": 0.9},
        retention_scores={"a": 0.4, "b": 1.0},
    )
    rows = classic.input_asset_rows(view)
    assert [row["asset"] for row in rows] == ["b", "a"]
    assert rows[0] == {
        "asset": "b",
        "rendimento atteso": 0.07,
        "varianza": 0.04,
        "volatilità": 0.2,
        "peso min. se selezionato": 0.2,
        "peso max. se selezionato": 0.9,
        "score di retention": 1.0,
    }


@pytest.fixture
def synthetic_classic_view():
    pytest.importorskip("numpy")
    from qreduce.experiments.portfolio_mv.generator import (
        default_generation_policy,
        generate_portfolio_data,
    )

    policy = default_generation_policy(12, random_seed=17)
    generated = generate_portfolio_data(policy)
    view = make_view()
    view.analysis.asset_ids = generated.asset_ids
    view.analysis.artifacts.experiment_metadata = {"generation_policy": asdict(policy)}
    view.analysis.artifacts.problem = {
        "expected_returns": generated.expected_returns,
        "covariance": generated.covariance,
    }
    return view


def test_classic_reconstructs_observations_from_saved_policy(synthetic_classic_view):
    returns = classic.reconstruct_synthetic_returns(synthetic_classic_view)
    assert returns.shape == (120, 12)
    assert returns[:, 0].mean() == pytest.approx(
        synthetic_classic_view.analysis.artifacts.problem["expected_returns"]["asset-000"]
    )


@pytest.mark.parametrize("field, message", [("expected_returns", "medie"), ("covariance", "covarianza")])
def test_classic_rejects_mismatching_reconstruction(synthetic_classic_view, field, message):
    problem = synthetic_classic_view.analysis.artifacts.problem
    if field == "expected_returns":
        problem[field]["asset-000"] += 0.01
    else:
        problem[field] = [[0.0] * 12 for _ in range(12)]
    with pytest.raises(ValueError, match=message):
        classic.reconstruct_synthetic_returns(synthetic_classic_view)


def test_loader_rejects_traversal(tmp_path):
    with pytest.raises(ValueError, match="subdirectory"):
        load_run_view(tmp_path, "../another")


@pytest.mark.parametrize("reasons", [{"('a', 'b')": "test"}, [{"edge": ["a", "b"], "reason": "test"}]])
def test_loader_accepts_saved_reason_formats(monkeypatch, tmp_path, reasons):
    from qreduce.notebooks import portfolio_mv as module

    analysis = make_view().analysis
    data = make_view().graph.to_dict()
    data["edge_reasons"] = reasons
    analysis.artifacts.round_results = ({"round_index": 0, "mis_compilation_result": {
        "compiled_job": {"compiled_problem": {"graph": data}}}},)
    monkeypatch.setattr(module, "load_portfolio_solution_analysis", lambda _: analysis)
    view = load_run_view(tmp_path, "example")
    assert view.graph.edge_reasons[("a", "b")] == "test"
    with pytest.raises(ValueError, match="not recorded"):
        load_run_view(tmp_path, "example", round_index=1)