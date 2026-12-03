"""扫描空间定义与组合枚举。

扫描范围严格照题面：
* silent_max ∈ {30, 35, 40, 45, 50, 55} —— 30–55，步长 5，共 6 个值；
* silent_days ∈ {45, 60, 75, 90} —— 共 4 个值；
* active_min ∈ {50, 55, 60, 65, 70, 75} —— 50–75，步长 5，但必须满足
  active_min >= silent_max + 10；该约束使不同 silent_max 下可用的
  active_min 个数不同，因此组合总数不是 6 × 6 × 4 = 144。

组合数的算式（README 与测试共用同一份来源）：

    对每个 silent_max = k，可用 active_min 个数 = 6 - max(0, (k + 10 - 50) // 5)
    合计 = 4 x (6 + 6 + 6 + 5 + 4 + 3) = 4 x 30 = 120

逐项：k=30 / 35 / 40 → 6 个；k=45 → 5 个；k=50 → 4 个；k=55 → 3 个。
括号内 6+6+6+5+4+3 = 30，再乘 silent_days 的 4 个值：30 x 4 = 120。
若忽略 active_min 下界约束会得到 6 x 6 x 4 = 144，多算的 24 个是非法组合。
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Iterator

SILENT_MAX_VALUES: tuple[int, ...] = (30, 35, 40, 45, 50, 55)
ACTIVE_MIN_VALUES: tuple[int, ...] = (50, 55, 60, 65, 70, 75)
SILENT_DAYS_VALUES: tuple[int, ...] = (45, 60, 75, 90)

#: active_min 相对 silent_max 的最小间隔（题面：至少比 silent_max 高 10）
MIN_ACTIVE_GAP = 10

#: 生产在用的阈值组合，作为对照行。题面写作「60、40、60 天」，
#: 语义对齐为 silent_days=60（无互动天数）、silent_max=40（沉默线）、
#: active_min=60（活跃线）。见 README「生产对照行的语义对齐」。
#: 这里先以三元组声明，避免与类定义互相引用。
PRODUCTION_VALUES: tuple[int, int, int] = (60, 40, 60)


@dataclass(frozen=True, order=True, slots=True)
class ThresholdCombo:
    """一个待扫描的生命周期阈值组合。"""

    silent_days: int
    silent_max: int
    active_min: int

    def __post_init__(self) -> None:
        if self.silent_max not in SILENT_MAX_VALUES:
            raise ValueError(f"silent_max 越界：{self.silent_max}")
        if self.active_min not in ACTIVE_MIN_VALUES:
            raise ValueError(f"active_min 越界：{self.active_min}")
        if self.silent_days not in SILENT_DAYS_VALUES:
            raise ValueError(f"silent_days 越界：{self.silent_days}")
        if self.active_min < self.silent_max + MIN_ACTIVE_GAP:
            raise ValueError(
                f"active_min({self.active_min}) 必须 >= silent_max({self.silent_max}) + {MIN_ACTIVE_GAP}"
            )

    @property
    def label(self) -> str:
        return f"silent_days={self.silent_days};silent_max={self.silent_max};active_min={self.active_min}"

    @property
    def is_production(self) -> bool:
        return (self.silent_days, self.silent_max, self.active_min) == PRODUCTION_VALUES


PRODUCTION_COMBO = ThresholdCombo(
    silent_days=PRODUCTION_VALUES[0],
    silent_max=PRODUCTION_VALUES[1],
    active_min=PRODUCTION_VALUES[2],
)


def active_min_options(silent_max: int) -> tuple[int, ...]:
    """返回某个 silent_max 下所有合法的 active_min 取值。"""
    lower = silent_max + MIN_ACTIVE_GAP
    return tuple(v for v in ACTIVE_MIN_VALUES if v >= lower)


def combo_count_formula() -> dict[str, object]:
    """组合数算式与结果，README 与测试共用这一份来源。"""
    per_silent: dict[int, int] = {k: len(active_min_options(k)) for k in SILENT_MAX_VALUES}
    inner = sum(per_silent.values())
    total = inner * len(SILENT_DAYS_VALUES)
    return {
        "per_silent_max": per_silent,
        "inner_sum": inner,
        "silent_days_count": len(SILENT_DAYS_VALUES),
        "total": total,
        "formula": "4 x (6 + 6 + 6 + 5 + 4 + 3) = 4 x 30 = 120",
    }


def enumerate_combos() -> tuple[ThresholdCombo, ...]:
    """按题面约束枚举全部组合，顺序稳定（silent_days → silent_max → active_min）。"""
    out: list[ThresholdCombo] = []
    for silent_days, silent_max in product(SILENT_DAYS_VALUES, SILENT_MAX_VALUES):
        for active_min in active_min_options(silent_max):
            out.append(
                ThresholdCombo(
                    silent_days=silent_days, silent_max=silent_max, active_min=active_min
                )
            )
    return tuple(out)


def iter_combos() -> Iterator[ThresholdCombo]:
    return iter(enumerate_combos())
