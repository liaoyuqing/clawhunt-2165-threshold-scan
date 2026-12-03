"""端到端：环境变量缺失即退出、CLI 跑通、产物写入磁盘、生成的结果可被 CS 回归。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cal.config import ConfigError, load_settings, mask_db_url


def _run(args: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    merged = {k: v for k, v in os.environ.items() if not k.startswith("CAL_")}
    merged.update(env)
    merged.setdefault("PYTHONIOENCODING", "utf-8")
    return subprocess.run(
        [sys.executable, "-m", "cal", *args],
        cwd=str(cwd),
        env=merged,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


def test_missing_env_exits_with_code_2(repo_root: Path, tmp_path: Path) -> None:
    """口令与配置只从环境变量读取：缺失即报错退出，绝不回退到内置默认值。"""
    proc = _run(["scan-thresholds"], {"CAL_SEED": "20260301"}, repo_root)
    assert proc.returncode == 2
    assert "CAL_DB_URL" in proc.stderr
    assert "CAL_OUTPUT_DIR" in proc.stderr


def test_missing_only_output_dir_also_fails(repo_root: Path) -> None:
    proc = _run(
        ["scan-thresholds"],
        {"CAL_DB_URL": "sqlite+pysqlite:///:memory:"},
        repo_root,
    )
    assert proc.returncode == 2
    assert "CAL_OUTPUT_DIR" in proc.stderr


def test_unsupported_scheme_rejected() -> None:
    with pytest.raises(ConfigError):
        load_settings(
            {
                "CAL_DB_URL": "mysql://user:pw@db:3306/x",
                "CAL_OUTPUT_DIR": "./out",
            }
        )


def test_cli_scan_writes_csv_and_report(repo_root: Path, env_vars: dict[str, str]) -> None:
    proc = _run(["scan-thresholds"], env_vars, repo_root)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["combos"] == 120
    assert payload["run_status"] == "pending_review"
    assert len(payload["recommendations"]) == 3

    csv_path = Path(payload["csv"])
    report_path = Path(payload["report"])
    assert csv_path.is_file() and report_path.is_file()

    header = csv_path.read_text(encoding="utf-8").splitlines()[0]
    assert "feasible" in header and "avg_flags_per_manager_month" in header
    body = csv_path.read_text(encoding="utf-8")
    assert len(body.strip().splitlines()) == 121  # 表头 + 120 个组合

    report = report_path.read_text(encoding="utf-8")
    assert "待复核" in report
    assert "pending_review" in report
    assert "120" in report


def test_cli_seed_is_idempotent(repo_root: Path, env_vars: dict[str, str]) -> None:
    first = _run(["seed"], env_vars, repo_root)
    second = _run(["seed"], env_vars, repo_root)
    assert first.returncode == 0 and second.returncode == 0
    a = json.loads(first.stdout.strip().splitlines()[-1])
    b = json.loads(second.stdout.strip().splitlines()[-1])
    assert a["enterprises"] == b["enterprises"] == 120
    assert a["churned"] == b["churned"] == 30


def test_mask_db_url_hides_password() -> None:
    masked = mask_db_url("postgresql+psycopg://member:sup3rsecret@db-host:5432/app")
    assert "sup3rsecret" not in masked
    assert "***" in masked
