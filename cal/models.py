"""SQLAlchemy 2.0 模型：会员企业、会员经理、流失标签、校准运行记录。

统一字段约定（与项目技术约定一致）：主键 UUID 字符串，业务表带
org_id / site_id / created_at / created_by / updated_at / deleted_at（软删除）。
金额本单不涉及，因此不设金额列。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class MemberManager(Base):
    """会员经理（虚构负责人），承接预警的工单池。"""

    __tablename__ = "member_managers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    monthly_quota: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    enterprises: Mapped[list["Enterprise"]] = relationship(back_populates="manager")


class Enterprise(Base):
    """会员企业（虚构数据）在观测日的快照字段。"""

    __tablename__ = "enterprises"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(16), nullable=False)
    health_score: Mapped[int] = mapped_column(Integer, nullable=False)
    last_interaction_on: Mapped[date] = mapped_column(Date, nullable=False)
    membership_expires_on: Mapped[date] = mapped_column(Date, nullable=False)
    manager_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("member_managers.code"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    manager: Mapped[MemberManager] = relationship(back_populates="enterprises")
    churn_label: Mapped["ChurnLabel | None"] = relationship(
        back_populates="enterprise", uselist=False
    )


class ChurnLabel(Base):
    """90 天流失标签：churn_date 为空表示观测期内未流失。"""

    __tablename__ = "churn_labels"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    enterprise_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("enterprises.code"), unique=True, nullable=False
    )
    churn_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    enterprise: Mapped[Enterprise] = relationship(back_populates="churn_label")


class EnterpriseDailySnapshot(Base):
    """逐日快照：回测窗口内每家企业的健康分、无互动天数与会籍剩余天数。

    有了逐日快照才能算「预警提前天数」（预警日到流失日）而不是只看截面。
    """

    __tablename__ = "enterprise_daily_snapshots"
    __table_args__ = (UniqueConstraint("enterprise_code", "obs_date", name="uq_snapshot_code_date"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    enterprise_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("enterprises.code"), nullable=False, index=True
    )
    obs_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    health_score: Mapped[int] = mapped_column(Integer, nullable=False)
    days_since_interaction: Mapped[int] = mapped_column(Integer, nullable=False)
    days_to_expiry: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LiveThresholdPolicy(Base):
    """线上阈值策略表：本单只读，绝不写入（对照行只是回显该表的值）。"""

    __tablename__ = "live_threshold_policy"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    policy_key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    silent_days: Mapped[int] = mapped_column(Integer, nullable=False)
    silent_max: Mapped[int] = mapped_column(Integer, nullable=False)
    active_min: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CalibrationRun(Base):
    """校准运行记录：推荐结果只落这里，状态固定为 pending_review 待人工复核。"""

    __tablename__ = "calibration_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    window_start: Mapped[date] = mapped_column(Date, nullable=False)
    window_end: Mapped[date] = mapped_column(Date, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    combos_total: Mapped[int] = mapped_column(Integer, nullable=False)
    feasible_total: Mapped[int] = mapped_column(Integer, nullable=False)
    workload_limit: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_review")
    applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    recommendations: Mapped[list["CalibrationRecommendation"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class CalibrationRecommendation(Base):
    """单个推荐组合（同一 run 内 rank 1..3）。"""

    __tablename__ = "calibration_recommendations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False)
    site_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("calibration_runs.id"), nullable=False, index=True
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    silent_days: Mapped[int] = mapped_column(Integer, nullable=False)
    silent_max: Mapped[int] = mapped_column(Integer, nullable=False)
    active_min: Mapped[int] = mapped_column(Integer, nullable=False)
    f1: Mapped[float] = mapped_column(Float, nullable=False)
    precision: Mapped[float] = mapped_column(Float, nullable=False)
    recall: Mapped[float] = mapped_column(Float, nullable=False)
    median_lead_days: Mapped[float] = mapped_column(Float, nullable=False)
    avg_flags_per_manager_month: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_review")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped[CalibrationRun] = relationship(back_populates="recommendations")
