"""AC1：扫描组合数与 README 中给出的计算结果一致（测试断言）。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from cal.schema import (
    ACTIVE_MIN_VALUES,
    MIN_ACTIVE_GAP,
    PRODUCTION_COMBO,
    SILENT_DAYS_VALUES,
    SILENT_MAX_VALUES,
    ThresholdCombo,
    active_min_options,
    combo_count_formula,
    enumerate_combos,
)

README = Path(__file__).resolve().parents[1] / "README.md"


def test_scan_space_bounds_match_spec() -> None:
    """题面区间：silent_max 30–55 步长 5；active_min 50–75 步长 5；silent_days 4 值。"""
    assert SILENT_MAX_VALUES == (30, 35, 40, 45, 50, 55)
    assert ACTIVE_MIN_VALUES == (50, 55, 60, 65, 70, 75)
    assert SILENT_DAYS_VALUES == (45, 60, 75, 90)


def test_active_min_options_per_silent_max() -> None:
    """active_min >= silent_max + 10 的约束导致每个 silent_max 可用个数不同。"""
    expected = {30: 6, 35: 6, 40: 6, 45: 5, 50: 4, 55: 3}
    actual = {k: len(active_min_options(k)) for k in SILENT_MAX_VALUES}
    assert actual == expected


def test_combo_count_equals_formula() -> None:
    """组合数 = 4 x (6 + 6 + 6 + 5 + 4 + 3) = 120，与枚举结果一致。"""
    formula = combo_count_formula()
    assert formula["per_silent_max"] == {30: 6, 35: 6, 40: 6, 45: 5, 50: 4, 55: 3}
    assert formula["inner_sum"] == 30
    assert formula["silent_days_count"] == 4
    assert formula["total"] == 4 * 30 == 120

    combos = enumerate_combos()
    assert len(combos) == formula["total"]
    assert len(set(combos)) == len(combos), "组合不能重复"


def test_every_combo_respects_lower_bound() -> None:
    for combo in enumerate_combos():
        assert combo.active_min >= combo.silent_max + MIN_ACTIVE_GAP
        assert combo.silent_max in SILENT_MAX_VALUES
        assert combo.active_min in ACTIVE_MIN_VALUES
        assert combo.silent_days in SILENT_DAYS_VALUES


def test_illegal_combo_is_rejected() -> None:
    with pytest.raises(ValueError):
        ThresholdCombo(silent_days=60, silent_max=55, active_min=60)  # 差距不足 10
    with pytest.raises(ValueError):
        ThresholdCombo(silent_days=60, silent_max=60, active_min=70)  # silent_max 越界


def test_readme_states_same_number_and_formula() -> None:
    """README 里的算式与结论必须与代码同源，否则本测试失败。"""
    text = README.read_text(encoding="utf-8")
    formula = combo_count_formula()
    assert formula["formula"] in text, "README 必须写出组合数算式"
    stated = re.findall(r"组合总数[：:]\s*(\d+)", text)
    assert stated, "README 必须给出组合总数"
    assert int(stated[0]) == formula["total"] == len(enumerate_combos())


def test_production_combo_is_in_scan_space() -> None:
    combos = set(enumerate_combos())
    assert PRODUCTION_COMBO in combos
    assert (
        PRODUCTION_COMBO.silent_days,
        PRODUCTION_COMBO.silent_max,
        PRODUCTION_COMBO.active_min,
    ) == (60, 40, 60)
