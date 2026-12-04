import pytest

from qreduce.experiments.facility_location.adapter import FacilityLocationAdapter
from qreduce.experiments.facility_location.datasets import parse_or_library
from qreduce.experiments.portfolio_mv import (
    MeanVariancePortfolioAdapter,
    PortfolioGraphPolicy,
    PortfolioProblem,
)
from qreduce.experiments.portfolio_sr.adapter import SharpePortfolioAdapter
from qreduce.experiments.portfolio_sr.graph_policy import default_sharpe_graph_policy
from qreduce.experiments.portfolio_sr.models import SharpePortfolioProblem
from qreduce.models import ClassicalSolveOptions
from qreduce.solving.residual import (
    ClassicalSolveRequest,
    CplexClassicalBackend,
    ScipClassicalBackend,
)
from qreduce.status import ClassicalSolverStatus, PostcheckMode


@pytest.fixture(params=["sr", "mv", "facility"])
def domain(request):
    ids = ("A", "B", "C")
    covariance = ((0.04, 0.01, 0.01), (0.01, 0.03, 0.01), (0.01, 0.01, 0.02))
    returns = dict(zip(ids, (0.10, 0.12, 0.13), strict=True))
    bounds = dict.fromkeys(ids, 0.8)
    if request.param == "sr":
        return (
            SharpePortfolioAdapter(default_sharpe_graph_policy()),
            SharpePortfolioProblem(
                ids,
                returns,
                covariance,
                dict.fromkeys(ids, "s"),
                bounds,
                lower_bound=0.1,
            ),
        )
    if request.param == "mv":
        return (
            MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.8)),
            PortfolioProblem(
                ids, returns, covariance, dict.fromkeys(ids, 0.1), bounds, returns, 1
            ),
        )
    return FacilityLocationAdapter(), parse_or_library("3 1 5 1 5 2 5 3 8 2 3 4")


@pytest.mark.parametrize("solver_id", ["cplex", "scip"])
def test_same_manifest_compacted_and_with_explicit_equations(domain, solver_id):
    pytest.importorskip("cplex" if solver_id == "cplex" else "pyscipopt")
    adapter, problem = domain
    retained = tuple(adapter.identify_reducible_items(problem))[:2]
    manifest = adapter.build_fixing_manifest(problem, retained)
    residual = adapter.restrict_problem(problem, retained, manifest)
    backend = (
        CplexClassicalBackend() if solver_id == "cplex" else ScipClassicalBackend()
    )
    request = ClassicalSolveRequest(
        "compare", 0, 5, 0, 0, None, 7, 1, False, requested_solver_id=solver_id
    )
    options = ClassicalSolveOptions(
        solver_id, 5, None, 1, False, 1e-5, 1e-5, 1e-5, 1e-5, PostcheckMode.STRICT
    )

    class EquationsOnly:
        build_classical_model = staticmethod(residual.build_classical_model)

    expanded = backend.solve(EquationsOnly(), request)
    compact = backend.solve(residual, request)
    if expanded.classical_solver_status is ClassicalSolverStatus.UNAVAILABLE:
        pytest.skip(expanded.diagnostic_message)
    for result in (expanded, compact):
        assert result.is_optimal, result.diagnostic_message
        validation = adapter.validate_final_solution(
            problem, result.variable_values, manifest, options, result.objective_value
        )
        assert validation.postcheck_feasible, validation
    assert compact.objective_value == pytest.approx(expanded.objective_value, abs=1e-5)
    assert (
        compact.native_columns_before_presolve
        == expanded.native_columns_before_presolve - 2
    )
    assert compact.native_rows_before_presolve < expanded.native_rows_before_presolve
    assert compact.preparation.fixed_values == manifest.entries[0].variable_values
    if isinstance(adapter, SharpePortfolioAdapter):
        from qreduce.solving.residual import prepare_classical_model

        model = prepare_classical_model(residual).model
        row = next(
            row for row in model.linear_constraints if row.name == "upper_bound__C"
        )
        assert set(row.coefficients) == {residual.variable_mapping.x_scale_variable}
