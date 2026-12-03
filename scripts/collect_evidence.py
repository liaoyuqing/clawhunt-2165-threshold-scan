"""生成 docs/checks 证据：环境变量缺失时的退出码与报错，以及口令脱敏示例。

用法（仓库根目录）：
    python scripts/collect_evidence.py
输出：
    docs/checks/run-env-missing.log
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "docs" / "checks" / "run-env-missing.log"
FENCE = "`" * 3


def _clean_env(**overrides: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CAL_")}
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(overrides)
    return env


def main() -> int:
    lines: list[str] = ["# 环境变量缺失或非法时的行为（配置只从环境变量读取）", ""]

    cases: list[tuple[str, dict[str, str]]] = [
        ("两个必填都缺", {}),
        ("只缺 CAL_OUTPUT_DIR", {"CAL_DB_URL": "sqlite+pysqlite:///:memory:"}),
        ("只缺 CAL_DB_URL", {"CAL_OUTPUT_DIR": "./artifacts"}),
        (
            "协议不受支持",
            {"CAL_DB_URL": "mysql://user:pw@db:3306/x", "CAL_OUTPUT_DIR": "./artifacts"},
        ),
    ]

    failures = 0
    for title, overrides in cases:
        proc = subprocess.run(
            [sys.executable, "-m", "cal", "scan-thresholds"],
            cwd=str(ROOT),
            env=_clean_env(**overrides),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        lines.append(f"## {title}")
        lines.append(f"命令：python -m cal scan-thresholds；环境变量：{overrides or '{}'}")
        lines.append(f"退出码：{proc.returncode}")
        lines.append("stderr：")
        lines.append('```')
        lines.append((proc.stderr or "").strip() or "(空)")
        lines.append(FENCE)
        lines.append("")
        if proc.returncode != 2:
            failures += 1

    summary = (
        "结论：4 个用例均返回退出码 2（配置错误），实测全部符合。"
        if not failures
        else f"结论：{failures} 个用例退出码不为 2，需修正。"
    )
    lines.append(summary)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {LOG}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())