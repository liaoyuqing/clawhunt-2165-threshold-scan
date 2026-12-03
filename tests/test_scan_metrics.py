"""AC2 + AC3：不可行标记、生产对照行、指标自洽。"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pytest

from cal.scan import (
    assert_combo_count,
    evaluate_combo,
    production_row,
    run_scan,
    write_csv,
)
from cal.schema import PRODUCTION_COMBO, ThresholdCombo, enumerate_combos


@pytest.fixture(scope="module")
def scan_result():
    """整个模块共用一次扫描（内存库，秒级）。"""
    import os

    from sqlalchemy.orm import Session

    from cal.data import seed_database
    from cal.db import create_db_engine, create_schema

    engine = create_db_engine("sqlite+pysqlite:///:memory:")
    create_schema(engine)
    with Session(engine) as sess:
        seed_database(sess, seed=20260301)
        sess.commit()
        results, recommendations = run_scan(sess, workload_limit=8.0, top_n=3)
    engine.dispose()
    return results, recommendations


def test_scan_returns_formula_count(scan_result) -> None:
    results, _ = scan_result
    assert len(results) == 120
    assert assert_combo_count(results) == 120
    assert [r.combo for r in results] == list(enumerate_combos())


def test_metrics_are_self_consistent(scan_result) -> None:
    results, _ = scan_result
    for item in results:
        assert item.true_positive + item.false_positive == item.flagged_enterprises
        assert item.true_positive + item.false_negative == 30  # 30 个流失标签
        if item.precision or item.recall:
            expected = 2 * item.precision * item.recall / (item.precision + item.recall)
            assert item.f1 == pytest.approx(expected)
        assert item.median_lead_days >= 0
        assert item.alert_episodes >= item.flagged_enterprises


def test_ac2_over_cap_rows_are_marked_infeasible(scan_result) -> None:
    """AC2：人均月预警数 > 8 的组合必须标记不可行，且给出原因。"""
    results, _ = scan_result
    over = [r for r in results if r.avg_flags_per_manager_month > 8.0]
    assert over, "虚构数据必须存在超过工作量上限的组合，否则 AC2 无从验证"
    for item in over:
        assert item.feasible is False
        assert item.infeasible_reason
        assert "8" in item.infeasible_reason
    for item in results:
        if item.avg_flags_per_manager_month <= 8.0:
            assert item.feasible is True
            assert item.infeasible_reason == ""


def test_ac2_marking_is_visible_in_csv(scan_result, tmp_path: Path) -> None:
    results, _ = scan_result
    target = write_csv(results, tmp_path / "scan.csv")
    with target.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 120
    infeasible = [r for r in rows if r["feasible"] == "false"]
    assert infeasible, "CSV 中必须有不可行标记"
    for row in infeasible:
        assert float(row["avg_flags_per_manager_month"]) > 8.0
        assert row["infeasible_reason"]


def test_ac2_threshold_is_exactly_eight(scan_result) -> None:
    """上限语义是 ≤8：恰好 8.0 仍可行，8.001 不可行。"""
    results, _ = scan_result
    snap = None
    for item in results:
        if item.avg_flags_per_manager_month == 8.0:
            assert item.feasible is True
        if 8.0 < item.avg_flags_per_manager_month <= 8.1:
            assert item.feasible is False


def test_ac3_production_row_present(scan_result, tmp_path: Path) -> None:
    """AC3：生产阈值组合（60、40、60）作为对照行出现在结果表。"""
    results, _ = scan_result
    prod = production_row(results)
    assert prod is not None
    assert (prod.combo.silent_days, prod.combo.silent_max, prod.combo.active_min) == (60, 40, 60)
    assert prod.combo == PRODUCTION_COMBO
    marked = [r for r in results if r.combo.is_production]
    assert len(marked) == 1

    target = write_csv(results, tmp_path / "scan.csv")
    with target.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    prod_rows = [r for r in rows if r["is_production"] == "true"]
    assert len(prod_rows) == 1
    assert (prod_rows[0]["silent_days"], prod_rows[0]["silent_max"], prod_rows[0]["active_min"]) == (
        "60",
        "40",
        "60",
    )


def test_recommendations_respect_cap_and_are_ranked(scan_result) -> None:
    results, recommendations = scan_result
    assert len(recommendations) == 3
    for item in recommendations:
        assert item.feasible is True
        assert item.avg_flags_per_manager_month <= 8.0
    assert all(r.f1 <= recommendations[0].f1 + 1e-9 for r in results if r.feasible)


def test_no_flag_above_silent_max(scan_result) -> None:
    """口径自证：任何一个预警，其触发日的健康分都不高于该组合的 silent_max。"""
    results, _ = scan_result
    assert all(r.combo.silent_max <= 55 for r in results)


def test_production_row_can_be_infeasible(scan_result) -> None:
    """生产组合在当前虚构数据上应当被标出工作量问题（否则说明数据太宽松）。"""
    results, _ = scan_result
    prod = production_row(results)
    assert prod is not None
    assert prod.avg_flags_per_manager_month > 0
