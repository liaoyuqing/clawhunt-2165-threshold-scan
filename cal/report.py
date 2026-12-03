"""推荐说明与校准运行记录的落库（只写运行记录，绝不改线上阈值）。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from cal.data import ORG_ID, SITE_ID, WINDOW_END, WINDOW_START
from cal.models import CalibrationRecommendation, CalibrationRun, LiveThresholdPolicy
from cal.scan import ComboResult, production_row
from cal.schema import PRODUCTION_COMBO, combo_count_formula

RUN_STATUS = "pending_review"


def live_policy_snapshot(session: Session) -> dict[str, object] | None:
    row = session.scalars(
        select(LiveThresholdPolicy).where(LiveThresholdPolicy.policy_key == "lifecycle_default")
    ).first()
    if row is None:
        return None
    return {
        "silent_days": row.silent_days,
        "silent_max": row.silent_max,
        "active_min": row.active_min,
        "effective_from": row.effective_from.isoformat(),
    }


def record_run(
    session: Session,
    results: Sequence[ComboResult],
    recommendations: Sequence[ComboResult],
    *,
    seed: int,
    workload_limit: float,
) -> CalibrationRun:
    """把本次扫描与推荐写入校准运行记录，状态固定 pending_review。"""
    feasible_total = sum(1 for r in results if r.feasible)
    run = CalibrationRun(
        org_id=ORG_ID,
        site_id=SITE_ID,
        run_at=datetime.now(timezone.utc),
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        seed=seed,
        combos_total=len(results),
        feasible_total=feasible_total,
        workload_limit=workload_limit,
        status=RUN_STATUS,
        applied=False,
        notes=(
            "阈值扫描结果，仅供人工复核；未改动线上阈值、未对外发送、未涉及金额。"
            f"组合数算式：{combo_count_formula()['formula']}"
        ),
    )
    session.add(run)
    session.flush()

    for rank, item in enumerate(recommendations, start=1):
        session.add(
            CalibrationRecommendation(
                org_id=ORG_ID,
                site_id=SITE_ID,
                run_id=run.id,
                rank=rank,
                silent_days=item.combo.silent_days,
                silent_max=item.combo.silent_max,
                active_min=item.combo.active_min,
                f1=round(item.f1, 6),
                precision=round(item.precision, 6),
                recall=round(item.recall, 6),
                median_lead_days=round(item.median_lead_days, 2),
                avg_flags_per_manager_month=round(item.avg_flags_per_manager_month, 3),
                status=RUN_STATUS,
            )
        )
    session.flush()
    return run


def render_recommendations(
    results: Sequence[ComboResult],
    recommendations: Sequence[ComboResult],
    run: CalibrationRun | None,
    *,
    seed: int,
    workload_limit: float,
    live_policy: dict[str, object] | None,
) -> str:
    total = len(results)
    feasible = sum(1 for r in results if r.feasible)
    prod = production_row(results)
    run_id = run.id if run is not None else "未记录（--no-record）"
    run_status = run.status if run is not None else "not_recorded"
    lines: list[str] = [
        "# 生命周期阈值扫描 · 推荐组合（待复核）",
        "",
        f"- 校准运行记录 id：`{run_id}`",
        f"- 状态：`{run_status}`（仅写入校准运行记录，待人工复核；未改线上阈值）",
        f"- 观测窗口：{WINDOW_START.isoformat()} ~ {WINDOW_END.isoformat()}",
        f"- 随机种子：{seed}",
        f"- 组合总数：{total}（算式 {combo_count_formula()['formula']}）",
        f"- 满足人均月预警数 ≤ {workload_limit:g} 的可行组合：{feasible}",
        "",
        "## 生产对照组合",
        "",
    ]
    if prod is not None:
        lines += [
            f"- 组合：silent_days={prod.combo.silent_days}、silent_max={prod.combo.silent_max}、active_min={prod.combo.active_min}",
            f"- 查准率 {prod.precision:.4f} · 查全率 {prod.recall:.4f} · F1 {prod.f1:.4f}",
            f"- 预警企业数 {prod.flagged_enterprises} · 提前天数中位数 {prod.median_lead_days:.1f} 天",
            f"- 人均月预警数 {prod.avg_flags_per_manager_month:.3f} · 可行：{'是' if prod.feasible else '否'}",
        ]
    if live_policy:
        lines.append(
            "- 线上策略表当前值："
            f"silent_days={live_policy['silent_days']}、silent_max={live_policy['silent_max']}、"
            f"active_min={live_policy['active_min']}（生效日 {live_policy['effective_from']}）"
        )
    lines += ["", "## 推荐前 3 组合", ""]
    lines.append("| 排名 | silent_days | silent_max | active_min | 查准率 | 查全率 | F1 | 提前天数中位数 | 人均月预警数 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for rank, item in enumerate(recommendations, start=1):
        lines.append(
            f"| {rank} | {item.combo.silent_days} | {item.combo.silent_max} | {item.combo.active_min} "
            f"| {item.precision:.4f} | {item.recall:.4f} | {item.f1:.4f} "
            f"| {item.median_lead_days:.1f} | {item.avg_flags_per_manager_month:.3f} |"
        )
    lines += [
        "",
        "## 使用边界",
        "",
        "1. 本文件与对应的校准运行记录都是待复核状态，不构成对线上阈值的变更。",
        "2. 线上阈值表 `live_threshold_policy` 在本命令中只读；命令不会写入该表。",
        "3. 全部分析基于虚构数据，不含任何真实企业或个人信息。",
        "",
    ]
    return "\n".join(lines)


def write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path
