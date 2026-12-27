"""Convert representable experiment commands to QReduce UI favorite archives.

This module does not execute the supplied command. Unsupported options are rejected
rather than silently discarded. The UI owns the favorite archive schema.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shlex
from pathlib import Path, PureWindowsPath

_COMMON = {
    "run-id": "runId",
    "output-root": "outputRoot",
    "log-config": "logConfig",
    "classical-time-limit-seconds": "classicalTimeLimit",
    "model-export": "modelExport",
}
_PORTFOLIO = {
    "ibm-shots": "ibmShots",
    "ibm-seed": "ibmSeed",
    "asset-count": "assetCount",
    "lower-bound": "lowerBound",
    "upper-bound": "upperBound",
    "min-selected-assets": "minSelectedAssets",
    "max-reduction-rounds": "maxRounds",
    "correlation-threshold": "correlationThreshold",
    "candidate-domain-min-items": "minItems",
    "candidate-domain-max-items": "maxItems",
    "target-binary-variables": "targetBinary",
    "min-reduction-ratio": "minReductionRatio",
    "num-source-mis-candidates": "numSourceMisCandidates",
    "mis-solver-id": "misSolver",
    "classical-solver-id": "classicalSolver",
    "mis-embedding-profile": "embeddingProfile",
    "mis-chain-strength": "misChainStrength",
    "pasqal-shots": "pasqalShots",
    "model-export-path": "modelExportPath",
}
_MV = {
    "risk-aversion": "riskAversion",
    "generation-seed": "generationSeed",
    "observation-count": "observationCount",
    "max-selected-assets": "maxSelectedAssets",
    "max-end-to-end-runtime-seconds": "maxEndToEndRuntime",
    "graph-edge-mode": "edgeMode",
    "near-duplicate-max-relative-return-difference": "returnDifference",
    "near-duplicate-max-relative-variance-difference": "varianceDifference",
    "recovery-policy-on-domain-too-small": "domainRecovery",
    "recovery-policy-on-infeasible": "infeasibleRecovery",
    "max-recovery-attempts": "recoveryAttempts",
    "mis-num-reads": "numReads",
    "mis-num-sweeps": "numSweeps",
    "ibm-device": "ibmDevice",
    "ibm-wait-timeout-seconds": "ibmWaitTimeout",
    "ibm-qaoa-reps": "ibmQaoaReps",
    "ibm-qaoa-maxiter": "ibmQaoaMaxiter",
}
_CERTIFICATION = {
    "certification-mode": "certificationMode",
    "certification-target": "certificationTarget",
    "max-absolute-loss": "maxAbsoluteLoss",
    "certification-policy": "certificationPolicy",
    "uncertified-exclusion-policy": "uncertifiedExclusionPolicy",
    "certification-time-limit-seconds": "certificationTimeLimitSeconds",
}
_BRAKET = {
    "device-arn": "braketCustomArn",
    "region": "braketRegion",
    "profile": "braketProfile",
    "reps": "braketReps",
    "max-evaluations": "braketMaxEvaluations",
    "evaluation-shots": "braketEvaluationShots",
    "final-shots": "braketFinalShots",
    "local-wait-seconds": "braketLocalWaitSeconds",
    "remote-runtime-seconds": "braketRemoteRuntimeSeconds",
}
_BRAKET_SOLVER = "aws_braket_hybrid"
_SV1_ARN = "arn:aws:braket:::device/quantum-simulator/amazon/sv1"
_IONQ_ARN = "arn:aws:braket:us-east-1::device/qpu/ionq/Forte-Enterprise-1"
_SR = {
    "csv-path": "csvPath",
    "explicit-tickers": "explicitTickers",
    "start-date": "startDate",
    "end-date": "endDate",
    "return-convention": "returnConvention",
    "annualization-factor": "annualizationFactor",
    "selection-order": "selectionOrder",
    "random-seed": "randomSeed",
    "max-selected-assets": "maxPositions",
    "sector-min": "sectorMin",
    "sector-max": "sectorMax",
    "edge-mode": "edgeMode",
    "near-duplicate-max-return-diff": "returnDiff",
    "near-duplicate-max-variance-diff": "varianceDiff",
    "max-end-to-end-runtime-seconds": "maxRuntime",
    "recovery-policy-on-domain-too-small": "recoveryDomainTooSmall",
    "recovery-policy-on-infeasible": "recoveryInfeasible",
    "max-recovery-attempts": "maxRecovery",
    "mis-num-reads": "misNumReads",
    "mis-num-sweeps": "misNumSweeps",
    "classical-time-limit-seconds": "classicalTimeout",
}
_FACILITY = {
    "max-reduction-rounds": "rounds",
    "classical-solver-id": "solver",
    "mis-solver-id": "misSolver",
    "mis-num-reads": "numReads",
    "mis-num-sweeps": "numSweeps",
    "mis-embedding-profile": "embeddingProfile",
    "mis-chain-strength": "misChainStrength",
    "seed": "seed",
    "max-end-to-end-runtime-seconds": "maxEndToEndRuntime",
    "candidate-domain-min-items": "minItems",
    "candidate-domain-max-items": "maxItems",
    "num-source-mis-candidates": "numSourceMisCandidates",
    "target-binary-variables": "targetBinary",
    "protect-all": "protectAll",
    "recovery-policy-on-domain-too-small": "recoveryDomainTooSmall",
    "recovery-policy-on-infeasible": "recoveryInfeasible",
    "max-recovery-attempts": "maxRecovery",
    "min-reduction-ratio": "minReductionRatio",
    "alpha": "alpha",
    "epsilon": "epsilon",
    "profile-fraction": "profileFraction",
    "overlap-threshold": "overlapThreshold",
    "capacity-difference": "capacityDifference",
}

_AUDIT = {flag: field for flag, field in _FACILITY.items()
          if flag not in {"alpha", "epsilon", "profile-fraction", "capacity-difference"}}
_INSTANCE_FAMILIES = {"facility_location", "internal_audit"}

# Initial values of all favorite fields, including inactive controls.
_DEFAULTS = {
    "portfolio_mv": {
        "runId": "ui_portfolio_001",
        "outputRoot": "outputs/portfolio_mv",
        "certificationEnabled": False,
        "certificationMode": "certified_bounded",
        "certificationTarget": "domain",
        "maxAbsoluteLoss": "",
        "certificationPolicy": "strict",
        "uncertifiedExclusionPolicy": "restore_uncertified",
        "certificationTimeLimitSeconds": "",
        "logConfig": "",
        "assetCount": "30",
        "riskAversion": "1.0",
        "generationSeed": "42",
        "observationCount": "",
        "lowerBound": "0.0",
        "upperBound": "0.7",
        "minSelectedAssets": "",
        "maxSelectedAssets": "",
        "maxRounds": "1",
        "edgeMode": "near_duplicate",
        "correlationThreshold": "0.90",
        "returnDifference": "0.10",
        "varianceDifference": "0.10",
        "minItems": "",
        "maxItems": "",
        "targetBinary": "",
        "minReductionRatio": "",
        "numSourceMisCandidates": "",
        "maxEndToEndRuntime": "",
        "domainRecovery": "fail",
        "infeasibleRecovery": "fail",
        "recoveryAttempts": "",
        "misSolver": "",
        "classicalSolver": "scip",
        "classicalTimeLimit": "",
        "numReads": "",
        "numSweeps": "",
        "embeddingProfile": "none",
        "chainStrengthMode": "auto",
        "misChainStrength": "",
        "pasqalShots": "",
        "ibmShots": "",
        "ibmSeed": "",
        "ibmDevice": "",
        "ibmWaitTimeout": "",
        "ibmQaoaReps": "",
        "ibmQaoaMaxiter": "",
        "modelExport": False,
        "modelExportPath": "",
        "braketDevice": "",
        "braketCustomArn": "",
        "braketRegion": "",
        "braketProfile": "",
        "braketReps": "1",
        "braketMaxEvaluations": "12",
        "braketEvaluationShots": "128",
        "braketFinalShots": "1024",
        "braketLocalWaitSeconds": "180",
        "braketRemoteRuntimeSeconds": "600",
    },
    "portfolio_sr": {
        "runId": "sr_001",
        "outputRoot": "outputs/portfolio_sr",
        "logConfig": "",
        "csvPath": "data/yahoo/SP500.csv",
        "selectionMode": "count",
        "assetCount": "50",
        "explicitTickers": "",
        "startDate": "",
        "endDate": "",
        "returnConvention": "log",
        "annualizationFactor": "252",
        "selectionOrder": "alphabetical",
        "randomSeed": "",
        "lowerBound": "0.0",
        "upperBound": "1.0",
        "minSelectedAssets": "",
        "maxPositions": "",
        "riskFreeRate": "0.0",
        "sectorMin": "",
        "sectorMax": "",
        "maxRounds": "1",
        "edgeMode": "near_duplicate",
        "correlationThreshold": "0.80",
        "returnDiff": "0.15",
        "varianceDiff": "0.15",
        "minItems": "",
        "maxItems": "",
        "maxRuntime": "120",
        "targetBinary": "",
        "minReductionRatio": "",
        "numSourceMisCandidates": "",
        "recoveryDomainTooSmall": "fail",
        "recoveryInfeasible": "fail",
        "maxRecovery": "0",
        "misSolver": "",
        "classicalSolver": "scip",
        "classicalTimeout": "60",
        "misNumReads": "",
        "misNumSweeps": "",
        "embeddingProfile": "",
        "chainStrengthMode": "auto",
        "misChainStrength": "",
        "pasqalShots": "100",
        "ibmShots": "",
        "ibmSeed": "",
        "modelExport": False,
        "modelExportPath": "",
    },
    "facility_location": {
        "instancePath": "",
        "runId": "cap41_001",
        "outputRoot": "outputs/facility_location",
        "logConfig": "",
        "rounds": "0",
        "alpha": "0.5",
        "epsilon": "0.01",
        "profileFraction": "0.5",
        "overlapThreshold": "0.5",
        "capacityDifference": "0.25",
        "minItems": "",
        "maxItems": "",
        "targetBinary": "",
        "numSourceMisCandidates": "",
        "minReductionRatio": "0.1",
        "recoveryDomainTooSmall": "fail",
        "recoveryInfeasible": "fail",
        "maxRecovery": "0",
        "maxEndToEndRuntime": "",
        "classicalTimeLimit": "",
        "seed": "7",
        "protectAll": False,
        "solver": "scip",
        "misSolver": "",
        "numReads": "",
        "numSweeps": "",
        "embeddingProfile": "none",
        "chainStrengthMode": "auto",
        "misChainStrength": "",
        "modelExport": False,
    },
}
_DEFAULTS["internal_audit"] = {
    key: value for key, value in _DEFAULTS["facility_location"].items()
    if key not in {"alpha", "epsilon", "profileFraction", "capacityDifference"}
} | {"runId": "scp41_001", "outputRoot": "outputs/internal_audit"}
_MODULES = {
    "qreduce.experiments.portfolio_mv": "portfolio_mv",
    "qreduce.experiments.portfolio_sr": "portfolio_sr",
    "qreduce.experiments.facility_location.run": "facility_location",
    "qreduce.experiments.internal_audit.run": "internal_audit",
}

_SELECTS = {
    "edgeMode": {"near_duplicate", "correlation_only"},
    "domainRecovery": {"fail", "retry_with_larger_domain"},
    "infeasibleRecovery": {"fail", "retry_with_larger_domain"},
    "recoveryDomainTooSmall": {"fail", "retry_with_larger_domain"},
    "recoveryInfeasible": {"fail", "retry_with_larger_domain"},
    "classicalSolver": {"scip", "cplex"},
    "solver": {"scip", "cplex"},
    "returnConvention": {"log", "simple"},
    "selectionOrder": {"alphabetical", "sharpe_descending", "random"},
    "embeddingProfile": {"", "none", "pegasus_p16", "zephyr_z12"},
}
_SOLVERS = {
    "portfolio_mv": {
        _BRAKET_SOLVER,
        "dwave_simulated_annealing",
        "pasqal_local",
        "pasqal_cloud_emulator",
        "ibm_local_simulator",
        "ibm_cloud_qpu",
    },
    "portfolio_sr": {
        "dwave_simulated_annealing",
    },
    "facility_location": {"dwave_simulated_annealing"},
    "internal_audit": {"dwave_simulated_annealing"},
}


def _validate_braket_fields(fields, seen, rounds):
    required = (set(_BRAKET) - {"profile"}) | {"asset-count"}
    if missing := required - seen:
        raise ValueError(f"Missing Braket options: {', '.join(sorted(missing))}")
    if rounds <= 0 or fields["misSolver"] != _BRAKET_SOLVER:
        raise ValueError("Braket requires its MIS solver and active reduction")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,48}[A-Za-z0-9])?", fields["runId"]):
        raise ValueError("Invalid Braket run ID")

    arn, region = fields["braketCustomArn"], fields["braketRegion"]
    if not re.fullmatch(r"[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+", region):
        raise ValueError("Invalid Braket region")
    if arn == _SV1_ARN:
        fields.update(braketDevice="sv1", braketCustomArn="")
    elif arn == _IONQ_ARN and region == "us-east-1":
        fields.update(braketDevice="ionq", braketCustomArn="", braketRegion="")
    else:
        qpu = re.fullmatch(r"arn:aws[a-z-]*:braket:([a-z0-9-]*):[0-9]*:device/qpu/[\w.-]+/[\w.-]+", arn, re.ASCII)
        if not qpu or (qpu[1] and qpu[1] != region):
            raise ValueError("Braket device ARN or region cannot be represented in the UI")
        fields["braketDevice"] = "custom"
    if fields["braketProfile"].startswith("-") or fields["braketProfile"] != fields["braketProfile"].strip():
        raise ValueError("Invalid Braket profile")
    for flag in required & _BRAKET.keys() - {"device-arn", "region", "local-wait-seconds"}:
        value = int(fields[_BRAKET[flag]])
        if not 1 <= value <= 2**53 - 1:
            raise ValueError(f"--{flag} must be a positive safe integer")
        fields[_BRAKET[flag]] = str(value)
    wait = float(fields["braketLocalWaitSeconds"])
    if not math.isfinite(wait) or wait <= 0:
        raise ValueError("Braket local wait must be finite and positive")
    if int(fields["braketMaxEvaluations"]) < 2 * int(fields["braketReps"]) + 2:
        raise ValueError("Braket evaluation budget is too small for QAOA depth")
    if int(fields["numSourceMisCandidates"] or "1") > int(fields["braketFinalShots"]):
        raise ValueError("Braket final shots must cover the requested MIS candidates")


def _restore_certification(fields, seen, rounds):
    from qreduce.experiments.portfolio_mv.certification.quality import QualityRequest

    if "certification-mode" not in seen or fields["certificationMode"] == "heuristic":
        raise ValueError("A certified --certification-mode is required")
    if seen & {"model-export", "model-export-path"}:
        raise ValueError("Certification is incompatible with model export")
    time = fields["certificationTimeLimitSeconds"]
    QualityRequest(
        mode=fields["certificationMode"],
        target=fields["certificationTarget"],
        policy=fields["certificationPolicy"],
        uncertified_exclusion_policy=fields["uncertifiedExclusionPolicy"],
        max_absolute_loss=fields["maxAbsoluteLoss"] or None,
        time_limit_seconds=float(time) if time else None,
        max_reduction_rounds=rounds,
    )
    fields["certificationEnabled"] = True
    if fields["certificationMode"] == "certified_exact":
        fields["maxAbsoluteLoss"] = "0"


def favorite_from_command(command: str, name: str | None = None) -> dict:
    """Return an importable single-entry archive for a supported shell command.

    Only literal POSIX shell words are accepted; shell expansion is not performed.
    """
    words = shlex.split(command, comments=False, posix=True)
    launcher = words[:2] if words[:2] == ["poetry", "run"] else []
    if words[:2] == ["poetry", "run"]:
        words = words[2:]
    if (
        len(words) < 3
        or not re.fullmatch(r"python(?:3(?:\.\d+)?)?(?:\.exe)?", PureWindowsPath(words[0]).name)
        or words[1] != "-m"
        or words[2] not in _MODULES
    ):
        raise ValueError("Expected a supported python -m experiment command")
    family = _MODULES[words[2]]
    fields = _DEFAULTS[family].copy()
    mapping = dict(_COMMON)
    mapping.update({"facility_location": _FACILITY, "internal_audit": _AUDIT}.get(family, _PORTFOLIO))
    if family not in _INSTANCE_FAMILIES:
        mapping.update(_MV if family == "portfolio_mv" else _SR)
    invocation = words[:3]
    words = words[3:]
    braket_action = None
    if family == "portfolio_mv" and words[:1] == ["braket"]:
        if words[1:2] not in (["preflight"], ["submit"]):
            raise ValueError("Only generic Braket preflight and submit are supported by the UI favorite")
        braket_action = words[1]
        words = words[2:]
        mapping.update(_BRAKET)
        fields["misSolver"] = _BRAKET_SOLVER
    elif family == "portfolio_mv":
        mapping.update(_CERTIFICATION)
    favorite_options = []
    if family in _INSTANCE_FAMILIES:
        if not words or words[0].startswith("-"):
            raise ValueError("Experiment command requires an instance path")
        fields["instancePath"] = words.pop(0)
    seen = set()
    while words:
        token = words.pop(0)
        if not token.startswith("--"):
            raise ValueError(f"Unexpected argument: {token}")
        flag, separator, value = token[2:].partition("=")
        if flag in seen:
            raise ValueError(f"Duplicate option: --{flag}")
        seen.add(flag)
        if flag == "confirm-budget" and braket_action == "submit" and not separator:
            continue  # Consent is never part of a reusable favorite, even as command text.
        if family == "portfolio_mv" and flag == "data-generator-version":
            raise ValueError(
                "Removed option --data-generator-version: this command cannot be reproduced "
                "with the current generator. Recreate it before running."
            )
        favorite_options.append(token)
        if flag == "pasqal-emulator-service" and family == "portfolio_mv":
            target = None
        elif flag in mapping:
            target = mapping[flag]
        else:
            raise ValueError(f"Option not supported by the UI: --{flag}")
        if target in {"modelExport", "protectAll"}:
            if separator:
                raise ValueError(f"Flag takes no value: --{flag}")
            fields[target] = True
            continue
        if not separator:
            if not words or words[0].startswith("--"):
                raise ValueError(f"Missing value for --{flag}")
            value = words.pop(0)
            favorite_options.append(value)
        if not value:
            raise ValueError(f"Empty value for --{flag}")
        if target is None:
            if value != "emu_free":
                raise ValueError("UI only supports the emu_free Pasqal service")
        else:
            fields[target] = value
    if "run-id" not in seen or not fields["runId"].strip():
        raise ValueError("A non-empty --run-id is required")
    if "explicit-tickers" in seen:
        if seen & {"asset-count", "selection-order", "random-seed"}:
            raise ValueError(
                "Explicit tickers cannot be combined with count selection options"
            )
        fields["selectionMode"] = "explicit"
    if "mis-chain-strength" in seen:
        fields["chainStrengthMode"] = "manual"
    if family in _INSTANCE_FAMILIES:
        if family == "internal_audit":
            from .internal_audit.run import parse_args
        else:
            from .facility_location.run import parse_args

        parse_args([fields["instancePath"], *favorite_options])
    for field, choices in _SELECTS.items():
        if field in fields and fields[field] not in choices:
            raise ValueError(f"Unsupported {field}: {fields[field]}")
    rounds_key = "rounds" if family in _INSTANCE_FAMILIES else "maxRounds"
    try:
        rounds = int(fields[rounds_key])
    except ValueError as exc:
        raise ValueError("Reduction rounds must be a non-negative integer") from exc
    if rounds < 0:
        raise ValueError("Reduction rounds must be a non-negative integer")
    if seen.intersection(_CERTIFICATION):
        _restore_certification(fields, seen, rounds)
    if fields["misSolver"] and fields["misSolver"] not in _SOLVERS[family]:
        raise ValueError(f"Unsupported misSolver: {fields['misSolver']}")
    if rounds and not fields["misSolver"]:
        raise ValueError("An explicit MIS solver is required when reduction is active")
    if family == "portfolio_sr" and not fields["misSolver"]:
        # The sole option remains selected even when the baseline disables the control.
        fields["misSolver"] = "dwave_simulated_annealing"
    if family == "portfolio_sr" and fields["embeddingProfile"] == "none":
        raise ValueError("The SR UI represents no embedding as an empty value")
    if (
        "pasqal-emulator-service" in seen
        and fields["misSolver"] != "pasqal_cloud_emulator"
    ):
        raise ValueError("Pasqal emulator service requires the cloud solver")
    solver = fields["misSolver"]
    if braket_action:
        _validate_braket_fields(fields, seen, rounds)
        command = shlex.join([*launcher, *invocation, "braket", "preflight", *favorite_options])
    elif solver == _BRAKET_SOLVER:
        raise ValueError("Braket requires its explicit subcommand")
    dwave_options = {
        "mis-num-reads",
        "mis-num-sweeps",
        "mis-embedding-profile",
        "mis-chain-strength",
    }
    if seen & dwave_options and solver != "dwave_simulated_annealing":
        raise ValueError("D-Wave options require the D-Wave solver")
    if "mis-chain-strength" in seen and fields["embeddingProfile"] not in {
        "pegasus_p16",
        "zephyr_z12",
    }:
        raise ValueError("Manual chain strength requires an embedding profile")
    if "pasqal-shots" in seen and solver not in {
        "pasqal_local",
        "pasqal_cloud_emulator",
    }:
        raise ValueError("Pasqal shots require a Pasqal solver")
    if seen & {
        "ibm-shots", "ibm-seed", "ibm-device", "ibm-wait-timeout-seconds",
        "ibm-qaoa-reps", "ibm-qaoa-maxiter",
    }:
        if solver not in {"ibm_local_simulator", "ibm_cloud_qpu"}:
            raise ValueError("IBM options require an IBM solver")
        if ("ibm-seed" in seen and solver != "ibm_local_simulator") or (
            seen & {"ibm-device", "ibm-wait-timeout-seconds"}
            and solver != "ibm_cloud_qpu"
        ):
            raise ValueError("IBM options do not match the selected solver")
    if solver == "ibm_cloud_qpu" and not fields["ibmDevice"].strip():
        raise ValueError("IBM cloud solver requires --ibm-device")
    if family not in _INSTANCE_FAMILIES and not rounds:
        reduction_flags = dwave_options | {
            "mis-solver-id",
            "pasqal-shots",
            "pasqal-emulator-service",
            "ibm-shots",
            "ibm-seed",
            "ibm-device",
            "ibm-wait-timeout-seconds",
            "ibm-qaoa-reps",
            "ibm-qaoa-maxiter",
            "graph-edge-mode",
            "edge-mode",
            "correlation-threshold",
            "near-duplicate-max-relative-return-difference",
            "near-duplicate-max-relative-variance-difference",
            "near-duplicate-max-return-diff",
            "near-duplicate-max-variance-diff",
            "candidate-domain-min-items",
            "candidate-domain-max-items",
            "target-binary-variables",
            "min-reduction-ratio",
            "num-source-mis-candidates",
            "recovery-policy-on-domain-too-small",
            "recovery-policy-on-infeasible",
            "max-recovery-attempts",
        }
        if seen & reduction_flags:
            raise ValueError(
                "Reduction options cannot be restored when reduction is disabled"
            )
    name = fields["runId"] if name is None else name
    if not name.strip() or len(name.encode("utf-16-le")) // 2 > 160:
        raise ValueError("Favorite name must contain 1 to 160 characters")
    return {
        "application": "qreduce-uix-favorites",
        "version": 1,
        "family": family,
        "entries": [
            {
                "name": name.strip(),
                "format": "multiline" if "\n" in command else "inline",
                "command": command,
                "fields": dict(sorted(fields.items())),
            }
        ],
    }


def main() -> None:
    """Write a favorites archive to a file or standard output."""
    parser = argparse.ArgumentParser(
        description="Convert a CLI command to a UI favorites JSON archive"
    )
    parser.add_argument("command", help="Quoted experiment command (not executed)")
    parser.add_argument("--name", help="Favorite name; defaults to run ID")
    parser.add_argument(
        "-o", "--output", type=Path, help="Output JSON file; default is stdout"
    )
    args = parser.parse_args()
    try:
        archive = favorite_from_command(args.command, args.name)
        text = json.dumps(archive, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
