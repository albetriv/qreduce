"""Convert representable experiment commands to QReduce UI favorite archives.

This module does not execute the supplied command. Unsupported options are rejected
rather than silently discarded. The UI owns the favorite archive schema.
"""

from __future__ import annotations

import io
import re
import shlex
from contextlib import redirect_stderr
from pathlib import PureWindowsPath

_COMMON = {
    "run-id": "runId",
    "output-root": "outputRoot",
    "log-config": "logConfig",
    "classical-time-limit-seconds": "classicalTimeLimit",
    "model-export": "modelExport",
}
_PORTFOLIO = {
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
    "model-export-path": "modelExportPath",
}
_MV = {
    "ibm-shots": "ibmShots",
    "ibm-seed": "ibmSeed",
    "pasqal-shots": "pasqalShots",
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
    "braket-device-arn": "braketCustomArn",
    "braket-region": "braketRegion",
    "braket-profile": "braketProfile",
    "braket-instance-type": "braketInstanceType",
    "braket-s3-prefix": "braketS3Prefix",
    "braket-reps": "braketReps",
    "braket-max-evaluations": "braketMaxEvaluations",
    "braket-evaluation-shots": "braketEvaluationShots",
    "braket-final-shots": "braketFinalShots",
    "braket-local-wait-seconds": "braketLocalWaitSeconds",
    "braket-remote-runtime-seconds": "braketRemoteRuntimeSeconds",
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
    "clique-max-distance": "cliqueMaxDistance",
    "clique-max-size": "cliqueMaxSize",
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
    "instance": "instancePath",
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
        "maxRounds": "0",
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
        "braketInstanceType": "ml.m5.large",
        "braketS3Prefix": "qreduce/braket",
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
        "maxRounds": "0",
        "edgeMode": "near_duplicate",
        "correlationThreshold": "0.80",
        "returnDiff": "0.15",
        "varianceDiff": "0.15",
        "cliqueMaxDistance": "0.48",
        "cliqueMaxSize": "8",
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
        "modelExportPath": "",
    },
}
_DEFAULTS["internal_audit"] = {
    key: value for key, value in _DEFAULTS["facility_location"].items()
    if key not in {"alpha", "epsilon", "profileFraction", "capacityDifference"}
} | {"runId": "scp41_001", "outputRoot": "outputs/internal_audit"}
_MODULES = {
    "qreduce.experiments.portfolio_mv": "portfolio_mv",
    "qreduce.experiments.portfolio_sr": "portfolio_sr",
    "qreduce.experiments.facility_location": "facility_location",
    "qreduce.experiments.internal_audit": "internal_audit",
}

def _restore_braket_fields(fields):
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
    for flag in ("braket-reps", "braket-max-evaluations", "braket-evaluation-shots",
                 "braket-final-shots", "braket-remote-runtime-seconds"):
        value = int(fields[_BRAKET[flag]])
        if not 1 <= value <= 2**53 - 1:
            raise ValueError(f"--{flag} must be a positive safe integer")
        fields[_BRAKET[flag]] = str(value)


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
    # UIX multiline commands insert a continuation before each option.
    lines = command.splitlines()
    shell_command = "".join(
        line[:-1] if line.endswith(" \\") else line + "\n" for line in lines
    )
    words = shlex.split(shell_command, comments=False, posix=True)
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
    if family == "portfolio_mv":
        mapping.update(_BRAKET)
        mapping.update(_CERTIFICATION)
    if family in _INSTANCE_FAMILIES:
        mapping["model-export-path"] = "modelExportPath"
    favorite_options = []
    preflight_options = []
    action = "run"
    confirmed = False
    seen = set()
    while words:
        token = words.pop(0)
        if not token.startswith("--"):
            raise ValueError(f"Unexpected argument: {token}")
        flag, separator, value = token[2:].partition("=")
        if flag in seen:
            raise ValueError(f"Duplicate option: --{flag}")
        seen.add(flag)
        if flag == "confirm-remote-submit" and not separator:
            confirmed = True
            continue  # Consent is never part of a reusable favorite, even as command text.
        if flag == "action":
            action = value if separator else words.pop(0) if words else ""
            if action not in {"run", "preflight"}:
                raise ValueError("Only run and Braket preflight commands can be saved as favorites")
            continue
        if family == "portfolio_mv" and flag == "data-generator-version":
            raise ValueError(
                "Removed option --data-generator-version: this command cannot be reproduced "
                "with the current generator. Recreate it before running."
            )
        if flag == "pasqal-emulator-service" and family == "portfolio_mv":
            target = None
        elif flag in mapping:
            target = mapping[flag]
        else:
            raise ValueError(f"Option not supported by the UI: --{flag}")
        if target in {"modelExport", "protectAll"}:
            if separator:
                raise ValueError(f"Flag takes no value: --{flag}")
            favorite_options.append(token)
            if flag != "model-export":
                preflight_options.append(token)
            fields[target] = True
            continue
        if not separator:
            if not words or words[0].startswith("--"):
                raise ValueError(f"Missing value for --{flag}")
            value = words.pop(0)
        if not value:
            raise ValueError(f"Empty value for --{flag}")
        favorite_options.append(f"--{flag}={value}" if separator else f"--{flag}")
        if not separator:
            favorite_options.append(value)
        if flag not in {"run-id", "output-root", "model-export-path"}:
            preflight_options.extend(favorite_options[-(1 if separator else 2):])
        if target is None:
            if value != "emu_free":
                raise ValueError("UI only supports the emu_free Pasqal service")
        else:
            fields[target] = value
    from .cli import parse_args

    argv = ["--action", action, *favorite_options]
    if confirmed:
        argv.append("--confirm-remote-submit")
    stderr = io.StringIO()
    try:
        with redirect_stderr(stderr):
            args = parse_args(family, argv)
    except SystemExit as exc:
        if exc.code != 2:
            raise
        raise ValueError(stderr.getvalue().strip().splitlines()[-1]) from None

    if "explicit-tickers" in seen:
        fields["selectionMode"] = "explicit"
    if "mis-chain-strength" in seen:
        fields["chainStrengthMode"] = "manual"
    if seen.intersection(_CERTIFICATION):
        _restore_certification(fields, seen, args.max_reduction_rounds)
    if family == "portfolio_sr":
        fields["misSolver"] = "dwave_simulated_annealing"
        if fields["embeddingProfile"] == "none":
            fields["embeddingProfile"] = ""
    if args.mis_solver_id == _BRAKET_SOLVER:
        _restore_braket_fields(fields)
        action = "preflight"
        # The snapshot is safe to copy; run-only fields remain available in the form.
        favorite_options = preflight_options
    archived_command = (
        "" if args.mis_solver_id in {"ibm_cloud_qpu", "pasqal_cloud_emulator"}
        else shlex.join([*launcher, *invocation, "--action", action, *favorite_options])
    )
    name = fields["runId"] if name is None else name
    if not name.strip() or len(name.encode("utf-16-le")) // 2 > 160:
        raise ValueError("Favorite name must contain 1 to 160 characters")
    return {
        "application": "qreduce-uix-favorites",
        "version": 2,
        "family": family,
        "entries": [
            {
                "name": name.strip(),
                "format": "multiline" if "\n" in command else "inline",
                "command": archived_command,
                "fields": dict(sorted(fields.items())),
            }
        ],
    }
