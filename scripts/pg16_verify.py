"""在 PostgreSQL 16 上加验一遍：建独立 schema，跑通 seed 与 scan，最后清理。

所有连接参数（地址、端口、账号、口令）只从环境变量读取：
    CAL_PGHOST / CAL_PGPORT / CAL_PGUSER / CAL_PGDB / CAL_PGPASS
脚本内不含任何口令或内网地址字面量；写日志时把地址替换成 <pg-host>。

用法（仓库根目录）：
    python scripts/pg16_verify.py
输出：
    docs/checks/run-pg16.log（地址已脱敏）
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "docs" / "checks" / "run-pg16.log"
SCHEMA = "cal2165"
FENCE = "`" * 3


def _redact(text: str, host: str, port: str) -> str:
    out = text.replace(f"{host}:{port}", "<pg-host>:<pg-port>")
    out = out.replace(host, "<pg-host>")
    return out


def main() -> int:
    password = os.environ.get("CAL_PGPASS", "").strip()
    host = os.environ.get("CAL_PGHOST", "").strip()
    missing = [n for n in ("CAL_PGHOST", "CAL_PGPASS") if not os.environ.get(n, "").strip()]
    if missing:
        print("缺少环境变量：" + ", ".join(missing) + "，跳过 PostgreSQL 加验。", file=sys.stderr)
        return 2

    port = os.environ.get("CAL_PGPORT", "5432")
    user = os.environ.get("CAL_PGUSER", "postgres")
    dbname = os.environ.get("CAL_PGDB", "postgres")
    out_dir = os.environ.get("CAL_OUTPUT_DIR", str(ROOT / "docs" / "checks" / "pg16-out"))

    import psycopg

    dsn = f"host={host} port={port} user={user} dbname={dbname}"
    lines: list[str] = ["# PostgreSQL 16 加验日志（地址已脱敏）", ""]

    with psycopg.connect(dsn, password=password, connect_timeout=20) as conn:
        with conn.cursor() as cur:
            cur.execute("select version()")
            version = cur.fetchone()[0]
            cur.execute(f"drop schema if exists {SCHEMA} cascade")
            cur.execute(f"create schema {SCHEMA}")
        conn.commit()
    lines.append(f"server: {version}")
    lines.append("")

    url = (
        f"postgresql+psycopg://{user}:{quote(password, safe='')}@"
        f"{host}:{port}/{dbname}?options=" + quote(f"-csearch_path={SCHEMA}", safe="")
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("CAL_")}
    env.update({
        "CAL_DB_URL": url,
        "CAL_OUTPUT_DIR": out_dir,
        "CAL_SEED": os.environ.get("CAL_SEED", "20260301"),
        "PYTHONPATH": str(ROOT),
        "PYTHONIOENCODING": "utf-8",
    })

    rc = 0
    for args in (["seed"], ["scan-thresholds"]):
        cmd = [sys.executable, "-m", "cal", *args]
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
        rc = rc or proc.returncode
        lines.append(f"## python -m cal {args[0]}")
        lines.append(f"exit={proc.returncode}")
        lines.append(FENCE)
        payload = (proc.stdout or "").strip()
        try:
            data = json.loads(payload.splitlines()[-1])
            lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        except (ValueError, IndexError):
            lines.append(payload or "(空)")
        lines.append(FENCE)
        if proc.stderr.strip():
            lines.append("stderr:")
            lines.append(FENCE)
            lines.append(proc.stderr.strip())
            lines.append(FENCE)
        lines.append("")

    with psycopg.connect(dsn, password=password, connect_timeout=20) as conn:
        with conn.cursor() as cur:
            cur.execute(f"select count(*) from {SCHEMA}.calibration_runs")
            runs = cur.fetchone()[0]
            cur.execute(f"select count(*) from {SCHEMA}.calibration_recommendations")
            recs = cur.fetchone()[0]
            cur.execute(f"select count(*) from {SCHEMA}.enterprise_daily_snapshots")
            snaps = cur.fetchone()[0]
            cur.execute(f"select count(*) from {SCHEMA}.calibration_runs where applied")
            applied = cur.fetchone()[0]
            lines.append(f"落库核对：calibration_runs={runs} recommendations={recs} "
                         f"snapshots={snaps} applied_true={applied}")
            cur.execute(f"drop schema if exists {SCHEMA} cascade")
        conn.commit()
    lines.append("清理：schema 已删除")

    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(_redact("\n".join(lines) + "\n", host, port), encoding="utf-8")
    print(_redact("\n".join(lines), host, port))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())