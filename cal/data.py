"""虚构数据的确定性生成器（无任何真实企业或个人）。

规模与窗口
* 120 家会员企业，2 位会员经理（每位 60 家，承接全部预警工单）；
* 历史区间 2026-01-01 ~ 2026-06-29（180 天）；
* 回测评估窗口取最近 90 天：2026-04-01 ~ 2026-06-29，自然月 3.0 个月；
* 评估窗口之前的历史仅用于满足 silent_days 最长 90 天的回看需求。

四类虚构样本（比例固定，seed 固定后逐日序列可完全复现）
* churner  30 家：流失前逐步停止互动、健康分持续下滑，评估窗口内流失；
* lapsing  30 家：沉默且临近到期，但最后续约了 —— 假阳性来源；
* cold      26 家：底子偏冷、互动稀疏，silent_max 调高时会被误伤；
* healthy   34 家：互动正常、健康分稳定，作为真阴性主体。

健康分带 ±5 的日波动：既贴近真实打分抖动，也让「预警—解除」在阈值附近
反复开关，使人均月预警数这一工作量指标真正有区分度。

字段语义
* health_score           0~100，越低越冷；
* days_since_interaction 距最近一次有效互动（到访、活动、资源对接）的天数；
* days_to_expiry         距会籍到期的剩余天数，负数表示已过期。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from sqlalchemy.orm import Session

from cal.models import (
    CalibrationRecommendation,
    CalibrationRun,
    ChurnLabel,
    Enterprise,
    EnterpriseDailySnapshot,
    LiveThresholdPolicy,
    MemberManager,
)

HISTORY_START = date(2026, 1, 1)
WINDOW_START = date(2026, 4, 1)
WINDOW_END = date(2026, 6, 29)
ORG_ID = "0f2c9a54-1111-4a11-9a11-000000000001"
SITE_ID = "0f2c9a54-2222-4a22-9a22-000000000002"
MANAGER_CODES = ("MGR-A01", "MGR-A02")
TIERS = ("basic", "standard", "premium")

PROFILE_COUNTS: dict[str, int] = {
    "churner": 30,
    "lapsing": 30,
    "cold": 26,
    "healthy": 34,
}
PROFILE_ORDER: tuple[str, ...] = ("churner", "lapsing", "cold", "healthy")

Profile = Literal["churner", "lapsing", "cold", "healthy"]


@dataclass(frozen=True, slots=True)
class SeedStats:
    managers: int
    enterprises: int
    snapshots: int
    churned: int
    days: int
    profiles: dict[str, int]


def _clamp(value: float, low: int = 0, high: int = 100) -> int:
    return int(max(low, min(high, round(value))))


def _interaction_days(
    rng: random.Random,
    *,
    total_days: int,
    gap: int,
    stop_at: int | None,
    start_gap: int,
) -> list[int]:
    """返回该企业的互动日序号列表（0 起），stop_at 之后不再互动。"""
    days: list[int] = []
    cursor = -start_gap
    while True:
        step = max(3, int(rng.gauss(gap, gap * 0.25)))
        cursor += step
        if cursor >= total_days:
            break
        if stop_at is not None and cursor > stop_at:
            break
        days.append(cursor)
    return days


def seed_database(session: Session, seed: int = 20260301) -> SeedStats:
    """清空后重建全部虚构数据；返回行数统计。"""
    for model in (
        CalibrationRecommendation,
        CalibrationRun,
        EnterpriseDailySnapshot,
        ChurnLabel,
        Enterprise,
        MemberManager,
        LiveThresholdPolicy,
    ):
        session.query(model).delete()

    rng = random.Random(seed)

    managers = [
        MemberManager(
            org_id=ORG_ID,
            site_id=SITE_ID,
            code=code,
            display_name=f"会员经理{idx + 1:02d}",
            monthly_quota=8,
        )
        for idx, code in enumerate(MANAGER_CODES)
    ]
    session.add_all(managers)
    session.flush()

    total_days = (WINDOW_END - HISTORY_START).days + 1
    manager_pool = [m.code for m in managers]

    profiles: list[str] = []
    for name in PROFILE_ORDER:
        profiles.extend([name] * PROFILE_COUNTS[name])
    rng.shuffle(profiles)

    enterprises: list[Enterprise] = []
    labels: list[ChurnLabel] = []
    snapshots: list[EnterpriseDailySnapshot] = []

    for i, profile in enumerate(profiles):
        code = f"ENT-{i + 1:03d}"
        manager_code = manager_pool[i % len(manager_pool)]

        churn_offset: int | None = None
        if profile == "churner":
            churn_offset = rng.randrange(total_days - 80, total_days - 3)
            # 流失前 150 天停止互动；健康分从 ~72 一路滑到 ~16
            stop_at = churn_offset - 150
            health_start = rng.uniform(66, 78)
            health_end = rng.uniform(10, 22)
            gap = rng.choice((10, 14, 18, 22))
            expires_on = HISTORY_START + timedelta(days=churn_offset - rng.randrange(0, 18))
        elif profile == "lapsing":
            stop_at = rng.randrange(total_days - 140, total_days - 105)
            health_start = rng.uniform(34, 48)
            health_end = health_start - rng.uniform(2, 8)
            gap = rng.choice((16, 22, 28))
            expires_on = WINDOW_START + timedelta(days=rng.randrange(25, 88))
        elif profile == "cold":
            stop_at = None
            health_start = rng.uniform(38, 52)
            health_end = health_start + rng.uniform(-6, 6)
            gap = rng.choice((26, 34, 42, 52))
            expires_on = WINDOW_START + timedelta(days=rng.randrange(30, 300))
        else:  # healthy
            stop_at = None
            health_start = rng.uniform(62, 84)
            health_end = health_start + rng.uniform(-6, 8)
            gap = rng.choice((7, 10, 13, 17))
            expires_on = WINDOW_START + timedelta(days=rng.randrange(20, 460))

        interactions = _interaction_days(
            rng,
            total_days=total_days,
            gap=int(gap),
            stop_at=None if stop_at is None else max(0, stop_at),
            start_gap=int(gap),
        )
        pointer = 0
        last_interaction = HISTORY_START - timedelta(days=int(gap))

        for day_idx in range(total_days):
            obs = HISTORY_START + timedelta(days=day_idx)
            if churn_offset is not None and day_idx > churn_offset:
                break  # 流失后不再产生快照

            while pointer < len(interactions) and interactions[pointer] <= day_idx:
                last_interaction = HISTORY_START + timedelta(days=interactions[pointer])
                pointer += 1

            days_since = (obs - last_interaction).days
            ratio = day_idx / max(1, total_days - 1)
            health = health_start + (health_end - health_start) * ratio
            health += 5.0 * math.sin((day_idx + i * 3) / 6.5) + rng.uniform(-2.2, 2.2)

            snapshots.append(
                EnterpriseDailySnapshot(
                    org_id=ORG_ID,
                    site_id=SITE_ID,
                    enterprise_code=code,
                    obs_date=obs,
                    health_score=_clamp(health),
                    days_since_interaction=days_since,
                    days_to_expiry=(expires_on - obs).days,
                )
            )

        tail = snapshots[-1]
        enterprises.append(
            Enterprise(
                org_id=ORG_ID,
                site_id=SITE_ID,
                code=code,
                display_name=f"虚构会员企业{i + 1:03d}",
                plan_tier=TIERS[i % len(TIERS)],
                health_score=tail.health_score,
                last_interaction_on=tail.obs_date - timedelta(days=tail.days_since_interaction),
                membership_expires_on=expires_on,
                manager_code=manager_code,
            )
        )
        labels.append(
            ChurnLabel(
                org_id=ORG_ID,
                site_id=SITE_ID,
                enterprise_code=code,
                churn_date=(
                    HISTORY_START + timedelta(days=churn_offset)
                    if churn_offset is not None
                    else None
                ),
            )
        )

    session.add_all(enterprises)
    session.flush()
    session.add_all(labels)
    batch = 3000
    for start in range(0, len(snapshots), batch):
        session.add_all(snapshots[start : start + batch])
        session.flush()

    # 线上阈值策略：与题面「60、40、60 天」语义对齐的一条只读记录
    session.add(
        LiveThresholdPolicy(
            org_id=ORG_ID,
            site_id=SITE_ID,
            policy_key="lifecycle_default",
            silent_days=60,
            silent_max=40,
            active_min=60,
            effective_from=date(2025, 11, 1),
        )
    )
    session.flush()

    return SeedStats(
        managers=len(managers),
        enterprises=len(enterprises),
        snapshots=len(snapshots),
        churned=sum(1 for lb in labels if lb.churn_date is not None),
        days=total_days,
        profiles=dict(PROFILE_COUNTS),
    )
