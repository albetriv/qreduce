"""Exercise the local checker transport and optional real LeanInteract session."""

import builtins
import json
import os
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from threading import Event
from time import perf_counter

import pytest

from qreduce.experiments.portfolio_mv.certification.interact import VERSION, LeanSession
from qreduce.experiments.portfolio_mv.certification.prototype import evaluate
from qreduce.experiments.portfolio_mv.certification.quality import (
    QualityRequest,
)
from qreduce.experiments.portfolio_mv.certification.quality import (
    VerificationStatus as Status,
)
from qreduce.experiments.portfolio_mv.certification.verifier import payload, verify
from qreduce.experiments.portfolio_mv.inputs import build_synthetic_portfolio_inputs


@pytest.fixture
def case():
    inputs = build_synthetic_portfolio_inputs(
        "check-mv",
        asset_count=6,
        mis_solver_id="dwave_simulated_annealing",
        min_selected_assets=2,
        max_selected_assets=3,
    )
    p = inputs.problem
    m = inputs.adapter.build_fixing_manifest(p, p.asset_ids[:3])
    values = {f"delta__{a}": int(i < 3) for i, a in enumerate(p.asset_ids)}
    values.update({f"x__{a}": 0.5 if i < 2 else 0.0 for i, a in enumerate(p.asset_ids)})
    r = evaluate(p, m, values, inputs.config.classical_solve, Fraction(1))
    return (
        p,
        m,
        r.evidence.reference,
        r,
        QualityRequest(mode="certified_bounded", max_absolute_loss="1"),
    )


def test_missing_timeout_and_heuristic_do_not_start_verifier(
    tmp_path, case, monkeypatch
):
    original = builtins.__import__

    def guard(name, *args, **kwargs):
        if name.split(".")[0] == "lean_interact":
            pytest.fail("heuristic or expired request imported LeanInteract")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    with LeanSession(tmp_path) as server:
        monkeypatch.setattr(server, "_launch", lambda: pytest.fail("unexpected launch"))
        assert verify(server, *case, deadline=0).status == Status.VERIFICATION_TIMEOUT
        assert (
            verify(server, *case[:-1], QualityRequest()).status == Status.NOT_REQUESTED
        )


def test_exact_coefficients_and_identity(case):
    p, m, ref, r, q = case
    body = json.loads(payload(*case))
    assert Fraction(body["mu"][0]) == Fraction(p.expected_returns[p.asset_ids[0]])
    assert body["excluded"] == [3, 4, 5]
    assert body["delta"][2] == "1/1" and body["x"][2] == "0/1"
    with pytest.raises(ValueError):
        payload(replace(p, risk_aversion=2), m, ref, r, q)
    with pytest.raises(ValueError):
        payload(p, m, ref, replace(r, retained=p.asset_ids), q)


def test_original_model_round_trip_with_nonunit_risk(case):
    p, m, ref, _, request = case
    p = replace(p, risk_aversion=0.3)
    inputs = build_synthetic_portfolio_inputs(
        "check-mv", asset_count=6, mis_solver_id="dwave_simulated_annealing"
    )
    values = {f"x__{a}": float(x) for a, x in zip(p.asset_ids, ref.x, strict=True)}
    values.update(
        {f"delta__{a}": value for a, value in zip(p.asset_ids, ref.delta, strict=True)}
    )
    result = evaluate(p, m, values, inputs.config.classical_solve, Fraction(1))
    body = json.loads(payload(p, m, ref, result, request))
    assert tuple(body["assets"]) == p.asset_ids
    assert Fraction(body["risk"]) == Fraction.from_float(0.3)
    assert Fraction(body["kmin"]) == 2 and Fraction(body["kmax"]) == 3
    assert tuple(map(Fraction, body["x"])) == ref.x
    assert tuple(map(Fraction, body["delta"])) == ref.delta
    for key, source in (
        ("mu", p.expected_returns),
        ("lo", p.lower_bounds),
        ("hi", p.upper_bounds),
    ):
        assert list(map(Fraction, body[key])) == [
            Fraction(source[a]) for a in p.asset_ids
        ]
    matrix = [list(map(Fraction, row)) for row in body["covariance"]]
    assert matrix == [list(map(Fraction, row)) for row in p.covariance]
    # Original mathematical objective, not rounded products from the solver model.
    variance = sum(
        x * y * matrix[i][j] for i, x in enumerate(ref.x) for j, y in enumerate(ref.x)
    )
    income = sum(x * Fraction(mu) for x, mu in zip(ref.x, body["mu"], strict=True))
    assert Fraction(body["ub"]) == Fraction(body["risk"]) * variance - income
    rows = result.evidence.factorization.rows
    anchor = result.evidence.anchor
    scale = result.evidence.factorization.scale
    for j in range(len(rows)):
        center = sum(w * row[j] for w, row in zip(anchor, rows, strict=True))
        for i, row in enumerate(rows):
            assert Fraction(body["factor"][i][j]) == (row[j] - center) / scale


def test_missing_repl_is_optional_and_never_built(case, tmp_path):
    with LeanSession(tmp_path) as session:
        assert (
            verify(session, *case[:-1], QualityRequest()).status == Status.NOT_REQUESTED
        )
        assert verify(session, *case, deadline=0).status == Status.VERIFICATION_TIMEOUT
        assert verify(session, *case).status == Status.VERIFIER_UNAVAILABLE
        assert session.starts == 0


@pytest.mark.parametrize(
    "failure,status",
    [
        ("timeout", Status.VERIFICATION_TIMEOUT),
        ("crash", Status.VERIFIER_UNAVAILABLE),
        ("stale", Status.INVALID_CERTIFICATE),
        ("malformed", Status.INVALID_CERTIFICATE),
        ("not_bool", Status.INVALID_CERTIFICATE),
        ("unavailable", Status.VERIFIER_UNAVAILABLE),
    ],
)
def test_repl_failure_discards_session_without_retry(
    case, tmp_path, monkeypatch, failure, status
):
    killed = []

    class Server:
        def kill(self):
            killed.append(self)

        def run_dict(self, request, timeout):
            assert timeout is None
            seq = request["id"]
            if request["op"] == "version":
                return {"id": seq, "result": VERSION}
            assert request["certificate"] == json.loads(payload(*case))
            if not killed:
                if failure == "timeout":
                    raise TimeoutError
                if failure == "crash":
                    raise ChildProcessError
                if failure == "unavailable":
                    raise RuntimeError("REPL unavailable")
                if failure == "not_bool":
                    return {
                        "id": seq,
                        "result": {"valid": 1, "accepted": 1, "version": VERSION},
                    }
                if failure == "malformed":
                    return {"id": seq, "result": {"valid": True}}
                seq -= 1
            return {
                "id": seq,
                "result": {"accepted": True, "valid": True, "version": VERSION},
            }

    with LeanSession(tmp_path) as session:
        monkeypatch.setattr(session, "_launch", Server)
        assert verify(session, *case).status == status
        assert session.starts == len(killed) == 1
        assert verify(session, *case).status == Status.VERIFIED
        assert session.starts == 2
    assert len(killed) == 2


@pytest.mark.parametrize("phase", ["launch", "version", "check"])
def test_stalled_operation_cannot_publish_late_server_or_result(
    case, tmp_path, monkeypatch, phase
):
    entered, release, killed = Event(), Event(), Event()
    calls = []

    def stall():
        entered.set()
        assert release.wait(5)

    class Server:
        def __init__(self):
            if phase == "launch":
                stall()

        def run_dict(self, request, timeout):
            op = request["op"]
            calls.append(op)
            if op == phase:
                stall()
            answer = (
                VERSION
                if op == "version"
                else {"valid": True, "accepted": True, "version": VERSION}
            )
            return {"id": request["id"], "result": answer}

        def kill(self):
            killed.set()

    with LeanSession(tmp_path) as server:
        monkeypatch.setattr(server, "_launch", Server)
        start = perf_counter()
        try:
            reply = verify(server, *case, deadline=start + 0.2)
            assert entered.is_set() and perf_counter() - start < 2
            assert reply.status == Status.VERIFICATION_TIMEOUT
            assert server._server is None
        finally:
            release.set()
        assert killed.wait(2)
        assert (
            calls
            == {"launch": [], "version": ["version"], "check": ["version", "check"]}[
                phase
            ]
        )
        assert (
            verify(server, *case, deadline=perf_counter() + 2).status == Status.VERIFIED
        )


@pytest.fixture(scope="module")
def session():
    project = os.environ.get("QREDUCE_TEST_LEAN_INTERACT")
    if not project:
        pytest.skip("Optional LeanInteract project not configured")
    with LeanSession(Path(project)) as server:
        # A newly linked Windows executable can have a much slower first start.
        # Bound setup separately, without relaxing the per-certificate deadlines.
        server.warm_up(deadline=perf_counter() + 150)
        yield server


def test_real_stopped_server_requires_new_request(case, session):
    with LeanSession(session.project) as isolated:
        isolated.warm_up(deadline=perf_counter() + 15)
        isolated._server.kill()
        failed = verify(isolated, *case, deadline=perf_counter() + 5)
        assert failed.status == Status.VERIFIER_UNAVAILABLE
        assert isolated._server is None and isolated.starts == 1
        recovered = verify(isolated, *case, deadline=perf_counter() + 15)
        assert recovered.status == Status.VERIFIED and isolated.starts == 2


def test_repl_reuse_and_rejection(case, session):
    p, m, ref, r, request = case
    request = replace(request, time_limit_seconds=20)
    v = verify(session, p, m, ref, r, request)
    assert v.status == Status.VERIFIED, v.diagnostic
    assert (
        verify(session, p, m, ref, replace(r, lower=Fraction(1)), request).status
        == Status.INVALID_CERTIFICATE
    )
    again = verify(session, p, m, ref, r, request)
    assert (
        again.status == Status.VERIFIED
        and again.certificate_reference == v.certificate_reference
    )
    assert session.starts == 1 and session.startup_seconds > 0
    assert session.startup_seconds == pytest.approx(
        session.launch_seconds + session.handshake_seconds
    )


@pytest.mark.parametrize("i,j", [(5, 4), (4, 5), (5, 5)])
def test_gram_checks_both_halves_even_outside_support(case, session, i, j):
    body = json.loads(payload(*case))
    assert body["x"][i] == body["x"][j] == "0/1"
    # Changing a zero-weight coefficient cannot fail via objective recomputation.
    body["covariance"][i][j] = "-1/1"
    for reference in (False, True):
        reply = session.check(body, deadline=perf_counter() + 10, reference=reference)
        assert reply["valid"] is False and reply["accepted"] is False


def test_gram_row_cache_checks_last_column_and_is_request_local(case, session):
    body = json.loads(payload(*case))
    row = body["factor"][-1]
    original = row[-1]
    # Tamper with the last coefficient outside the reference support. Only
    # the matrix check sees it; no previous row may be reused across requests.
    assert body["x"][-1] == "0/1"
    for value, expected in (
        (original, True),
        ("-123456789012345678901/7", False),
        (original, True),
    ):
        row[-1] = value
        for reference in (False, True):
            reply = session.check(
                body, deadline=perf_counter() + 10, reference=reference
            )
            assert reply["valid"] is expected and reply["accepted"] is expected


def test_repl_matches_rational_reference(case, session):
    from qreduce.experiments.portfolio_mv.certification.benchmark import (
        compare_checkers,
    )

    p, m, ref, r, request = case
    request = replace(request, time_limit_seconds=20)
    for estimate in (r, replace(r, upper=Fraction(-1))):
        verification = verify(session, p, m, ref, estimate, request)
        report = compare_checkers(session, verification, deadline=perf_counter() + 20)
        assert report["version"] == verification.version == VERSION
        assert report["certificate_reference"] == verification.certificate_reference
        assert report["accepted"] is report["valid"] is (estimate == r)
        assert report["startup_seconds"] == 0
        assert min(report["reference_seconds"], report["scaled_seconds"]) > 0


@pytest.mark.parametrize("target", ["domain", "solution"])
def test_lean_accepts_and_rejects_tampering(case, session, target):
    p, m, ref, r, req = case
    q = replace(req, target=target, time_limit_seconds=20)
    result = verify(session, p, m, ref, r, q)
    assert result.status == Status.VERIFIED, result.diagnostic
    assert result.certificate_reference and result.version
    assert (
        verify(session, p, m, ref, replace(r, lower=Fraction(1)), q).status
        == Status.INVALID_CERTIFICATE
    )
    for key, value in [
        ("ub", "-1/1"),
        ("excluded", [2]),
        ("excluded", [6]),
        ("factor", [["500/1"] * 6] * 6),
        ("bonus", ["1/1"] * 6),
        ("delta", ["0/1"] * 6),
    ]:
        body = json.loads(result.data)
        body[key] = value
        assert session.check(body, deadline=perf_counter() + 10)["accepted"] is False


def test_lean_distinguishes_valid_but_insufficient_solution_bound(case, session):
    from qreduce.experiments.portfolio_mv.certification.benchmark import (
        compare_checkers,
    )

    p, m, ref, r, _ = case
    # A full domain cannot lose an optimum. Its feasible witness need not be optimal.
    full = replace(m, retained_item_ids=p.asset_ids, excluded_item_ids=(), entries=())
    exact = replace(
        r,
        evidence=replace(r.evidence, epsilon=Fraction(1, 10**12)),
        retained=p.asset_ids,
        direct=False,
        domain_loss_bound=Fraction(),
    )
    request = QualityRequest(
        mode="certified_bounded", max_absolute_loss="1e-12", target="solution", time_limit_seconds=20
    )
    insufficient = verify(session, p, full, ref, exact, request)
    assert insufficient.status == Status.INSUFFICIENT_BOUND
    pair = compare_checkers(session, insufficient, deadline=perf_counter() + 20)
    assert pair["valid"] is True and pair["accepted"] is False
    assert (
        verify(session, p, full, ref, exact, replace(request, target="domain")).status
        == Status.VERIFIED
    )


def test_lean_comparison_keeps_all_five_cases(session):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    from qreduce.experiments.portfolio_mv.certification.benchmark import measure

    report = measure(
        asset_count=6, loss="1", checker=session, certification_seconds=0, seconds=30
    )
    assert report["C"]["assets"] == report["A"]["assets"] == 6
    assert report["E"]["assets"] == report["D"]["assets"] == report["B"]["assets"]
    assert report["C"]["checked_exclusions"] == []
    for case in ("C", "E"):
        assert report[case]["backend"] == "lean_interact"
        assert report[case]["verification_status"] == "verified"
        assert report[case]["certificate_reference"]
        assert report[case]["final_solve_seconds"] is None
        assert Fraction(report[case]["certified_max_domain_loss"]) <= 1
    assert "verification_status" not in report["D"]


def test_lean_strict_solution_after_full_reinsertion(session):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    from qreduce.experiments.portfolio_mv.certification.benchmark import measure

    report = measure(
        asset_count=6, loss="1e-30", target="solution", checker=session, seconds=30
    )
    e = report["E"]
    assert e["initial_verification_status"] == "verified"
    assert e["initial_target"] == "domain" and not e["checked_exclusions"]
    assert (
        e["final_verification_status"]
        == e["verification_status"]
        == "insufficient_bound"
    )
    assert e["final_certificate_reference"] != e["initial_certificate_reference"]
    assert e["adoption_action"] == "fail" and not e["threshold_met"]
    assert e["objective"] is e["certified_max_solution_loss"] is None
    assert e["assets"] is None and e["final_solve_seconds"] is not None
    (attempt,) = e["solve_attempts"]
    assert attempt["assets"] == 6 and attempt["reinserted"] == 3
    assert attempt["postcheck"] == "passed"


def test_lean_partial_reinsertion_proves_domain_but_not_solution_threshold(session):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    from qreduce.experiments.portfolio_mv.certification.benchmark import measure

    report = measure(
        asset_count=12,
        seed=17,
        lower_bound=1e-6,
        loss="1e-30",
        min_selected_assets=2,
        max_selected_assets=4,
        checker=session,
        seconds=30,
    )
    e = report["E"]
    assert report["B"]["assets"] == 7 and e["assets"] == 8
    assert e["reinserted"] == 1 and len(e["checked_exclusions"]) == 4
    assert e["certified_reduction"] and e["threshold_met"]
    assert e["certified_max_domain_loss"] == "0"
    assert e["final_verification_status"] == "insufficient_bound"
    assert e["certified_max_solution_loss"] is None
    assert Fraction(e["certified_max_reference_solution_loss"]) > 0
    assert e["final_certificate_reference"] != e["initial_certificate_reference"]


def test_fail_rejects_partial_reinsertion(session):
    pytest.importorskip("pyscipopt")
    pytest.importorskip("dwave.samplers")
    from qreduce.experiments.portfolio_mv.certification.benchmark import measure

    e = measure(
        asset_count=12,
        seed=17,
        lower_bound=1e-6,
        loss="1e-30",
        min_selected_assets=2,
        max_selected_assets=4,
        checker=session,
        seconds=30,
        exclusion_policy="fail",
    )["E"]
    assert e["verification_status"] == "insufficient_bound"
    assert e["adoption_action"] == "fail" and not e["threshold_met"]
    assert not e["solve_attempts"] and e["objective"] is None
