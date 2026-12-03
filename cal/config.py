"""配置读取：地址、口令与输出目录一律来自环境变量。

规则（与订单技术要求一致）：
* 代码中不出现任何口令字面量，也不提供固定口令回退；
* 必填项缺失时立刻抛 ConfigError，由命令入口以非零退出码终止；
* 日志与异常里只打印脱敏后的数据库地址（口令替换为 ***）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit, urlunsplit

REQUIRED_ENV: tuple[str, ...] = ("CAL_DB_URL", "CAL_OUTPUT_DIR")

_ALLOWED_SCHEMES = ("sqlite", "sqlite+pysqlite", "postgresql+psycopg", "postgresql")


class ConfigError(RuntimeError):
    """环境变量缺失或取值不合法。"""


@dataclass(frozen=True, slots=True)
class Settings:
    db_url: str
    output_dir: Path
    seed: int = 20260301
    workload_limit: float = 8.0
    window_days: int = 90

    @property
    def safe_db_url(self) -> str:
        return mask_db_url(self.db_url)


def mask_db_url(url: str) -> str:
    """把地址中的口令替换为 ***，用于日志与异常输出。"""
    parts = urlsplit(url)
    if parts.password is None:
        return url
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    netloc = f"{parts.username}:***@{host}" if parts.username else f"***@{host}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    source = os.environ if env is None else env
    missing = [name for name in REQUIRED_ENV if not (source.get(name) or "").strip()]
    if missing:
        raise ConfigError(
            "缺少必需的环境变量：" + ", ".join(missing) + "（参见 .env.example，缺失即退出）"
        )

    db_url = source["CAL_DB_URL"].strip()
    scheme = urlsplit(db_url).scheme
    if scheme not in _ALLOWED_SCHEMES:
        raise ConfigError(
            f"CAL_DB_URL 协议不受支持：{scheme!r}，允许：{', '.join(_ALLOWED_SCHEMES)}"
        )

    output_dir = Path(source["CAL_OUTPUT_DIR"].strip())
    if not output_dir.is_absolute():
        output_dir = Path.cwd() / output_dir

    seed = _int_env(source, "CAL_SEED", 20260301)
    workload_limit = _float_env(source, "CAL_WORKLOAD_LIMIT", 8.0)
    window_days = _int_env(source, "CAL_WINDOW_DAYS", 90)
    if workload_limit <= 0:
        raise ConfigError("CAL_WORKLOAD_LIMIT 必须为正数")
    if window_days <= 0:
        raise ConfigError("CAL_WINDOW_DAYS 必须为正数")

    return Settings(
        db_url=db_url,
        output_dir=output_dir,
        seed=seed,
        workload_limit=workload_limit,
        window_days=window_days,
    )


def _int_env(source: Mapping[str, str], name: str, default: int) -> int:
    raw = (source.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数：{raw!r}") from exc


def _float_env(source: Mapping[str, str], name: str, default: float) -> float:
    raw = (source.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是数字：{raw!r}") from exc
