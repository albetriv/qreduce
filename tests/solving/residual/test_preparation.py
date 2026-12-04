import math
import operator
from itertools import product

import pytest

from qreduce.solving.residual import (
    ClassicalOptimizationModel as Model,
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
    ModelDimensions,
    PreparationStatus,
    ResidualFixingError,
    compact_residual,
)
from qreduce.solving.residual import (
    QuadraticObjectiveTerm as Term,
)


@pytest.fixture
def model():
    return Model(
        (
            Var("x", Type.CONTINUOUS),
            Var("n", Type.INTEGER, -3, 3),
            Var("delta", Type.BINARY),
            Var("x_zero", Type.CONTINUOUS, 0),
            Var("x_free", Type.CONTINUOUS),
            Var("n_free", Type.INTEGER),
        ),
        {"x": 3, "n": -2, "x_free": 1},
        (
            Term("x", "x", 2),
            Term("x", "n", 3),
            Term("delta", "n", 4),
            Term("x_free", "x", 1),
            Term("delta", "x_free", 8),
            Term("x_zero", "x_free", 9),
            Term("n_free", "x_free", 2),
            Term("x_free", "n_free", 3),
            Term("n_free", "n_free", 1e-20),
        ),
        (
            Row("tautology", {"x": 1, "x_zero": 1}, Sense.EQUAL, 0.5),
            Row("shifted", {"n": 2, "x_free": 1}, Sense.GREATER_EQUAL, -1),
            Row("small", {"n_free": 1e-20}, Sense.LESS_EQUAL, 0),
        ),
        objective_offset=7,
    )


def objective(model, values):
    return math.fsum(
        [
            model.objective_offset,
            *(c * values[n] for n, c in model.linear_objective.items()),
            *(
                t.coefficient * values[t.left_variable] * values[t.right_variable]
                for t in model.quadratic_objective
            ),
        ]
    )


def feasible(model, values):
    cmp = {
        Sense.EQUAL: operator.eq,
        Sense.LESS_EQUAL: operator.le,
        Sense.GREATER_EQUAL: operator.ge,
    }
    return all(
        cmp[r.sense](
            math.fsum(c * values[n] for n, c in r.coefficients.items()),
            r.right_hand_side,
        )
        for r in model.linear_constraints
    )


def test_substitution_preserves_feasibility_and_polynomial(model):
    prepared = compact_residual(
        model, [("x", 0.5), ("n", -2), ("delta", 1), ("x_zero", 0), ("n", -2)]
    )
    assert prepared.audit.status is PreparationStatus.READY
    assert prepared.audit.before == ModelDimensions(6, 3, 9)
    assert prepared.audit.after == ModelDimensions(2, 2, 2)
    compact = prepared.model
    assert compact.linear_objective == {"x_free": 9.5}
    assert compact.objective_offset == 2
    assert compact.linear_constraints[0].right_hand_side == 3
    assert compact.linear_constraints[1].coefficients == {"n_free": 1e-20}
    for x, n in product((2.5, 3, 3.5), (-1, 0, 1)):
        free = {"x_free": x, "n_free": n}
        lifted = prepared.reconstruct(free)
        assert feasible(compact, free) == feasible(model, lifted)
        assert objective(compact, free) == pytest.approx(objective(model, lifted))
    with pytest.raises(ValueError, match="free variables"):
        prepared.reconstruct({"x_free": 3})


def test_no_fixing_does_not_infer_from_rows(model):
    prepared = compact_residual(model)
    assert prepared.model is model
    assert prepared.audit.before == prepared.audit.after


@pytest.mark.parametrize(
    "fixings",
    [
        {"missing": 0},
        {"x": float("nan")},
        {"x": float("inf")},
        {"x": "0"},
        {"delta": 2},
        {"n": 0.5},
        {"n": -4},
        {"x_zero": -1},
        [("n", 0), ("n", 1)],
    ],
)
def test_invalid_fixings_are_contract_errors(model, fixings):
    with pytest.raises(ResidualFixingError):
        compact_residual(model, fixings)


def test_fully_fixed_and_contradiction(model):
    values = {"x": 0.5, "n": -2, "delta": 1, "x_zero": 0, "x_free": 3, "n_free": 0}
    prepared = compact_residual(model, values)
    assert (
        prepared.model is None
        and prepared.audit.status is PreparationStatus.FULLY_FIXED
    )
    assert prepared.audit.after == ModelDimensions(0, 0, 0)
    assert prepared.reconstruct({}) == values
    assert prepared.audit.objective_offset == objective(model, values)
    contradiction = compact_residual(model, {"x": 0.25, "x_zero": 0})
    assert (
        contradiction.model is None
        and contradiction.audit.status is PreparationStatus.INFEASIBLE
    )
    assert contradiction.audit.violated_row == "tautology"
