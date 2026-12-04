"""Lazy PySCIPOpt backend for generic residual MILP and MIQP models."""

from importlib import import_module as _import_module
from time import perf_counter
from typing import Any

from qreduce.solving.residual.backend_preparation import (
    attach_preparation,
    preparation_result,
    remaining_request,
)
from qreduce.solving.residual.capabilities import ClassicalRuntimeCapabilities
from qreduce.solving.residual.contracts import (
    ClassicalSolveRequest,
    ClassicalSolveResult,
)
from qreduce.solving.residual.model import (
    ClassicalModelProvider,
    ClassicalOptimizationModel,
    ClassicalVariableType,
    LinearConstraintSense,
)
from qreduce.solving.residual.preparation import (
    ResidualFixingError,
    prepare_classical_model,
)
from qreduce.status import ClassicalSolverStatus, TerminalReason


class ScipClassicalBackend:
    """Solve generic residual models through an optional lazy PySCIPOpt binding."""

    solver_id = "scip"

    def capabilities(self) -> ClassicalRuntimeCapabilities:
        """Report optional binding availability without creating a SCIP model."""
        try:
            _import_module("pyscipopt")
        except (ImportError, ModuleNotFoundError):
            return ClassicalRuntimeCapabilities(
                solver_id=self.solver_id,
                runtime_available=False,
                supports_milp=True,
                supports_miqp=True,
                supports_random_seed=True,
                supports_threads=True,
                supports_mip_gap=True,
                supports_model_export=True,
                binding_importable=False,
                license_environment_available=True,
                diagnostic_message="The optional PySCIPOpt binding is not importable.",
            )
        return ClassicalRuntimeCapabilities(
            solver_id=self.solver_id,
            runtime_available=True,
            supports_milp=True,
            supports_miqp=True,
            supports_random_seed=True,
            supports_threads=True,
            supports_mip_gap=True,
            supports_model_export=True,
            binding_importable=True,
            license_environment_available=True,
        )

    def solve(self, reduced_problem: object, request: ClassicalSolveRequest) -> ClassicalSolveResult:
        """Solve one residual model or return an explicit, normalized failure result."""
        if request.requested_solver_id != self.solver_id:
            return _failure_result(
                request,
                ClassicalSolverStatus.FAILED,
                TerminalReason.UNSUPPORTED_PROBLEM_STRUCTURE,
                f"ScipClassicalBackend cannot execute requested solver '{request.requested_solver_id}'.",
            )
        # Check if time limit is exhausted (but not if running unlimited)
        if request.is_time_limit_exhausted:
            return _not_run_result(request)
        if not isinstance(reduced_problem, ClassicalModelProvider):
            return _failure_result(
                request,
                ClassicalSolverStatus.FAILED,
                TerminalReason.UNSUPPORTED_PROBLEM_STRUCTURE,
                "ScipClassicalBackend requires a ClassicalModelProvider residual problem.",
            )
        started_at = perf_counter()
        prepared = None
        preparation_elapsed = 0.0
        native_columns = native_rows = None
        try:
            prepared = prepare_classical_model(
                reduced_problem,
                primal_feasibility_tolerance=request.primal_feasibility_tolerance,
            )
            preparation_elapsed = perf_counter() - started_at
            terminal = preparation_result(prepared, remaining_request(request, preparation_elapsed), preparation_elapsed)
            if terminal is not None:
                return attach_preparation(terminal, prepared, preparation_elapsed)
            try:
                scip_module = _import_module("pyscipopt")
            except ImportError:
                result = _failure_result(
                    request,
                    ClassicalSolverStatus.UNAVAILABLE,
                    TerminalReason.CLASSICAL_BACKEND_UNAVAILABLE,
                    "The optional PySCIPOpt binding is not importable.",
                    runtime_seconds=perf_counter() - started_at,
                )
                return attach_preparation(result, prepared, preparation_elapsed)
            generic_model = prepared.model
            assert generic_model is not None
            model, variables = _build_scip_model(scip_module, generic_model)
            native_columns = model.getNVars()
            native_rows = model.getNConss()
            if request.model_export_enabled:
                model.writeProblem(request.model_export_path)
            elapsed = perf_counter() - started_at
            solve_request = remaining_request(request, elapsed)
            terminal = preparation_result(prepared, solve_request, elapsed)
            if terminal is not None:
                return attach_preparation(terminal, prepared, preparation_elapsed, native_columns=native_columns, native_rows=native_rows)
            effective_parameters = _configure_model(model, solve_request)
            model.optimize()
            result = _result_from_model(model, variables, solve_request, perf_counter() - started_at, effective_parameters)
            return attach_preparation(result, prepared, preparation_elapsed, native_columns=native_columns, native_rows=native_rows)
        except Exception as error:  # noqa: BLE001 - third-party runtime failures are normalized.
            result = _failure_result(
                request,
                ClassicalSolverStatus.FAILED,
                TerminalReason.UNSUPPORTED_PROBLEM_STRUCTURE if isinstance(error, ResidualFixingError)
                else _terminal_reason_for_scip_exception(error),
                f"{type(error).__name__}: {error}",
                runtime_seconds=perf_counter() - started_at,
            )
        if prepared is not None:
            result = attach_preparation(result, prepared, preparation_elapsed, native_columns=native_columns, native_rows=native_rows)
        return result


def _build_scip_model(scip_module: Any, generic_model: ClassicalOptimizationModel) -> tuple[Any, dict[str, Any]]:
    model = scip_module.Model("qreduce_residual")
    type_by_variable = {
        ClassicalVariableType.BINARY: "B",
        ClassicalVariableType.CONTINUOUS: "C",
        ClassicalVariableType.INTEGER: "I",
    }
    variables = {
        variable.name: model.addVar(
            name=variable.name,
            vtype=type_by_variable[variable.variable_type],
            lb=variable.lower_bound if variable.lower_bound is not None else -model.infinity(),
            ub=variable.upper_bound if variable.upper_bound is not None else model.infinity(),
        )
        for variable in generic_model.variables
    }
    linear_objective = scip_module.quicksum(
        coefficient * variables[name]
        for name, coefficient in generic_model.linear_objective.items()
    )
    quadratic_objective = scip_module.quicksum(
        term.coefficient
        * variables[term.left_variable]
        * variables[term.right_variable]
        for term in generic_model.quadratic_objective
    )
    if generic_model.quadratic_objective:
        _set_quadratic_objective_via_epigraph(
            model,
            linear_objective + quadratic_objective,
            variables,
        )
    else:
        model.setObjective(linear_objective, sense="minimize")
    if generic_model.objective_offset:
        model.addObjoffset(generic_model.objective_offset)
    for constraint in generic_model.linear_constraints:
        expression = scip_module.quicksum(coefficient * variables[name] for name, coefficient in constraint.coefficients.items())
        if constraint.sense is LinearConstraintSense.EQUAL:
            model.addCons(expression == constraint.right_hand_side, name=constraint.name)
        elif constraint.sense is LinearConstraintSense.LESS_EQUAL:
            model.addCons(expression <= constraint.right_hand_side, name=constraint.name)
        else:
            model.addCons(expression >= constraint.right_hand_side, name=constraint.name)
    return model, variables


def _set_quadratic_objective_via_epigraph(
    model: Any,
    objective_expression: Any,
    variables: dict[str, Any],
) -> None:
    """Represent a quadratic minimization objective with SCIP's linear objective API."""
    epigraph_name = "__qreduce_objective_epigraph"
    while epigraph_name in variables:
        epigraph_name = f"_{epigraph_name}"
    epigraph_variable = model.addVar(
        name=epigraph_name,
        vtype="C",
        lb=-model.infinity(),
        obj=1.0,
    )
    model.addCons(
        objective_expression <= epigraph_variable,
        name="__qreduce_objective_epigraph_constraint",
    )
    model.setMinimize()


def _configure_model(model: Any, request: ClassicalSolveRequest) -> dict[str, object]:
    effective_parameters: dict[str, object] = {}
    # Only set time limit if a finite limit is configured (not unlimited)
    effective_limit = request.effective_time_limit_seconds
    if effective_limit is not None and effective_limit > 0:
        model.setParam("limits/time", effective_limit)
        effective_parameters["time_limit_seconds"] = effective_limit
    elif request.is_unlimited:
        effective_parameters["time_limit_seconds"] = "unlimited"
    else:
        # This shouldn't happen if is_time_limit_exhausted is checked earlier
        effective_parameters["time_limit_seconds"] = effective_limit
    if request.mip_gap_tolerance is not None:
        model.setParam("limits/gap", request.mip_gap_tolerance)
        effective_parameters["mip_gap_tolerance"] = request.mip_gap_tolerance
    if request.threads is not None:
        model.setParam("parallel/maxnthreads", request.threads)
        effective_parameters["threads"] = request.threads
    if request.random_seed is not None:
        model.setParam("randomization/randomseedshift", request.random_seed)
        effective_parameters["random_seed"] = request.random_seed
    for parameter, value in request.solver_parameters.items():
        if parameter == "limits/time" and request.configured_end_to_end_runtime_seconds > 0:
            value = min(float(value), request.effective_time_limit_seconds)
            effective_parameters["time_limit_seconds"] = value
        model.setParam(parameter, value)
        effective_parameters[parameter] = value
    return effective_parameters


def _result_from_model(model: Any, variables: dict[str, Any], request: ClassicalSolveRequest, runtime_seconds: float, effective_parameters: dict[str, object]) -> ClassicalSolveResult:
    status_text = str(model.getStatus()).lower()
    solution = model.getBestSol() if model.getNSols() > 0 else None
    has_solution = solution is not None
    is_optimal = status_text == "optimal"
    is_time_limited = status_text in {"timelimit", "time_limit"}
    if is_optimal:
        status = ClassicalSolverStatus.OPTIMAL
        terminal_reason = None
    elif "infeasible" in status_text:
        status = ClassicalSolverStatus.INFEASIBLE
        terminal_reason = TerminalReason.CLASSICAL_SOLVER_INFEASIBLE
    elif is_time_limited and has_solution:
        status = ClassicalSolverStatus.TIME_LIMIT_WITH_FEASIBLE_INCUMBENT
        terminal_reason = TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED
    elif is_time_limited:
        status = ClassicalSolverStatus.TIME_LIMIT_WITHOUT_FEASIBLE_INCUMBENT
        terminal_reason = TerminalReason.CLASSICAL_SOLVER_TIME_LIMITED
    elif has_solution:
        status = ClassicalSolverStatus.FEASIBLE
        terminal_reason = None
    else:
        status = ClassicalSolverStatus.FAILED
        terminal_reason = TerminalReason.CLASSICAL_SOLVER_FAILED
    return ClassicalSolveResult(
        classical_solver_status=status,
        terminal_reason=terminal_reason,
        solver_claimed_feasible=has_solution,
        objective_value=float(model.getObjVal()) if has_solution else None,
        best_bound=_optional_model_value(model, "getDualbound"),
        gap=_optional_model_value(model, "getGap"),
        is_optimal=is_optimal,
        is_time_limited=is_time_limited,
        runtime_seconds=runtime_seconds,
        variable_values=(
            {
                name: float(model.getSolVal(solution, variable))
                for name, variable in variables.items()
            }
            if solution is not None
            else {}
        ),
        variable_count=model.getNVars(),
        constraint_count=model.getNConss(),
        effective_solver_parameters=effective_parameters,
        model_export_path=request.model_export_path if request.model_export_enabled else None,
        remaining_time_at_start_seconds=request.remaining_end_to_end_seconds,
        diagnostic_message=None if status is not ClassicalSolverStatus.FAILED else f"SCIP status: {status_text}",
        requested_solver_id=request.requested_solver_id,
        effective_solver_id="scip",
    )


def _not_run_result(request: ClassicalSolveRequest) -> ClassicalSolveResult:
    return ClassicalSolveResult(
        ClassicalSolverStatus.NOT_RUN,
        TerminalReason.END_TO_END_TIME_LIMIT_EXHAUSTED,
        False,
        None,
        None,
        None,
        False,
        False,
        0.0,
        remaining_time_at_start_seconds=request.remaining_end_to_end_seconds,
        diagnostic_message="The end-to-end time limit has been exhausted.",
        requested_solver_id=request.requested_solver_id,
    )


def _failure_result(
    request: ClassicalSolveRequest,
    status: ClassicalSolverStatus,
    terminal_reason: TerminalReason,
    diagnostic_message: str,
    *,
    runtime_seconds: float = 0.0,
) -> ClassicalSolveResult:
    return ClassicalSolveResult(
        status,
        terminal_reason,
        False,
        None,
        None,
        None,
        False,
        False,
        runtime_seconds,
        remaining_time_at_start_seconds=request.remaining_end_to_end_seconds,
        diagnostic_message=diagnostic_message,
        requested_solver_id=request.requested_solver_id,
    )


def _optional_model_value(model: Any, method_name: str) -> float | None:
    try:
        return float(getattr(model, method_name)())
    except Exception:  # noqa: BLE001 - metric availability depends on terminal status.
        return None


def _terminal_reason_for_scip_exception(error: Exception) -> TerminalReason:
    diagnostic_text = f"{type(error).__name__}: {error}".lower()
    if "license" in diagnostic_text or "licence" in diagnostic_text:
        return TerminalReason.CLASSICAL_BACKEND_UNAVAILABLE
    return TerminalReason.CLASSICAL_SOLVER_FAILED