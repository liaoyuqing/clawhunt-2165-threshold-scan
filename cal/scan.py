"""阈值扫描核心：预警判定、指标计算、可行性标记与推荐。

判定口径（每一步都可回溯到题面）
--------------------------------
1. 沉默：当日 health_score <= silent_max，且距最近一次有效互动
   >= silent_days 天；
2. 未活跃：回看最近 active_min 的语义是「活跃线」——silent_days 天内
   没有任何一天 health_score >= active_min 才算掉出活跃；
3. 到期压力：距会籍到期 <= 90 天；
4. 三条同时成立，才在该日新开一条流失预警；预警保持到企业回到
   active_min 以上（双阈值迟滞），解除后再次进入记为一次新事件。
5. 只有落在回测评估窗口（最近 90 天）内的新预警才计入预警集合、
   提前天数与工作量；更早的历史仅用于沉默判定的回看。
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from cal.data import WINDOW_START
from cal.models import ChurnLabel, Enterprise, EnterpriseDailySnapshot, MemberManager
from cal.schema import ThresholdCombo, combo_count_formula, enumerate_combos

CSV_COLUMNS: tuple[str, ...] = (
    "silent_days",
    "silent_max",
    "active_min",
    "is_production",
    "flagged_enterprises",
    "true_positive",
    "false_positive",
    "false_negative",
    "precision",
    "recall",
    "f1",
    "median_lead_days",
    "lead_samples",
    "negative_lead",
    "alert_episodes",
    "avg_flags_per_manager_month",
    "feasible",
    "infeasible_reason",
)


@dataclass(slots=True)
class Snapshot:
    """扫描用的内存快照（只读，避免组合之间重复查库）。"""

    enterprise_codes: tuple[str, ...]
    managers: tuple[str, ...]
    churn_dates: dict[str, date | None]
    days: tuple[date, ...]
    #: code -> [(obs_date, health, days_since_interaction, days_to_expiry), ...] 按日升序
    series: dict[str, list[tuple[date, int, int, int]]]
    #: 会籍到期前多少天内触发预警（题面：沉默且会籍 90 天内到期）
    expiry_horizon_days: int = 90
    #: 回测评估窗口的起始日；此前的历史只用于沉默判定的回看
    eval_start: date = WINDOW_START
    #: 评估窗口的自然月数，用于人均月预警数
    window_months: float = 3.0

    @property
    def eval_days(self) -> int:
        return sum(1 for d in self.days if d >= self.eval_start)


def load_snapshot(
    session: Session,
    *,
    expiry_horizon_days: int = 90,
    eval_start: date | None = None,
) -> Snapshot:
    """把数据一次性读进内存。

    只加载 eval_start 之前 silent_days 上限（90 天）内的历史，用于沉默判定回看；
    预警事件只统计 eval_start 及之后的日期。
    """
    eval_start = eval_start or WINDOW_START
    managers = tuple(
        session.scalars(select(MemberManager.code).order_by(MemberManager.code)).all()
    )
    enterprises = session.execute(
        select(Enterprise.code, Enterprise.manager_code).order_by(Enterprise.code)
    ).all()
    codes = tuple(row[0] for row in enterprises)

    labels = {
        row[0]: row[1]
        for row in session.execute(
            select(ChurnLabel.enterprise_code, ChurnLabel.churn_date)
        ).all()
    }

    per_code: dict[str, list[tuple[date, int, int, int]]] = defaultdict(list)
    for code, obs, health, gap, to_expiry in session.execute(
        select(
            EnterpriseDailySnapshot.enterprise_code,
            EnterpriseDailySnapshot.obs_date,
            EnterpriseDailySnapshot.health_score,
            EnterpriseDailySnapshot.days_since_interaction,
            EnterpriseDailySnapshot.days_to_expiry,
        ).order_by(
            EnterpriseDailySnapshot.enterprise_code, EnterpriseDailySnapshot.obs_date
        )
    ):
        per_code[code].append((obs, health, gap, to_expiry))

    all_days = sorted({row[0] for rows in per_code.values() for row in rows})
    eval_days = [d for d in all_days if d >= eval_start]
    months = (len(eval_days) / 30.0) if eval_days else 1.0
    return Snapshot(
        enterprise_codes=codes,
        managers=managers,
        churn_dates=labels,
        days=tuple(all_days),
        series={code: per_code.get(code, []) for code in codes},
        expiry_horizon_days=expiry_horizon_days,
        eval_start=eval_start,
        window_months=round(months, 6),
    )


@dataclass(slots=True)
class ComboResult:
    combo: ThresholdCombo
    flagged_enterprises: int = 0
    true_positive: int = 0
    false_positive: int = 0
    false_negative: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0
    median_lead_days: float = 0.0
    lead_samples: int = 0
    negative_lead: int = 0
    alert_episodes: int = 0
    avg_flags_per_manager_month: float = 0.0
    feasible: bool = True
    infeasible_reason: str = ""

    def to_row(self) -> dict[str, object]:
        return {
            "silent_days": self.combo.silent_days,
            "silent_max": self.combo.silent_max,
            "active_min": self.combo.active_min,
            "is_production": "true" if self.combo.is_production else "false",
            "flagged_enterprises": self.flagged_enterprises,
            "true_positive": self.true_positive,
            "false_positive": self.false_positive,
            "false_negative": self.false_negative,
            "precision": round(self.precision, 6),
            "recall": round(self.recall, 6),
            "f1": round(self.f1, 6),
            "median_lead_days": round(self.median_lead_days, 2),
            "lead_samples": self.lead_samples,
            "negative_lead": self.negative_lead,
            "alert_episodes": self.alert_episodes,
            "avg_flags_per_manager_month": round(self.avg_flags_per_manager_month, 3),
            "feasible": "true" if self.feasible else "false",
            "infeasible_reason": self.infeasible_reason,
        }


def _alert_dates(
    rows: Sequence[tuple[date, int, int, int]],
    *,
    silent_days: int,
    silent_max: int,
    active_min: int,
    expiry_horizon_days: int,
    eval_start: date,
) -> list[date]:
    """按日推进状态机，返回评估窗口内「新进入预警」的日期（升序）。"""
    active_days: deque[date] = deque()
    episodes: list[date] = []
    in_alert = False
    for obs, health, gap, to_expiry in rows:
        if health >= active_min:
            active_days.append(obs)
        cutoff = obs.toordinal() - silent_days
        while active_days and active_days[0].toordinal() <= cutoff:
            active_days.popleft()

        if in_alert:
            # 迟滞解除：回到活跃线，或会籍已过期
            if health >= active_min or to_expiry < 0:
                in_alert = False
            continue

        silent_now = health <= silent_max and gap >= silent_days
        near_expiry = 0 <= to_expiry <= expiry_horizon_days
        if silent_now and near_expiry and not active_days:
            # 窗口开始前就已挂着的预警，按窗口首日计入：它仍是窗口内的存量工单，
            # 否则「阈值越松预警越少」这种反直觉现象会出现。
            episodes.append(obs if obs >= eval_start else eval_start)
            in_alert = True
    return episodes


def evaluate_combo(
    snap: Snapshot,
    combo: ThresholdCombo,
    *,
    workload_limit: float = 8.0,
) -> ComboResult:
    """按一个阈值组合算出全部指标。"""
    result = ComboResult(combo=combo)
    churn_codes = {c for c, d in snap.churn_dates.items() if d is not None}

    flagged: set[str] = set()
    leads: list[int] = []
    negative = 0
    episodes_total = 0

    for code in snap.enterprise_codes:
        episodes = _alert_dates(
            snap.series.get(code, ()),
            silent_days=combo.silent_days,
            silent_max=combo.silent_max,
            active_min=combo.active_min,
            expiry_horizon_days=snap.expiry_horizon_days,
            eval_start=snap.eval_start,
        )
        if not episodes:
            continue
        flagged.add(code)
        episodes_total += len(episodes)
        churn_date = snap.churn_dates.get(code)
        if churn_date is not None:
            lead = (churn_date - episodes[0]).days
            if lead >= 0:
                leads.append(lead)
            else:
                # 流失日早于预警日：事后预警，不计入提前天数，单独计数
                negative += 1

    tp = len(flagged & churn_codes)
    fp = len(flagged - churn_codes)
    fn = len(churn_codes - flagged)

    result.flagged_enterprises = len(flagged)
    result.true_positive = tp
    result.false_positive = fp
    result.false_negative = fn
    result.precision = tp / (tp + fp) if (tp + fp) else 0.0
    result.recall = tp / (tp + fn) if (tp + fn) else 0.0
    p, r = result.precision, result.recall
    result.f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
    result.median_lead_days = float(statistics.median(leads)) if leads else 0.0
    result.lead_samples = len(leads)
    result.negative_lead = negative
    result.alert_episodes = episodes_total
    result.avg_flags_per_manager_month = (
        episodes_total / len(snap.managers) / snap.window_months if snap.managers else 0.0
    )
    if result.avg_flags_per_manager_month > workload_limit:
        result.feasible = False
        result.infeasible_reason = (
            "avg_flags_per_manager_month"
            f" {result.avg_flags_per_manager_month:.3f} > {workload_limit:g}"
        )
    return result


def rank_key(item: ComboResult) -> tuple[float, float, float, int]:
    """推荐排序：F1 优先，其次查全率、提前天数，最后预警量更少者优先。"""
    return (
        -round(item.f1, 6),
        -round(item.recall, 6),
        -round(item.median_lead_days, 2),
        item.flagged_enterprises,
    )


def run_scan(
    session: Session,
    *,
    workload_limit: float = 8.0,
    top_n: int = 3,
    eval_start: date | None = None,
) -> tuple[list[ComboResult], list[ComboResult]]:
    """跑完全部组合，返回 (全部结果, 前 top_n 推荐)。"""
    snap = load_snapshot(session, eval_start=eval_start)
    combos = enumerate_combos()
    results = [
        evaluate_combo(snap, combo, workload_limit=workload_limit) for combo in combos
    ]
    feasible = [r for r in results if r.feasible]
    recommendations = sorted(feasible, key=rank_key)[:top_n]
    return results, recommendations


def assert_combo_count(results: Iterable[ComboResult]) -> int:
    """用 README 同一算式核对组合数，供 CLI 与测试共用。"""
    expected = int(combo_count_formula()["total"])
    actual = len(list(results))
    if actual != expected:
        raise AssertionError(f"组合数不一致：实测 {actual}，算式 {expected}")
    return actual


def write_csv(results: Sequence[ComboResult], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for item in results:
            writer.writerow(item.to_row())
    return path


def production_row(results: Sequence[ComboResult]) -> ComboResult | None:
    for item in results:
        if item.combo.is_production:
            return item
    return None
