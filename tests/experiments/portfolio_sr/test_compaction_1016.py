import json
import os
from pathlib import Path

import pytest

from qreduce.domains.contracts import FixingEntry, FixingManifest
from qreduce.experiments.portfolio_sr.adapter import SharpePortfolioAdapter
from qreduce.experiments.portfolio_sr.graph_policy import default_sharpe_graph_policy
from qreduce.experiments.portfolio_sr.models import (
    SectorConstraints,
    SharpePortfolioProblem,
)
from qreduce.solving.residual import (
    ClassicalSolveRequest,
    CplexClassicalBackend,
    prepare_classical_model,
)
from qreduce.status import ClassicalSolverStatus


def test_synthetic_1016_structure_without_binding_or_artifacts():
    tickers = tuple(f"T{i:03}" for i in range(250))
    problem = SharpePortfolioProblem(
        tickers=tickers,
        mean_returns=dict.fromkeys(tickers, 0.01),
        covariance=tuple(
            tuple(0.01 if i == j else 0.001 for j in range(len(tickers)))
            for i in range(len(tickers))
        ),
        sectors={ticker: "IT" if index % 2 == 0 else "HC" for index, ticker in enumerate(tickers)},
        upper_bounds=dict.fromkeys(tickers, 0.12),
        lower_bound=0.01,
        sector_constraints=SectorConstraints(
            sector_min={"IT": 0.1, "HC": 0.1}, sector_max={"IT": 0.9, "HC": 0.9}
        ),
        min_selected_assets=40,
        max_positions=60,
    )
    adapter = SharpePortfolioAdapter(default_sharpe_graph_policy())
    retained = tickers[:124]
    manifest = adapter.build_fixing_manifest(problem, retained)
    prepared = prepare_classical_model(adapter.restrict_problem(problem, retained, manifest))

    assert len(prepared.audit.fixed_values) == 252
    assert (prepared.audit.before.columns, prepared.audit.before.rows) == (501, 1010)
    assert prepared.model is not None
    assert len(prepared.model.variables) == 249
    assert len(prepared.model.linear_constraints) == 632
    assert {row.name for row in prepared.model.linear_constraints} >= {
        "return_normalization", "budget_scale_link", "min_cardinality", "max_cardinality",
        "sector_min__IT", "sector_max__IT", "sector_min__HC", "sector_max__HC",
    }


@pytest.fixture
def historical_residual():
    case = os.environ.get("QREDUCE_SR1016_RUN_DIR")
    if not case:
        pytest.skip(
            "Set QREDUCE_SR1016_RUN_DIR to the original run artifacts to replay the 1016 case."
        )
    directory = Path(case)
    data = json.loads((directory / "problem.json").read_text())
    data["sector_constraints"] = SectorConstraints(**data["sector_constraints"])
    problem = SharpePortfolioProblem(**data)
    previous = json.loads((directory / "run_result.json").read_text())
    assert "1016" in previous["classical_result"]["diagnostic_message"]
    payload = previous["cumulative_fixing_manifest"]
    payload["entries"] = tuple(FixingEntry(**entry) for entry in payload["entries"])
    manifest = FixingManifest(**payload)
    assert len(problem.tickers) == 250 and len(manifest.entries) == 126
    adapter = SharpePortfolioAdapter(default_sharpe_graph_policy())
    return adapter.restrict_problem(problem, manifest.retained_item_ids, manifest)


def test_regression_1016_structure(historical_residual):
    audit = prepare_classical_model(historical_residual).audit
    assert (audit.before.columns, audit.before.rows) == (501, 1010)
    assert audit.after.columns == 249 and audit.after.rows < 1000


@pytest.mark.requires_cplex
def test_regression_1016_cplex_smoke(historical_residual, tmp_path):
    pytest.importorskip("cplex")
    path = tmp_path / "residual.lp"
    result = CplexClassicalBackend().solve(
        historical_residual,
        ClassicalSolveRequest(
            "replay-1016",
            0,
            2,
            10,
            10,
            None,
            7,
            1,
            True,
            str(path),
            requested_solver_id="cplex",
        ),
    )
    if result.classical_solver_status is ClassicalSolverStatus.UNAVAILABLE:
        pytest.skip(result.diagnostic_message)
    assert result.native_columns_before_presolve == 249
    assert result.native_rows_before_presolve == result.preparation.after.rows < 1000
    assert result.classical_solver_status in {
        ClassicalSolverStatus.OPTIMAL,
        ClassicalSolverStatus.FEASIBLE,
        ClassicalSolverStatus.TIME_LIMIT_WITH_FEASIBLE_INCUMBENT,
        ClassicalSolverStatus.TIME_LIMIT_WITHOUT_FEASIBLE_INCUMBENT,
    }, result.diagnostic_message
    assert path.is_file()
    assert len(result.variable_values) == (501 if result.has_usable_solution else 0)
