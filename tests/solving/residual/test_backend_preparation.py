from dataclasses import replace
from importlib import import_module
from types import SimpleNamespace

import pytest

from qreduce.solving.residual import (
    ClassicalOptimizationModel as Model,
)
from qreduce.solving.residual import (
    ClassicalSolveRequest,
    PreparationStatus,
)
from qreduce.solving.residual import (
    ClassicalVariable as Var,
)
from qreduce.solving.residual import (
    ClassicalVariableType as Type,
)
from qreduce.solving.residual import (
    LinearConstraint as Row,
)
from qreduce.solving.residual import (
    LinearConstraintSense as Sense,
)
from qreduce.solving.residual import (
    QuadraticObjectiveTerm as Term,
)
from qreduce.status import ClassicalSolverStatus as Status
from qreduce.status import TerminalReason


@pytest.fixture(params=["cplex", "scip"])
def backend(request):
    name = request.param
    module = import_module(f"qreduce.solving.residual.{name}_backend")
    cls = (
        module.CplexClassicalBackend if name == "cplex" else module.ScipClassicalBackend
    )
    return (
        module,
        cls(),
        ClassicalSolveRequest(
            "audit", 0, 5, 10, 10, None, 7, 1, False, requested_solver_id=name
        ),
    )


class Problem:
    def __init__(
        self, *, fully_fixed=False, invalid=False, infeasible=False, quadratic=False
    ):
        self.fully_fixed = fully_fixed
        self.invalid = invalid
        self.infeasible = infeasible
        self.quadratic = quadratic

    def build_classical_model(self):
        return Model(
            (Var("n", Type.INTEGER, 0, 2), Var("delta", Type.BINARY, 0, 1)),
            {"n": 3, "delta": -2},
            (Term("delta", "delta", 1),) if self.quadratic else (),
            (Row("user_row", {"n": 1}, Sense.EQUAL, 1 if self.infeasible else 2),),
            objective_offset=5,
        )

    def classical_fixings(self):
        return {
            "n": 3 if self.invalid else 2,
            **({"delta": 1} if self.fully_fixed else {}),
        }


@pytest.mark.parametrize("case", ["fully_fixed", "infeasible", "invalid", "budget"])
def test_terminal_preparation_never_imports_binding(
    backend, monkeypatch, tmp_path, case
):
    module, solver, request = backend

    def unexpected_import(name):
        pytest.fail(f"Terminal preparation attempted to import {name}")

    monkeypatch.setattr(module, "_import_module", unexpected_import)
    if case == "budget":
        ticks = iter((0.0, 11.0))
        monkeypatch.setattr(module, "perf_counter", lambda: next(ticks))
    path = tmp_path / "must-not-be-created.lp"
    result = solver.solve(
        Problem(**({case: True} if case != "budget" else {})),
        replace(request, model_export_enabled=True, model_export_path=str(path)),
    )
    assert result.native_columns_before_presolve is None and not path.exists()
    assert not result.solver_claimed_feasible
    if case == "fully_fixed":
        assert result.is_optimal and result.has_usable_solution
        assert result.objective_value == result.best_bound == 9
        assert result.variable_values == {"n": 2, "delta": 1}
        assert result.to_dict()["solution_determined_by_preparation"] is True
    else:
        assert not result.has_usable_solution and result.variable_values == {}
        expected = {
            "infeasible": (
                Status.INFEASIBLE,
                TerminalReason.CLASSICAL_SOLVER_INFEASIBLE,
            ),
            "invalid": (Status.FAILED, TerminalReason.UNSUPPORTED_PROBLEM_STRUCTURE),
            "budget": (Status.NOT_RUN, TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED),
        }
        assert (result.classical_solver_status, result.terminal_reason) == expected[
            case
        ]
        if case == "infeasible":
            assert result.preparation.violated_row == "user_row"


def test_missing_binding_for_ready_residual_preserves_preparation(backend, monkeypatch):
    module, solver, request = backend

    def missing_binding(name):
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(module, "_import_module", missing_binding)
    result = solver.solve(Problem(), request)
    assert result.classical_solver_status is Status.UNAVAILABLE
    assert result.terminal_reason is TerminalReason.CLASSICAL_BACKEND_UNAVAILABLE
    assert result.preparation.status is PreparationStatus.READY
    assert result.preparation.fixed_values == {"n": 2}
    assert result.native_columns_before_presolve is None


@pytest.mark.parametrize(
    ("sense", "rhs"),
    [(Sense.EQUAL, 0.3), (Sense.LESS_EQUAL, 0.3), (Sense.GREATER_EQUAL, 0.3000000000000001)],
)
def test_request_tolerance_controls_constant_row_classification(backend, sense, rhs):
    _, solver, request = backend

    class RoundedProblem(Problem):
        def build_classical_model(self):
            return Model(
                (Var("x", Type.CONTINUOUS, 0, 1), Var("delta", Type.BINARY, 0, 1)),
                linear_constraints=(Row("balance", {"x": 0.1, "delta": 0.2}, sense, rhs),),
            )

        def classical_fixings(self):
            return {"x": 1, "delta": 1}

    assert solver.solve(RoundedProblem(), request).has_usable_solution
    strict = solver.solve(RoundedProblem(), replace(request, primal_feasibility_tolerance=0))
    assert strict.classical_solver_status is Status.INFEASIBLE
    assert strict.preparation.violated_row == "balance"


@pytest.mark.parametrize("quadratic", [False, True])
@pytest.mark.parametrize("extension", ["lp", "mps"])
def test_native_objective_bound_gap_and_export_with_offset(
    backend, tmp_path, quadratic, extension
):
    _, solver, request = backend
    cplex = solver.solver_id == "cplex"
    binding = pytest.importorskip("cplex" if cplex else "pyscipopt")
    path = tmp_path / f"residual.{extension}"
    result = solver.solve(
        Problem(quadratic=quadratic),
        replace(request, model_export_enabled=True, model_export_path=str(path)),
    )
    if result.classical_solver_status is Status.UNAVAILABLE:
        pytest.skip(result.diagnostic_message)
    expected = 10 if quadratic else 9
    assert result.is_optimal, result.diagnostic_message
    assert result.solver_claimed_feasible and result.variable_values == {
        "n": 2,
        "delta": 1,
    }
    assert result.preparation.status is PreparationStatus.READY
    assert result.preparation.objective_offset == 11
    assert result.preparation.after.columns == 1 and result.preparation.after.rows == 0
    auxiliary = int(not cplex and quadratic)
    assert (
        result.native_columns_before_presolve,
        result.native_rows_before_presolve,
    ) == (1 + auxiliary, auxiliary)
    assert result.objective_value == pytest.approx(expected, abs=2e-6)
    assert result.best_bound == pytest.approx(expected, abs=2e-6)
    assert result.gap == pytest.approx(0)
    assert (
        0
        < result.effective_solver_parameters["time_limit_seconds"]
        <= request.time_limit_seconds
    )
    assert result.remaining_time_at_start_seconds < request.remaining_end_to_end_seconds
    if cplex:
        model = binding.Cplex(str(path))
        assert model.objective.get_offset() == 11
        model.solve()
        assert model.solution.get_objective_value() == pytest.approx(expected)
    else:
        model = binding.Model()
        model.readProblem(str(path))
        model.optimize()
        assert model.getObjVal() == pytest.approx(expected, abs=2e-6)


@pytest.mark.parametrize("incumbent", [False, True])
def test_timeout_lifts_only_an_incumbent(backend, monkeypatch, incumbent):
    module, solver, request = backend
    monkeypatch.setattr(module, "_import_module", lambda _: object())
    count = lambda: 1
    mip = SimpleNamespace(
        get_best_objective=lambda: 8, get_mip_relative_gap=lambda: 1 / 9
    )
    if solver.solver_id == "cplex":
        model = SimpleNamespace(
            solve=lambda: None,
            variables=SimpleNamespace(get_num=count),
            linear_constraints=SimpleNamespace(get_num=count),
            solution=SimpleNamespace(
                get_status_string=lambda: "time limit",
                is_primal_feasible=lambda: incumbent,
                get_objective_value=lambda: 9,
                get_values=lambda _: [1],
                MIP=mip,
            ),
        )
        monkeypatch.setattr(module, "_build_cplex_model", lambda *_: model)
    else:
        model = SimpleNamespace(
            optimize=lambda: None,
            getNVars=count,
            getNConss=count,
            getStatus=lambda: "timelimit",
            getNSols=lambda: int(incumbent),
            getBestSol=object,
            getObjVal=lambda: 9,
            getSolVal=lambda *_: 1,
            getDualbound=mip.get_best_objective,
            getGap=mip.get_mip_relative_gap,
        )
        monkeypatch.setattr(
            module, "_build_scip_model", lambda *_: (model, {"delta": object()})
        )
    monkeypatch.setattr(module, "_configure_model", lambda *_: {})
    result = solver.solve(Problem(), request)
    assert result.classical_solver_status is (
        Status.TIME_LIMIT_WITH_FEASIBLE_INCUMBENT
        if incumbent
        else Status.TIME_LIMIT_WITHOUT_FEASIBLE_INCUMBENT
    )
    assert result.variable_values == ({"n": 2, "delta": 1} if incumbent else {})
    assert result.best_bound == 8
    if incumbent:
        assert result.objective_value == 9 and result.gap == pytest.approx(1 / 9)
