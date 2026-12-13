"""T17 (docs/ml-spec.md §8): gate truth table -- each check failing alone implies
`passed=False`; all passing implies `passed=True`; with no `active` the count check is
`mae_vs_ref` and no `_vs_active` check is present; with an `active` the count check is
`mae_vs_active` instead; JSON shape matches docs/api.md §4's `Gate` type exactly.
"""

from __future__ import annotations

import pytest

from dockcast_ml.gate import evaluate_gate

_CHECK_NAMES_NO_ACTIVE = [
    "brier_bike_vs_ref",
    "brier_dock_vs_ref",
    "ece_bike",
    "ece_dock",
    "mae_vs_ref",
]

_CHECK_NAMES_WITH_ACTIVE = [
    "brier_bike_vs_ref",
    "brier_dock_vs_ref",
    "ece_bike",
    "ece_dock",
    "brier_bike_vs_active",
    "brier_dock_vs_active",
    "mae_vs_active",
]


def _base() -> tuple[dict, dict, dict]:
    ref = {"brier_bike": 0.20, "brier_dock": 0.20, "ece_bike": 0.02, "ece_dock": 0.02, "mae": 2.0}
    cand = {
        "brier_bike": 0.9 * ref["brier_bike"],
        "brier_dock": 0.9 * ref["brier_dock"],
        "ece_bike": 0.02,
        "ece_dock": 0.02,
        "mae": 0.9 * ref["mae"],
    }
    active = {
        "brier_bike": cand["brier_bike"],
        "brier_dock": cand["brier_dock"],
        "mae": cand["mae"],
    }
    return cand, ref, active


def test_all_pass() -> None:
    cand, ref, active = _base()
    result = evaluate_gate(cand, ref, active, "bd_cal")
    assert result.passed is True
    for check in result.checks:
        assert check.ok is True

    json_ = result.to_json()
    assert set(json_.keys()) == {"passed", "checks"}
    assert json_["passed"] is True
    assert [c["name"] for c in json_["checks"]] == _CHECK_NAMES_WITH_ACTIVE
    for c in json_["checks"]:
        assert set(c.keys()) == {"name", "value", "threshold", "ok"}


def test_no_active_checks_count_against_ref() -> None:
    cand, ref, _active = _base()
    result = evaluate_gate(cand, ref, None, "bd_raw")
    assert result.passed is True
    assert [c.name for c in result.checks] == _CHECK_NAMES_NO_ACTIVE


def _mutate(check_name: str) -> tuple[dict, dict, dict]:
    cand, ref, active = _base()
    if check_name == "brier_bike_vs_ref":
        cand["brier_bike"] = ref["brier_bike"] * 0.96
        active["brier_bike"] = cand["brier_bike"]
    elif check_name == "brier_dock_vs_ref":
        cand["brier_dock"] = ref["brier_dock"] * 0.96
        active["brier_dock"] = cand["brier_dock"]
    elif check_name == "ece_bike":
        cand["ece_bike"] = 0.06
    elif check_name == "ece_dock":
        cand["ece_dock"] = 0.06
    elif check_name == "mae_vs_ref":
        cand["mae"] = ref["mae"] * 1.01
        active["mae"] = cand["mae"]
    elif check_name == "brier_bike_vs_active":
        active["brier_bike"] = cand["brier_bike"] * 0.9
    elif check_name == "brier_dock_vs_active":
        active["brier_dock"] = cand["brier_dock"] * 0.9
    elif check_name == "mae_vs_active":
        active["mae"] = cand["mae"] * 0.9
    else:
        raise ValueError(check_name)
    return cand, ref, active


def _assert_fails_alone(result, check_name: str) -> None:
    assert result.passed is False
    by_name = {c.name: c.ok for c in result.checks}
    assert by_name[check_name] is False
    for name, ok in by_name.items():
        if name != check_name:
            assert ok is True, f"{name} should still pass when only {check_name} fails"


@pytest.mark.parametrize("check_name", _CHECK_NAMES_WITH_ACTIVE)
def test_each_check_fails_alone_with_active(check_name: str) -> None:
    cand, ref, active = _mutate(check_name)
    _assert_fails_alone(evaluate_gate(cand, ref, active, "bd_cal"), check_name)


@pytest.mark.parametrize("check_name", _CHECK_NAMES_NO_ACTIVE)
def test_each_check_fails_alone_without_active(check_name: str) -> None:
    cand, ref, _active = _mutate(check_name)
    _assert_fails_alone(evaluate_gate(cand, ref, None, "bd_cal"), check_name)


def test_count_worse_than_ref_but_better_than_active_promotes() -> None:
    """The 2026-12-13 run (candidate #263, active #223, ref bd_cal): the candidate's count MAE
    was 6.9% above bd_cal's, which the old `mae_vs_ref` check rejected, although it beat the
    active gbm by 3.8% (bike) and 6.5% (dock) on Brier. `cand` and `ref` are the stored
    `metrics_val`; the active's Brier follows from the stored `_vs_active` ratios. Its val
    count MAE is not stored, so it uses the 7-day online ratio of active to shadow
    (0.6027 / 0.5907)."""
    ref = {
        "brier_bike": 0.050804,
        "brier_dock": 0.012678,
        "ece_bike": 0.0,
        "ece_dock": 0.0,
        "mae": 0.542821,
    }
    cand = {
        "brier_bike": 0.047848,
        "brier_dock": 0.011666,
        "ece_bike": 0.003034,
        "ece_dock": 0.001649,
        "mae": 0.580393,
    }
    active = {
        "brier_bike": 0.047848 / 0.9621,
        "brier_dock": 0.011666 / 0.9349,
        "mae": 0.580393 * 0.6027 / 0.5907,
    }

    result = evaluate_gate(cand, ref, active, "bd_cal")

    by_name = {c.name: c for c in result.checks}
    assert "mae_vs_ref" not in by_name
    assert by_name["mae_vs_active"].ok is True
    assert by_name["mae_vs_active"].value == pytest.approx(0.5907 / 0.6027)
    assert result.passed is True

    # The same candidate at the first cutover (no active gbm) is still held to bd on counts.
    first = evaluate_gate(cand, ref, None, "bd_cal")
    assert first.passed is False
    assert [c.name for c in first.checks if not c.ok] == ["mae_vs_ref"]
