"""Compare a baseline and reduced run on the same local audit instance."""

import argparse
import json
from pathlib import Path

from qreduce.status import RunStatus

from .analysis import summary
from .graph_policy import InternalAuditGraphPolicy
from .run import _CLASSICAL_SOLVER_IDS, _MIS_SOLVER_ID, run


def benchmark(instance, prefix, *, output_root="outputs/internal_audit", classical_solver_id="scip",
              seed=7, max_reduction_rounds=1, candidate_domain_max_items=None,
              max_recovery_attempts=30, max_end_to_end_runtime_seconds=60,
              classical_time_limit_seconds=60, overlap_threshold=0.5):
    """Persist both runs and compare their independently verified costs."""
    if not prefix or Path(prefix).name != prefix or prefix in (".", ".."):
        raise ValueError("prefix must be a single path component")
    if max_reduction_rounds < 1:
        raise ValueError("The reduced benchmark requires at least one reduction round.")
    report_path = Path(output_root) / f"{prefix}-benchmark.json"
    if report_path.exists():
        raise FileExistsError(report_path)
    common = {"output_root": output_root, "classical_solver_id": classical_solver_id, "seed": seed,
              "max_end_to_end_runtime_seconds": max_end_to_end_runtime_seconds,
              "classical_time_limit_seconds": classical_time_limit_seconds}
    policy = InternalAuditGraphPolicy(overlap_threshold)
    baseline = run(instance, f"{prefix}-baseline", **common)
    reduced = run(instance, f"{prefix}-reduced", **common, max_reduction_rounds=max_reduction_rounds,
                  mis_solver_id=_MIS_SOLVER_ID, candidate_domain_max_items=candidate_domain_max_items,
                  max_recovery_attempts=max_recovery_attempts, policy=policy,
                  recovery_policy_on_domain_too_small="retry_with_larger_domain" if max_recovery_attempts else "fail")
    a, b = summary(baseline.run_directory), summary(reduced.run_directory)
    if a["instance_hash"] != b["instance_hash"]:
        raise ValueError("The input changed between the baseline and reduced run.")
    a["difference_from_baseline"] = 0 if a["postcheck_passed"] else None
    b["difference_from_baseline"] = (b["objective"] - a["objective"]
                                     if a["postcheck_passed"] and b["postcheck_passed"] else None)
    report = {"instance": str(instance), "classical_solver_id": classical_solver_id,
              "results": {"baseline": a, "reduced": b}}
    with report_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return report


def main(argv: list[str] | None = None) -> int:
    """Print both run statuses and return a nonzero code on failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance")
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--output-root", default="outputs/internal_audit")
    parser.add_argument("--classical-solver-id", choices=_CLASSICAL_SOLVER_IDS, default="scip")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--max-reduction-rounds", type=int, default=1)
    parser.add_argument("--candidate-domain-max-items", type=int)
    parser.add_argument("--max-recovery-attempts", type=int, default=30)
    parser.add_argument("--max-end-to-end-runtime-seconds", type=float, default=60)
    parser.add_argument("--classical-time-limit-seconds", type=float, default=60)
    parser.add_argument("--overlap-threshold", type=float, default=0.5)
    try:
        report = benchmark(**vars(parser.parse_args(argv)))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    statuses = {key: row["status"] for key, row in report["results"].items()}
    print(json.dumps(statuses))
    return 0 if all(status in {RunStatus.SUCCESS, RunStatus.PARTIAL_SUCCESS} for status in statuses.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())