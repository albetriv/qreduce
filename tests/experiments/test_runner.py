"""Tests for repository-internal experiment persistence and filesystem loading."""

import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest

from qreduce.domains import DomainEvaluationMetric, FinalSolutionValidationResult
from qreduce.experiments import (
    ExperimentArtifactError,
    load_experiment_run,
    run_experiment,
)
from qreduce.experiments.configuration import (
    ExperimentConfig,
    ExperimentReductionPolicy,
)
from qreduce.experiments.portfolio_mv import (
    MeanVariancePortfolioAdapter,
    PortfolioGraphPolicy,
    PortfolioProblem,
)
from qreduce.experiments.workflow import ExperimentWorkflowResult, run_workflow
from qreduce.experiments.workflow_outcome import RunResult
from qreduce.experiments.workflow_round import RoundExecutionResult
from qreduce.models import (
    ClassicalSolveOptions,
    LambdaEdgePolicy,
    MISExecutionOptions,
    PolicyProvenance,
    RunIdentity,
)
from qreduce.solving.residual import ClassicalSolveResult
from qreduce.status import (
    AdoptionStatus,
    ClassicalSolverStatus,
    PipelineStage,
    PostcheckMode,
    PostcheckStatus,
    RunStatus,
    TerminalReason,
)


def _config(run_id: str) -> ExperimentConfig:
    return ExperimentConfig(
        schema_version="1.0",
        reduction=ExperimentReductionPolicy(1, 1, 3, 1, 0.1, 3, 60.0),
        lambda_edge=2.0,
        lambda_edge_policy=LambdaEdgePolicy("standard", "1", 2.0),
        allow_noncertifying_penalty=False,
        mis_solver_id="dwave_simulated_annealing",
        mis_execution=MISExecutionOptions(17, False, 0, 0.0, 20),
        classical_solve=ClassicalSolveOptions(
            "cplex",
            10.0,
            None,
            1,
            False,
            1e-6,
            1e-6,
            1e-6,
            1e-6,
            PostcheckMode.STRICT,
            7,
        ),
        run_identity=RunIdentity(run_id),
    )


def _problem() -> PortfolioProblem:
    asset_ids = ("asset-a", "asset-b", "asset-c")
    return PortfolioProblem(
        asset_ids=asset_ids,
        expected_returns={"asset-a": 0.1, "asset-b": 0.08, "asset-c": 0.06},
        covariance=((0.04, 0.016, 0.0), (0.016, 0.04, -0.012), (0.0, -0.012, 0.04)),
        lower_bounds={asset_id: 0.0 for asset_id in asset_ids},
        upper_bounds={asset_id: 0.7 for asset_id in asset_ids},
        retention_scores={"asset-a": 0.9, "asset-b": 0.7, "asset-c": 0.8},
        risk_aversion=1.0,
    )


def _postchecked_result(original, reduced, adapter, config, round_index, retained, manifest, *args, **kwargs):
    del original, reduced, adapter, round_index, args, kwargs
    return RoundExecutionResult(
        resolved_config=config,
        retained_item_ids=retained,
        fixing_manifest=manifest,
        run_result=RunResult(config.run_identity.run_id, RunStatus.SUCCESS,
                             PipelineStage.POSTCHECK, None, ClassicalSolverStatus.OPTIMAL,
                             PostcheckStatus.PASSED, AdoptionStatus.ADOPTED),
        classical_result=ClassicalSolveResult(
            ClassicalSolverStatus.OPTIMAL, None, True, 1.0, 1.0, 0.0, True, False, 0.1
        ),
        postcheck_result=FinalSolutionValidationResult(True, True, True, True, 1.0, True),
    )


def test_domain_metrics_persist_and_redact(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("qreduce.experiments.workflow_round._run_classical_and_postcheck", _postchecked_result)

    class EvaluatingAdapter(MeanVariancePortfolioAdapter):
        def evaluate_domain_metrics(self, problem, classical_result, postcheck_result):
            assert classical_result.solver_claimed_feasible and postcheck_result.postcheck_feasible
            return [DomainEvaluationMetric("quality", None, "unitless", "higher",
                                           "https://example.com/?token=secret")]

    run = run_experiment("metrics", _problem(), EvaluatingAdapter(
        PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")), _config("run"), output_root=tmp_path)
    assert run.result.domain_evaluation_metrics[0].value is None
    metric = load_experiment_run(run.run_directory).result["domain_evaluation_metrics"][0]
    assert metric["metric_id"] == "quality"
    assert "secret" not in metric["provenance"]


@pytest.mark.parametrize("mode", ["missing", "exception", "invalid", "duplicate"])
def test_domain_metric_failure_preserves_postcheck(monkeypatch, mode) -> None:
    monkeypatch.setattr("qreduce.experiments.workflow_round._run_classical_and_postcheck", _postchecked_result)

    class EvaluatingAdapter(MeanVariancePortfolioAdapter):
        def evaluate_domain_metrics(self, problem, classical_result, postcheck_result):
            if mode == "exception":
                raise ValueError("evaluation failed")
            if mode == "invalid":
                return [object()]
            metric = DomainEvaluationMetric("quality", 1, "unitless", "higher", "test")
            return [metric, metric]

    adapter = EvaluatingAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only"))
    if mode == "missing":
        adapter.evaluate_domain_metrics = None
    result = run_workflow(_problem(), adapter, _config("run"))
    assert result.run_result.terminal_reason is TerminalReason.ADAPTER_FAILURE
    assert result.run_result.adoption_status is AdoptionStatus.NOT_ADOPTED
    assert result.classical_result is not None and result.postcheck_result is not None
    assert result.domain_evaluation_metrics is None


def test_metrics_run_after_failed_postcheck(monkeypatch) -> None:
    def failed_postcheck(original, reduced, adapter, config, round_index, retained, manifest, *args, **kwargs):
        result = _postchecked_result(original, reduced, adapter, config, round_index, retained, manifest, *args, **kwargs)
        return replace(result,
            run_result=replace(result.run_result, run_status=RunStatus.FAILED,
                               postcheck_status=PostcheckStatus.FAILED,
                               adoption_status=AdoptionStatus.NOT_ADOPTED,
                               terminal_reason=TerminalReason.POSTCHECK_FAILED),
            postcheck_result=FinalSolutionValidationResult(
                False, True, False, True, None, None, ("constraint",)))

    monkeypatch.setattr("qreduce.experiments.workflow_round._run_classical_and_postcheck", failed_postcheck)
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only"))
    result = run_workflow(_problem(), adapter, _config("run"))
    assert result.run_result.terminal_reason is TerminalReason.POSTCHECK_FAILED
    assert result.domain_evaluation_metrics == ()


def test_runner_persists_normalized_failure_for_notebook_analysis(
    monkeypatch, tmp_path: Path
) -> None:
    """A QReduce failure remains inspectable without rerunning the pipeline."""

    def missing_cplex(module_name: str):
        raise ModuleNotFoundError(module_name)

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", missing_cplex)
    run = run_experiment(
        "portfolio-reference",
        _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy(
            "test-policy", "1", 0.25, edge_mode="correlation_only"
        )),
        _config("run-001"),
        output_root=tmp_path,
    )

    assert run.result.run_result.run_status is RunStatus.FAILED
    assert run.run_directory == tmp_path / "run-001"
    loaded = load_experiment_run(run.run_directory)
    assert not (run.run_directory / "command_line.txt").exists()
    assert "command_line.txt" not in loaded.manifest["files"]
    assert loaded.manifest["experiment_id"] == "portfolio-reference"
    assert loaded.manifest["run_id"] == "run-001"
    assert loaded.result["run_result"]["run_status"] == "failed"
    assert loaded.result["original_variable_counts"] == {
        "binary_free": 3, "integer_free": 0, "continuous_free": 3
    }
    assert loaded.result["residual_variable_counts"] == {
        "binary_free": 2, "integer_free": 0, "continuous_free": 2
    }
    # In schema 1.1, candidate_records are inside round_results
    assert loaded.has_reduction is True
    assert len(loaded.round_results) >= 1
    round_0 = loaded.round_results[0]
    assert round_0["candidate_records"][0]["selection_status"] == "selected"
    assert round_0["candidate_domain_item_records"]
    assert "\n  \"run_result\":" in (run.run_directory / "run_result.json").read_text(
        encoding="utf-8"
    )
    # In schema 1.1, canonical_mwis_problem is inside round_results, not a separate file
    # For runs with reduction, the data is in round_00_result.json
    assert loaded.has_reduction is True
    assert len(loaded.round_results) >= 1
    round_0 = loaded.round_results[0]
    compilation = round_0.get("mis_compilation_result") or {}
    job = compilation.get("compiled_job") or {}
    compiled = job.get("compiled_problem") or {}
    graph = compiled.get("graph")
    assert graph is not None
    assert graph["node_ids"] == [
        "asset-a",
        "asset-b",
        "asset-c",
    ]


def test_manifest_preserves_redacted_policy_provenance(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("qreduce.experiments.workflow_round._run_classical_and_postcheck", _postchecked_result)
    config = replace(_config("policy-run"), policy_provenance=PolicyProvenance(
        policy_id="policy-1", policy_version="v1", policy_hash="abc",
        policy_source="https://example.com/?token=secret",
    ))
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only"))
    run = run_experiment("policy", _problem(), adapter, config, output_root=tmp_path)
    loaded = load_experiment_run(run.run_directory)
    provenance = loaded.manifest["policy_provenance"]
    assert provenance == loaded.config["policy_provenance"]
    assert provenance["policy_id"] == "policy-1"
    assert run.result.run_result.policy_hash == "abc"
    assert "secret" not in provenance["policy_source"]


def test_runner_refuses_to_overwrite_a_published_experiment(
    monkeypatch, tmp_path: Path
) -> None:
    """A run ID identifies one immutable published artifact directory."""

    def missing_cplex(module_name: str):
        raise ModuleNotFoundError(module_name)

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", missing_cplex)
    arguments = (
        "portfolio-reference",
        _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test-policy", "1", 0.25, edge_mode="correlation_only")),
        _config("run-001"),
    )
    run_experiment(
        *arguments,
        output_root=tmp_path,
    )

    with pytest.raises(FileExistsError, match="already exists"):
        run_experiment(
            *arguments,
            output_root=tmp_path,
        )
    with pytest.raises(FileExistsError, match="already exists"):
        run_experiment("another-experiment", *arguments[1:], output_root=tmp_path)


def test_loader_rejects_incomplete_directories(tmp_path: Path) -> None:
    """Notebooks cannot mistake an incomplete directory for a published experiment."""
    incomplete_directory = tmp_path / "incomplete"
    incomplete_directory.mkdir()

    with pytest.raises(ExperimentArtifactError, match="incomplete"):
        load_experiment_run(incomplete_directory)


def test_loader_rejects_artifacts_changed_after_publication(
    monkeypatch, tmp_path: Path
) -> None:
    """The manifest prevents notebooks from analyzing changed experiment data."""

    def missing_cplex(module_name: str):
        raise ModuleNotFoundError(module_name)

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", missing_cplex)
    run = run_experiment(
        "portfolio-reference",
        _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test-policy", "1", 0.25, edge_mode="correlation_only")),
        _config("run-001"),
        output_root=tmp_path,
    )
    result_path = run.run_directory / "run_result.json"
    contents = json.loads(result_path.read_text(encoding="utf-8"))
    contents["metrics"]["candidate_domain_size"] = 999
    result_path.write_text(json.dumps(contents), encoding="utf-8")

    with pytest.raises(ExperimentArtifactError, match="Content hash mismatch"):
        load_experiment_run(run.run_directory)


def test_direct_pipeline_rejects_missing_export_path() -> None:
    config = _config("missing-path")
    config = replace(config, classical_solve=replace(config.classical_solve, model_export_enabled=True))
    result = run_workflow(
        _problem(), MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")), config
    )
    assert result.run_result.terminal_reason.value == "invalid_configuration"
    assert "file path" in result.run_result.diagnostic_message


@pytest.mark.skipif(importlib.util.find_spec("pyscipopt") is None, reason="SCIP not installed")
def test_direct_pipeline_exports_to_requested_path_and_refuses_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "direct.lp"
    config = _config("direct")
    config = replace(config, classical_solve=replace(
        config.classical_solve, classical_solver_id="scip", model_export_enabled=True,
        model_export_path=str(target),
    ))
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only"))
    result = run_workflow(_problem(), adapter, config)
    assert target.is_file()
    assert result.classical_result.model_export_path == str(target)
    contents = target.read_bytes()
    second = run_workflow(_problem(), adapter, config)
    assert second.run_result.terminal_reason.value == "invalid_configuration"
    assert target.read_bytes() == contents


def test_missing_backend_does_not_publish_model(monkeypatch, tmp_path: Path) -> None:
    def missing_cplex(module_name: str):
        raise ModuleNotFoundError(module_name)

    monkeypatch.setattr("qreduce.solving.residual.cplex_backend._import_module", missing_cplex)
    config = _config("missing-backend")
    config = replace(config, classical_solve=replace(config.classical_solve, model_export_enabled=True))
    run = run_experiment(
        "portfolio-reference", _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
        config, output_root=tmp_path,
    )
    assert run.result.run_result.run_status is RunStatus.FAILED
    assert not (run.run_directory / "residual_model.lp").exists()
    assert load_experiment_run(run.run_directory).manifest["model_export"] is None


@pytest.mark.skipif(importlib.util.find_spec("pyscipopt") is None, reason="SCIP not installed")
@pytest.mark.parametrize("external", [False, True])
def test_model_export_is_published_and_auditable(tmp_path: Path, external: bool) -> None:
    config = _config("export-run")
    custom = tmp_path / "custom.lp" if external else None
    config = replace(config, classical_solve=replace(
        config.classical_solve, classical_solver_id="scip", model_export_enabled=True,
        model_export_path=str(custom) if custom else None,
    ))
    run = run_experiment(
        "portfolio-reference", _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
        config, output_root=tmp_path,
    )
    model = custom or run.run_directory / "residual_model.lp"
    assert model.is_file()
    assert run.result.classical_result.model_export_path == str(model)
    assert run.result.resolved_config.classical_solve.model_export_path == str(model)
    loaded = load_experiment_run(run.run_directory)
    assert loaded.manifest["model_export"]["external"] is external
    assert loaded.manifest["model_export"]["format"] == "lp"
    if not external:
        model.write_text("tampered", encoding="utf-8")
        with pytest.raises(ExperimentArtifactError, match="Content hash mismatch"):
            load_experiment_run(run.run_directory)


def test_external_export_refuses_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "existing.lp"
    target.write_text("keep", encoding="utf-8")
    config = _config("collision")
    config = replace(config, classical_solve=replace(
        config.classical_solve, model_export_enabled=True, model_export_path=str(target)
    ))
    with pytest.raises(FileExistsError):
        run_experiment(
            "portfolio-reference", _problem(),
            MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
            config, output_root=tmp_path,
        )
    assert target.read_text(encoding="utf-8") == "keep"
    assert not (tmp_path / "collision").exists()


@pytest.mark.skipif(importlib.util.find_spec("pyscipopt") is None, reason="SCIP not installed")
def test_export_cleanup_when_artifact_publication_fails(monkeypatch, tmp_path: Path) -> None:
    config = _config("write-failure")
    config = replace(config, classical_solve=replace(
        config.classical_solve, classical_solver_id="scip", model_export_enabled=True,
        model_export_path=str(tmp_path / "external.lp"),
    ))
    def fail_publication(*args, **kwargs):
        raise OSError("publication failed")

    monkeypatch.setattr("qreduce.experiments.runner.os.replace", fail_publication)
    with pytest.raises(OSError, match="publication failed"):
        run_experiment(
            "portfolio-reference", _problem(),
            MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
            config, output_root=tmp_path,
        )
    assert not (tmp_path / "external.lp").exists()
    assert not (tmp_path / "write-failure").exists()
    assert not list(tmp_path.glob(".qreduce-export.*"))


@pytest.mark.parametrize("scenario", [
    "success",
    "partial_success",
    "failed_postcheck",
    "failed_classical",
])
def test_terminal_outcomes_round_trip_through_artifact_serialization(
    monkeypatch, tmp_path: Path, scenario: str
) -> None:
    """Every terminal outcome is persisted and loaded with correct status fields."""
    expected = {
        "success": (RunStatus.SUCCESS, None, ClassicalSolverStatus.OPTIMAL,
                    PostcheckStatus.PASSED, AdoptionStatus.ADOPTED),
        "partial_success": (RunStatus.PARTIAL_SUCCESS, None,
                            ClassicalSolverStatus.TIME_LIMIT_WITH_FEASIBLE_INCUMBENT,
                            PostcheckStatus.PASSED, AdoptionStatus.ADOPTED),
        "failed_postcheck": (RunStatus.FAILED, TerminalReason.POSTCHECK_FAILED,
                             ClassicalSolverStatus.OPTIMAL, PostcheckStatus.FAILED,
                             AdoptionStatus.NOT_ADOPTED),
        "failed_classical": (RunStatus.FAILED, TerminalReason.CLASSICAL_SOLVER_FAILED,
                             ClassicalSolverStatus.NOT_RUN, PostcheckStatus.NOT_RUN,
                             AdoptionStatus.NOT_ADOPTED),
    }

    def make_result(original, reduced, adapter, config, round_index, retained, manifest, *args, **kwargs):
        del original, reduced, adapter, round_index, args, kwargs
        run_status, terminal, solver_status, postcheck, adoption = expected[scenario]
        return RoundExecutionResult(
            resolved_config=config,
            retained_item_ids=retained,
            fixing_manifest=manifest,
            run_result=RunResult(
                config.run_identity.run_id, run_status, PipelineStage.POSTCHECK,
                terminal, solver_status, postcheck, adoption
            ),
            classical_result=ClassicalSolveResult(
                solver_status, terminal if scenario == "failed_classical" else None,
                solver_status not in (ClassicalSolverStatus.NOT_RUN, ClassicalSolverStatus.INFEASIBLE),
                1.0 if solver_status != ClassicalSolverStatus.NOT_RUN else None,
                1.0 if solver_status != ClassicalSolverStatus.NOT_RUN else None,
                0.1 if scenario == "partial_success" else 0.0,
                solver_status == ClassicalSolverStatus.OPTIMAL,
                scenario == "partial_success",
                0.1,
                variable_values={"x[asset-a]": 0.5},
            ) if scenario != "failed_classical" else None,
            postcheck_result=FinalSolutionValidationResult(
                postcheck == PostcheckStatus.PASSED,
                True, postcheck == PostcheckStatus.PASSED, True,
                1.0 if postcheck == PostcheckStatus.PASSED else None,
                True if postcheck == PostcheckStatus.PASSED else None,
                () if postcheck == PostcheckStatus.PASSED else ("constraint_violation",),
            ) if scenario not in ("failed_classical",) else None,
        )

    monkeypatch.setattr("qreduce.experiments.workflow_round._run_classical_and_postcheck", make_result)
    run = run_experiment(
        f"roundtrip-{scenario}", _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
        _config(f"run-{scenario}"), output_root=tmp_path,
    )

    # Verify the in-memory result
    run_status, terminal, solver_status, postcheck, adoption = expected[scenario]
    assert run.result.run_result.run_status is run_status
    assert run.result.run_result.terminal_reason is terminal
    assert run.result.run_result.classical_solver_status is solver_status
    assert run.result.run_result.postcheck_status is postcheck
    assert run.result.run_result.adoption_status is adoption

    # Verify round-trip through filesystem
    loaded = load_experiment_run(run.run_directory)
    assert loaded.result["run_result"]["run_status"] == run_status.value
    assert loaded.result["run_result"]["terminal_reason"] == (terminal.value if terminal else None)
    assert loaded.result["run_result"]["classical_solver_status"] == solver_status.value
    assert loaded.result["run_result"]["postcheck_status"] == postcheck.value
    assert loaded.result["run_result"]["adoption_status"] == adoption.value
    assert loaded.reduction_round_count == 1
    saved_round = loaded.round_results[0]
    if scenario == "failed_classical":
        assert saved_round["classical_result"] is None
        assert saved_round["postcheck_result"] is None
    else:
        assert saved_round["classical_result"]["variable_values"] == {"x[asset-a]": 0.5}
        assert saved_round["postcheck_result"]["postcheck_feasible"] is (
            postcheck is PostcheckStatus.PASSED
        )



def test_multi_round_experiment_persists_round_artifacts(tmp_path):
    """Multi-round experiments persist per-round results and recovery attempts."""
    from qreduce.solving.residual import ClassicalSolverRegistry

    problem = _problem()
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.5, edge_mode="correlation_only"))
    config = replace(
        _config("multi-round-test"),
        reduction=ExperimentReductionPolicy(
            max_reduction_rounds=2,
            candidate_domain_min_items=1,
            candidate_domain_max_items=3,
            num_source_mis_candidates=1,
            min_reduction_ratio=0.0,
            target_binary_variables=0,
            max_end_to_end_runtime_seconds=60.0,
            recovery_policy_on_domain_too_small="fail",
            recovery_policy_on_infeasible="fail",
            max_recovery_attempts=0,
        ),
    )

    # Use a mock solver that returns infeasible to test multi-round path
    class MockSolver:
        def solve(self, problem, request):
            return ClassicalSolveResult(
                classical_solver_status=ClassicalSolverStatus.INFEASIBLE,
                terminal_reason=TerminalReason.CLASSICAL_SOLVER_INFEASIBLE,
                solver_claimed_feasible=False,
                objective_value=None,
                best_bound=None,
                gap=None,
                is_optimal=False,
                is_time_limited=False,
                runtime_seconds=0.1,
            )

    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("cplex", MockSolver)

    experiment = run_experiment(
        "multi-round-test-experiment",
        problem,
        adapter,
        config,
        classical_solver_registry=registry,
        output_root=tmp_path,
    )

    assert isinstance(experiment.result, ExperimentWorkflowResult)
    assert experiment.run_directory.exists()

    # Check manifest contains unified schema fields (no run_mode in 1.1)
    manifest_path = experiment.run_directory / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    assert manifest["artifact_schema_version"] == "1.1"
    assert "round_count" in manifest
    assert "recovery_attempt_count" in manifest
    # run_mode removed in schema 1.1
    assert "run_mode" not in manifest

    # Check run_result.json is present
    result_path = experiment.run_directory / "run_result.json"
    assert result_path.exists()
    result_data = json.loads(result_path.read_text())
    assert "round_results" in result_data

    # CRITICAL: Verify round-trip loading works with load_experiment_run
    loaded = load_experiment_run(experiment.run_directory)
    assert loaded.schema_version == "1.1"
    assert loaded.reduction_round_count == manifest["round_count"]
    assert loaded.has_reduction == (manifest["round_count"] > 0)

    # Verify round results are loaded and validated
    if manifest["round_count"] > 0:
        assert len(loaded.round_results) == manifest["round_count"]
        for round_result in loaded.round_results:
            assert isinstance(round_result, dict)

    # Verify recovery attempts are loaded if present
    assert len(loaded.recovery_attempts) == manifest["recovery_attempt_count"]


def test_multi_round_with_recovery_round_trip(tmp_path):
    """Multi-round with recovery attempts round-trips through load_experiment_run."""
    from qreduce.solving.residual import ClassicalSolverRegistry

    problem = _problem()
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.5, edge_mode="correlation_only"))
    config = replace(
        _config("recovery-roundtrip"),
        reduction=ExperimentReductionPolicy(
            max_reduction_rounds=2,
            candidate_domain_min_items=1,
            candidate_domain_max_items=3,
            num_source_mis_candidates=1,
            min_reduction_ratio=0.0,
            target_binary_variables=0,
            max_end_to_end_runtime_seconds=60.0,
            recovery_policy_on_domain_too_small="retry_with_larger_domain",
            recovery_policy_on_infeasible="retry_with_larger_domain",
            max_recovery_attempts=2,
        ),
    )

    # Mock solver returns infeasible to trigger recovery
    call_count = [0]

    class MockRecoverySolver:
        def solve(self, problem, request):
            call_count[0] += 1
            # First call infeasible, subsequent calls optimal
            if call_count[0] <= 1:
                return ClassicalSolveResult(
                    classical_solver_status=ClassicalSolverStatus.INFEASIBLE,
                    terminal_reason=TerminalReason.CLASSICAL_SOLVER_INFEASIBLE,
                    solver_claimed_feasible=False,
                    objective_value=None,
                    best_bound=None,
                    gap=None,
                    is_optimal=False,
                    is_time_limited=False,
                    runtime_seconds=0.1,
                )
            return ClassicalSolveResult(
                classical_solver_status=ClassicalSolverStatus.OPTIMAL,
                terminal_reason=None,
                solver_claimed_feasible=True,
                objective_value=100.0,
                best_bound=100.0,
                gap=0.0,
                is_optimal=True,
                is_time_limited=False,
                runtime_seconds=0.5,
            )

    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("cplex", MockRecoverySolver)

    experiment = run_experiment(
        "recovery-experiment",
        problem,
        adapter,
        config,
        classical_solver_registry=registry,
        output_root=tmp_path,
    )

    assert isinstance(experiment.result, ExperimentWorkflowResult)

    manifest_path = experiment.run_directory / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text())

    # Round-trip through loader
    loaded = load_experiment_run(experiment.run_directory)
    assert loaded.has_reduction is True

    # Verify round_results loaded
    assert len(loaded.round_results) == manifest["round_count"]

    # Verify recovery_attempts loaded (should be > 0 since we triggered recovery)
    assert len(loaded.recovery_attempts) == manifest["recovery_attempt_count"]
    if loaded.recovery_attempts:
        # Each recovery attempt should have expected structure
        for attempt in loaded.recovery_attempts:
            assert isinstance(attempt, dict)

    # Verify single-round artifacts work (max_reduction_rounds=1)
    single_pass_config = _config("single-pass-check")
    single_run = run_experiment(
        "single-pass-experiment",
        problem,
        adapter,
        single_pass_config,
        output_root=tmp_path,
    )
    single_loaded = load_experiment_run(single_run.run_directory)
    # With max_reduction_rounds=1, we expect 1 round
    assert single_loaded.reduction_round_count == 1
    assert single_loaded.has_reduction is True
    assert len(single_loaded.recovery_attempts) == 0


def test_recovery_export_publishes_logical_path(tmp_path):
    from qreduce.solving.residual import ClassicalSolverRegistry

    config = _config("recovery-export")
    config = replace(
        config,
        reduction=replace(config.reduction, max_recovery_attempts=1,
                          recovery_policy_on_infeasible="retry_with_larger_domain",
                          num_source_mis_candidates=1),
        classical_solve=replace(config.classical_solve, model_export_enabled=True),
    )
    calls = []

    class ExportingSolver:
        def solve(self, problem, request):
            calls.append(request.model_export_path)
            Path(request.model_export_path).write_text(f"attempt {len(calls)}", encoding="utf-8")
            feasible = len(calls) > 1
            return ClassicalSolveResult(
                ClassicalSolverStatus.OPTIMAL if feasible else ClassicalSolverStatus.INFEASIBLE,
                None if feasible else TerminalReason.CLASSICAL_SOLVER_INFEASIBLE,
                feasible, 1.0 if feasible else None, 1.0 if feasible else None,
                0.0 if feasible else None, feasible, False, 0.1,
                model_export_path=request.model_export_path,
            )

    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("cplex", ExportingSolver)
    adapter = MeanVariancePortfolioAdapter(
        PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")
    )
    run = run_experiment("recovery-export", _problem(), adapter, config,
                         classical_solver_registry=registry, output_root=tmp_path)
    assert len(calls) == 2
    target = run.run_directory.resolve() / "residual_model.lp"
    assert target.read_text(encoding="utf-8") == "attempt 2"
    assert run.result.classical_result.model_export_path == str(target)
    loaded = load_experiment_run(run.run_directory)
    assert loaded.result["classical_result"]["model_export_path"] == str(target)
    assert loaded.round_results[0]["classical_result"]["model_export_path"] == str(target)


def test_baseline_export_publishes_logical_path(tmp_path):
    from qreduce.solving.residual import ClassicalSolverRegistry

    config = _config("baseline-export")
    config = replace(config, reduction=replace(config.reduction, max_reduction_rounds=0),
                     mis_solver_id=None, mis_execution=None,
                     classical_solve=replace(config.classical_solve, model_export_enabled=True))

    class ExportingSolver:
        def solve(self, problem, request):
            Path(request.model_export_path).write_text("baseline model", encoding="utf-8")
            return ClassicalSolveResult(
                ClassicalSolverStatus.INFEASIBLE, TerminalReason.CLASSICAL_SOLVER_INFEASIBLE,
                False, None, None, None, False, False, 0.1,
                model_export_path=request.model_export_path,
            )

    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("cplex", ExportingSolver)
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only"))
    run = run_experiment("baseline-export", _problem(), adapter, config,
                         classical_solver_registry=registry, output_root=tmp_path)
    target = run.run_directory.resolve() / "residual_model.lp"
    assert target.read_text(encoding="utf-8") == "baseline model"
    assert run.result.classical_result.model_export_path == str(target)
    loaded = load_experiment_run(run.run_directory)
    assert loaded.result["classical_result"]["model_export_path"] == str(target)
    assert loaded.round_results == ()


def test_classical_only_baseline_persists_correct_artifacts(tmp_path):
    """Classical-only baseline (max_reduction_rounds=0) produces correct artifacts."""
    from qreduce.solving.residual import ClassicalSolverRegistry

    problem = _problem()
    adapter = MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.5, edge_mode="correlation_only"))
    config = replace(
        _config("classical-only-test"),
        mis_solver_id=None, mis_execution=None,
        reduction=ExperimentReductionPolicy(
            max_reduction_rounds=0,  # Classical-only baseline
            candidate_domain_min_items=1,
            candidate_domain_max_items=3,
            num_source_mis_candidates=1,
            min_reduction_ratio=0.0,
            target_binary_variables=0,
            max_end_to_end_runtime_seconds=60.0,
            recovery_policy_on_domain_too_small="fail",
            recovery_policy_on_infeasible="fail",
            max_recovery_attempts=0,
        ),
    )

    # Mock solver that returns optimal result with variable values matching portfolio structure
    class MockOptimalSolver:
        def solve(self, problem, request):
            # Portfolio domain expects variables: x_{asset_id} for weights, delta_{asset_id} for binaries
            # Objective value must match what the postcheck computes for these weights
            return ClassicalSolveResult(
                classical_solver_status=ClassicalSolverStatus.OPTIMAL,
                terminal_reason=None,
                solver_claimed_feasible=True,
                objective_value=-0.06744,  # Matches postcheck recomputation for given weights
                best_bound=-0.06744,
                gap=0.0,
                is_optimal=True,
                is_time_limited=False,
                runtime_seconds=0.1,
                variable_values={
                    # Weight variables (sum to 1)
                    "x__asset-a": 0.5,
                    "x__asset-b": 0.3,
                    "x__asset-c": 0.2,
                    # Delta binary variables (all selected)
                    "delta__asset-a": 1.0,
                    "delta__asset-b": 1.0,
                    "delta__asset-c": 1.0,
                },
            )

    registry = ClassicalSolverRegistry(include_builtins=False)
    registry.register("cplex", MockOptimalSolver)

    experiment = run_experiment(
        "classical-only-experiment",
        problem,
        adapter,
        config,
        classical_solver_registry=registry,
        output_root=tmp_path,
    )

    assert isinstance(experiment.result, ExperimentWorkflowResult)
    assert experiment.run_directory.exists()

    # Verify manifest has correct classical-only fields
    manifest_path = experiment.run_directory / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text())

    # Schema 1.1
    assert manifest["artifact_schema_version"] == "1.1"

    # Classical-only indicators
    assert manifest["round_count"] == 0
    assert manifest["is_classical_only"] is True
    assert manifest["has_reduction"] is False
    assert manifest["recovery_attempt_count"] == 0

    # Manifest should indicate no reduction
    assert manifest.get("fixing_manifest", {}).get("origin") == "no_reduction"

    # Verify run_result.json exists and has correct structure
    result_path = experiment.run_directory / "run_result.json"
    assert result_path.exists()
    result_data = json.loads(result_path.read_text())

    # Round results should be empty
    assert result_data.get("round_results", []) == []

    # Should have run_status = success
    assert result_data["run_result"]["run_status"] == "success"

    # No round_XX_result.json files should exist
    round_files = list(experiment.run_directory.glob("round_*_result.json"))
    assert len(round_files) == 0

    # CRITICAL: Round-trip through loader
    loaded = load_experiment_run(experiment.run_directory)
    assert loaded.schema_version == "1.1"
    assert loaded.reduction_round_count == 0
    assert loaded.is_classical_only is True
    assert loaded.has_reduction is False
    assert len(loaded.round_results) == 0
    assert len(loaded.recovery_attempts) == 0

    # Verify fixing_manifest fields
    assert loaded.fixing_manifest is not None
    assert loaded.fixing_manifest.get("origin") == "no_reduction"

    # All items should be retained
    retained = loaded.fixing_manifest.get("retained_item_ids", [])
    assert len(retained) == 3  # 3 assets in _problem()


def test_runner_favorite_publication_and_integrity(tmp_path):
    run = run_experiment(
        "portfolio-reference", _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
        _config("favorite-run"), output_root=tmp_path,
        command_line="/opt/venv/bin/python3.12 -m qreduce.experiments.portfolio_mv --run-id favorite-run --max-reduction-rounds 1 --mis-solver-id dwave_simulated_annealing",
    )
    path = run.run_directory / "ui_favorite.json"
    assert path.is_file()
    assert path.name in load_experiment_run(run.run_directory).manifest["files"]
    path.write_text('{"changed": true}', encoding="utf-8")
    with pytest.raises(ExperimentArtifactError, match="Content hash mismatch.*ui_favorite.json"):
        load_experiment_run(run.run_directory)
    path.unlink()
    with pytest.raises(ExperimentArtifactError):
        load_experiment_run(run.run_directory)


def test_runner_unrepresentable_favorite_warns(tmp_path, caplog):
    run = run_experiment(
        "portfolio-reference", _problem(),
        MeanVariancePortfolioAdapter(PortfolioGraphPolicy("test", "1", 0.25, edge_mode="correlation_only")),
        _config("unsupported-run"), output_root=tmp_path,
        command_line="python -m qreduce.experiments.portfolio_mv --run-id unsupported-run --unknown value",
    )
    assert "Cannot generate UI favorite" in caplog.text
    assert not (run.run_directory / "ui_favorite.json").exists()
    assert "ui_favorite.json" not in load_experiment_run(run.run_directory).manifest["files"]
