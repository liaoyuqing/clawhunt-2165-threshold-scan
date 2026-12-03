"""生成 docs/checks 下的证据日志，全部写成 UTF-8 无 BOM 且 LF 换行。

用法（仓库根目录）：
    python scripts/collect_evidence.py           # 数据重建 + 扫描 + pytest
    python scripts/collect_evidence.py --install # 另外在全新 venv 里实测 pip install
输出：
    docs/checks/run-seed.log
    docs/checks/run-scan.log
    docs/checks/run-pytest.log
    docs/checks/run-install.log（--install）
说明：日志一律 write_text(encoding="utf-8", newline="\n")，避免 Windows 默认编码
（PowerShell 重定向在本机是 UTF-16LE）写出评审读不了的二进制日志。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / "docs" / "checks"
FENCE = "`" * 3
BOM_LE = b"\xff\xfe"
BOM_BE = b"\xfe\xff"


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CAL_")}
    env.update({
        "CAL_DB_URL": "sqlite+pysqlite:///:memory:",
        "CAL_OUTPUT_DIR": str(ROOT / "artifacts"),
        "CAL_SEED": "20260301",
        "PYTHONPATH": str(ROOT),
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def _run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=str(ROOT),
        env=env or _env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )


def _write(name: str, title: str, blocks: list[tuple[str, subprocess.CompletedProcess[str]]]) -> Path:
    lines = [f"# {title}", ""]
    for cmd_text, proc in blocks:
        lines.append(f"## {cmd_text}")
        lines.append(f"exit={proc.returncode}")
        lines.append(FENCE)
        lines.append((proc.stdout or "").strip() or "(空)")
        lines.append(FENCE)
        if (proc.stderr or "").strip():
            lines.append("stderr:")
            lines.append(FENCE)
            lines.append(proc.stderr.strip())
            lines.append(FENCE)
        lines.append("")
    path = CHECKS / name
    CHECKS.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def _install_check() -> int:
    """在全新 venv 里按 requirements.txt 安装，验证纯 ASCII 依赖清单可用。"""
    tmp = Path(tempfile.mkdtemp(prefix="cal-venv-"))
    venv_dir = tmp / "venv"
    try:
        made = _run([sys.executable, "-m", "venv", str(venv_dir)])
        py = venv_dir / ("Scripts" if os.name == "nt" else "bin") / (
            "python.exe" if os.name == "nt" else "python"
        )
        pip = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt"]
        installed = _run(pip)
        frozen = _run([str(py), "-m", "pip", "freeze"])
        plain = _run([str(py), "-c", "from cal.schema import enumerate_combos; print(len(enumerate_combos()))"])
        lines = [
            "# 全新 venv 安装实测（验证 requirements.txt 为纯 ASCII 时 pip 可正常解码）",
            "",
            "## python -m venv <临时目录>",
            f"exit={made.returncode}",
            FENCE,
            ((made.stdout or "") + (made.stderr or "")).strip() or "(空)",
            FENCE,
            "",
            "## python -m pip install -r requirements.txt（全新 venv，首装）",
            f"exit={installed.returncode}",
            FENCE,
            (installed.stdout or "").strip() or "(空)",
            FENCE,
        ]
        if (installed.stderr or "").strip():
            lines += ["stderr:", FENCE, installed.stderr.strip(), FENCE]
        lines += [
            "",
            "## python -m pip freeze（安装后核对实际版本）",
            f"exit={frozen.returncode}",
            FENCE,
            (frozen.stdout or "").strip() or "(空)",
            FENCE,
            "",
            "## python -c 验证依赖可导入（combos 总数）",
            f"exit={plain.returncode}",
            FENCE,
            ((plain.stdout or "").strip() or "(空)") + (("\n" + plain.stderr.strip()) if plain.stderr.strip() else ""),
            FENCE,
            "",
        ]
        ok = made.returncode == 0 and installed.returncode == 0 and plain.returncode == 0
        lines.append("结论：" + ("全新 venv 安装与导入均成功。" if ok else "安装或导入失败，见上方退出码。"))
        (CHECKS / "run-install.log").write_text(
            "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
        )
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str]) -> int:
    want_install = "--install" in argv
    seed = _run([sys.executable, "-m", "cal", "seed"])
    _write("run-seed.log", "虚构数据重建（seed=20260301）", [("python -m cal seed", seed)])

    scan = _run([sys.executable, "-m", "cal", "scan-thresholds"])
    _write(
        "run-scan.log",
        "阈值扫描实跑（SQLite 内存库，120 组合）",
        [("python -m cal scan-thresholds", scan)],
    )

    pytest_proc = _run([sys.executable, "-m", "pytest", "-v"])
    _write("run-pytest.log", "单元测试（pytest -v，覆盖 AC1/AC2/AC3）", [("python -m pytest -v", pytest_proc)])

    rc = 0 if seed.returncode == 0 and scan.returncode == 0 and pytest_proc.returncode == 0 else 1
    if want_install:
        rc = rc or _install_check()

    for name in ("run-seed.log", "run-scan.log", "run-pytest.log", "run-install.log"):
        path = CHECKS / name
        if path.exists():
            head = path.read_bytes()[:2]
            clean = head != BOM_LE and head != BOM_BE
            print(f"{name}: utf8_no_bom={clean}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))