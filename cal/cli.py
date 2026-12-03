"""命令行入口：`cal scan-thresholds`（另有 `cal seed` 与 `cal version`）。

所有配置都来自环境变量，缺失即报错并以非零退出码终止：
    CAL_DB_URL       必填，如 sqlite+pysqlite:///:memory: 或 postgresql+psycopg://...
    CAL_OUTPUT_DIR   必填，CSV 与推荐说明的输出目录
    CAL_SEED         可选，缺省 20260301
    CAL_WORKLOAD_LIMIT 可选，缺省 8（人均每月预警数上限）
    CAL_WINDOW_DAYS  可选，缺省 90（会籍到期预警窗口）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cal import __version__
from cal.config import ConfigError, Settings, load_settings
from cal.data import seed_database
from cal.db import create_db_engine, create_schema
from cal.models import Enterprise
from cal.report import live_policy_snapshot, record_run, render_recommendations, write_text
from cal.scan import assert_combo_count, run_scan, write_csv
from cal.schema import combo_count_formula, enumerate_combos

EXIT_CONFIG = 2
EXIT_FAILED = 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cal", description="生命周期阈值扫描工具（虚构数据）")
    parser.add_argument("--version", action="version", version=f"cal {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan-thresholds", help="扫描生命周期阈值组合并评估流失预警效果")
    scan.add_argument("--csv-name", default="threshold_scan.csv", help="结果 CSV 文件名")
    scan.add_argument(
        "--report-name", default="recommendations.md", help="推荐说明文件名"
    )
    scan.add_argument("--top-n", type=int, default=3, help="推荐组合数量，缺省 3")
    scan.add_argument(
        "--no-record", action="store_true", help="只输出文件，不写校准运行记录（排障用）"
    )

    seed = sub.add_parser("seed", help="重建虚构数据集（先清空再重建，按 seed 复现同一份数据）")
    seed.add_argument("--seed", type=int, default=None, help="随机种子，缺省取环境变量")
    return parser


def _cmd_seed(settings: Settings, seed_override: int | None) -> int:
    engine = create_db_engine(settings.db_url)
    create_schema(engine)
    from sqlalchemy.orm import Session

    with Session(engine) as session:
        stats = seed_database(session, seed=seed_override or settings.seed)
        session.commit()
    engine.dispose()
    print(
        json.dumps(
            {
                "command": "seed",
                "managers": stats.managers,
                "enterprises": stats.enterprises,
                "snapshots": stats.snapshots,
                "churned": stats.churned,
                "days": stats.days,
            },
            ensure_ascii=False,
        )
    )
    return 0


def _cmd_scan(settings: Settings, args: argparse.Namespace) -> int:
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    engine = create_db_engine(settings.db_url)
    create_schema(engine)
    try:
        with Session(engine) as session:
            # 空库自动灌虚构数据，保证命令在干净库上一次性跑通
            seeded = False
            if session.scalar(select(func.count()).select_from(Enterprise)) == 0:
                seed_database(session, seed=settings.seed)
                session.flush()
                seeded = True

            results, recommendations = run_scan(
                session, workload_limit=settings.workload_limit, top_n=args.top_n
            )
            total = assert_combo_count(results)

            csv_path = write_csv(results, settings.output_dir / args.csv_name)

            run = None
            if not args.no_record:
                run = record_run(
                    session,
                    results,
                    recommendations,
                    seed=settings.seed,
                    workload_limit=settings.workload_limit,
                )
            live = live_policy_snapshot(session)
            report_path = write_text(
                settings.output_dir / args.report_name,
                render_recommendations(
                    results,
                    recommendations,
                    run,
                    seed=settings.seed,
                    workload_limit=settings.workload_limit,
                    live_policy=live,
                ),
            )

            session.commit()
            # 在会话内取出标量，避免 Session 关闭后触发懒加载
            run_id = run.id if run is not None else None
            run_status = run.status if run is not None else "not_recorded"

        feasible = sum(1 for r in results if r.feasible)
        print(
            json.dumps(
                {
                    "command": "scan-thresholds",
                    "db": settings.safe_db_url,
                    "combos": total,
                    "formula": combo_count_formula()["formula"],
                    "feasible": feasible,
                    "csv": str(csv_path),
                    "report": str(report_path),
                    "run_id": run_id,
                    "run_status": run_status,
                    "recommendations": [
                        {
                            "rank": i,
                            "silent_days": r.combo.silent_days,
                            "silent_max": r.combo.silent_max,
                            "active_min": r.combo.active_min,
                            "f1": round(r.f1, 4),
                            "recall": round(r.recall, 4),
                            "precision": round(r.precision, 4),
                            "avg_flags_per_manager_month": round(
                                r.avg_flags_per_manager_month, 3
                            ),
                        }
                        for i, r in enumerate(recommendations, start=1)
                    ],
                    "seeded": seeded,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        engine.dispose()


def _force_utf8_stdio() -> None:
    """Windows 控制台默认 GBK，统一改成 UTF-8，避免中文日志乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):  # pragma: no cover - 极端环境兜底
                pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"[cal] 配置错误：{exc}", file=sys.stderr)
        return EXIT_CONFIG

    try:
        if args.command == "seed":
            return _cmd_seed(settings, args.seed)
        if args.command == "scan-thresholds":
            return _cmd_scan(settings, args)
        parser.error(f"未知命令：{args.command}")
        return EXIT_FAILED
    except ConfigError as exc:
        print(f"[cal] 配置错误：{exc}", file=sys.stderr)
        return EXIT_CONFIG
    except Exception as exc:  # noqa: BLE001 - CLI 顶层兜底，保证退出码非零
        print(f"[cal] 执行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
