"""可复现性：同 seed 两次生成的虚构数据与扫描结果必须逐行相等（浮点保留 4 位小数后）。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cal.data import seed_database
from cal.db import create_db_engine, create_schema
from cal.models import EnterpriseDailySnapshot
from cal.scan import run_scan


def _scan_once(seed: int = 20260301):
    engine = create_db_engine("sqlite+pysqlite:///:memory:")
    create_schema(engine)
    with Session(engine) as sess:
        seed_database(sess, seed=seed)
        sess.commit()
        count = sess.scalar(select(func.count()).select_from(EnterpriseDailySnapshot))
        results, recommendations = run_scan(sess, workload_limit=8.0, top_n=3)
    engine.dispose()
    return count, results, recommendations


def test_same_seed_gives_identical_results() -> None:
    count_a, results_a, rec_a = _scan_once(20260301)
    count_b, results_b, rec_b = _scan_once(20260301)
    assert count_a == count_b
    assert [r.to_row() for r in results_a] == [r.to_row() for r in results_b]
    assert [r.combo for r in rec_a] == [r.combo for r in rec_b]


def test_different_seed_changes_numbers() -> None:
    _, results_a, _ = _scan_once(20260301)
    _, results_b, _ = _scan_once(777)
    assert [r.to_row() for r in results_a] != [r.to_row() for r in results_b]


def test_scan_is_not_degenerate() -> None:
    """不同阈值组合必须真的产生不同结果，否则扫描没有意义。"""
    _, results, _ = _scan_once(20260301)
    distinct = {(r.flagged_enterprises, round(r.f1, 4)) for r in results}
    assert len(distinct) >= 5
    assert len({r.avg_flags_per_manager_month for r in results}) >= 5


def test_alert_volume_grows_as_thresholds_loosen() -> None:
    """放松沉默线（silent_max 更大）不应减少预警企业数。"""
    _, results, _ = _scan_once(20260301)
    by_silent: dict[int, int] = {}
    for item in results:
        if item.combo.silent_days == 60 and item.combo.active_min == 60:
            by_silent[item.combo.silent_max] = item.flagged_enterprises
    ordered = [by_silent[k] for k in sorted(by_silent)]
    assert ordered == sorted(ordered), f"单调性被破坏：{by_silent}"
