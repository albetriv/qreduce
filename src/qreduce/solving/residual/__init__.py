"""Model and classical-backend integration for residual optimization solves."""

from .capabilities import ClassicalRuntimeCapabilities
from .contracts import ClassicalBackend, ClassicalSolveRequest, ClassicalSolveResult
from .cplex_backend import CplexClassicalBackend
from .model import (
    ClassicalFixingProvider,
    ClassicalModelProvider,
    ClassicalOptimizationModel,
    ClassicalVariable,
    ClassicalVariableType,
    LinearConstraint,
    LinearConstraintSense,
    QuadraticObjectiveTerm,
)
from .preparation import (
    ModelDimensions,
    PreparationAudit,
    PreparationStatus,
    PreparedResidual,
    ResidualFixingError,
    compact_residual,
    prepare_classical_model,
)
from .registry import (
    ClassicalSolverRegistry,
    UnknownClassicalSolverError,
    builtin_classical_solver_registry,
)
from .scip_backend import ScipClassicalBackend

__all__ = [
    "ClassicalBackend",
    "ClassicalFixingProvider",
    "ClassicalModelProvider",
    "ClassicalOptimizationModel",
    "ClassicalRuntimeCapabilities",
    "ClassicalSolveRequest",
    "ClassicalSolveResult",
    "ClassicalSolverRegistry",
    "ClassicalVariable",
    "ClassicalVariableType",
    "CplexClassicalBackend",
    "LinearConstraint",
    "LinearConstraintSense",
    "ModelDimensions",
    "PreparationAudit",
    "PreparationStatus",
    "PreparedResidual",
    "QuadraticObjectiveTerm",
    "ResidualFixingError",
    "ScipClassicalBackend",
    "UnknownClassicalSolverError",
    "builtin_classical_solver_registry",
    "compact_residual",
    "prepare_classical_model",
]