# clawhunt-2165-threshold-scan

会员空间平台的**生命周期阈值扫描**（cal scan-thresholds）：在给定权重与工作量约束下，
枚举「沉默线 / 活跃线 / 无互动天数」的阈值组合，回测每个组合的流失预警效果，
输出全组合结果 CSV 与满足约束的前 3 个推荐组合。

扫描结果只写入**校准运行记录（pending_review，待复核）**，不改线上阈值、不对外发送、不涉及金额。
仓库内所有数据均为虚构数据，不含任何真实企业或个人信息。

---

## 1. 扫描空间与组合数（AC1 的算式）

题面给的三维取值：

| 维度 | 含义 | 取值 | 个数 |
| --- | --- | --- | --- |
| `silent_max` | 沉默线（健康分上限） | 30, 35, 40, 45, 50, 55 | 6 |
| `active_min` | 活跃线（健康分下限） | 50, 55, 60, 65, 70, 75 | 6 |
| `silent_days` | 无互动天数 | 45, 60, 75, 90 | 4 |

约束：`active_min >= silent_max + 10`。

**这一约束会让不同 `silent_max` 下可用的 `active_min` 个数不同**，所以组合总数不是
`6 x 6 x 4 = 144`。逐项列出下界（= `silent_max + 10`）与可用取值：

| silent_max | 下界 | 可用 active_min | 个数 |
| --- | --- | --- | --- |
| 30 | 40 | 50, 55, 60, 65, 70, 75 | 6 |
| 35 | 45 | 50, 55, 60, 65, 70, 75 | 6 |
| 40 | 50 | 50, 55, 60, 65, 70, 75 | 6 |
| 45 | 55 | 55, 60, 65, 70, 75 | 5 |
| 50 | 60 | 60, 65, 70, 75 | 4 |
| 55 | 65 | 65, 70, 75 | 3 |

六行个数相加得 6 + 6 + 6 + 5 + 4 + 3 = 30，再乘 `silent_days` 的 4 个取值，
**组合总数：120**：

```
4 x (6 + 6 + 6 + 5 + 4 + 3) = 4 x 30 = 120
```

（若忽略 `active_min` 下界约束，会算成 `6 x 6 x 4 = 144`，多出的 24 个是非法组合：
silent_max=45 多 1 个、50 多 2 个、55 多 3 个，合计 6 个 x 4 个 silent_days = 24。）

代码里的唯一来源是 `cal/schema.py` 的 `combo_count_formula()`，README 与测试都对着它断言：

```python
def combo_count_formula() -> dict[str, object]:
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
```

## 2. 每个组合算什么

| 指标 | 口径 |
| --- | --- |
| 预警企业数 `flagged_enterprises` | 评估窗口内至少新开过一次预警的企业数 |
| 查准率 `precision` | 预警企业中确有 90 天流失标签的比例 |
| 查全率 `recall` | 有流失标签的企业中被预警覆盖的比例 |
| F1 `f1` | 查准率与查全率的调和平均 |
| 提前天数中位数 `median_lead_days` | 首次预警日到流失日的中位天数（只统计非负提前量） |
| 人均月预警数 `avg_flags_per_manager_month` | 预警事件总数 ÷ 会员经理人数 ÷ 评估窗口自然月数（3.0） |

预警判定（`cal/scan.py`）：沉默（`health <= silent_max` 且 `days_since_interaction >= silent_days`）
且未活跃（`silent_days` 天内没有任何一天 `health >= active_min`）且会籍 90 天内到期；
预警保持到企业回到 `active_min` 以上（双阈值迟滞），解除后再次进入记为一次新事件。

**不可行标记（AC2）**：`avg_flags_per_manager_month > 8` 的组合 `feasible=false`，
`infeasible_reason` 写明超限值；推荐只在 `feasible=true` 的组合里取前 3（F1 → 查全率 → 提前天数 → 预警量）。

**可复现性口径**：同种子两次运行，120 行结果在数值保留 4 位小数后逐行相等；随机数生成器与
浮点表示本身不承诺 CSV 字节级相同，结果可比性以数值为准。

### 结果 CSV 的 18 列（顺序取自 `cal/scan.py:33-52` 的 `CSV_COLUMNS`）

```
silent_days, silent_max, active_min, is_production, flagged_enterprises, true_positive,
false_positive, false_negative, precision, recall, f1, median_lead_days, lead_samples,
negative_lead, alert_episodes, avg_flags_per_manager_month, feasible, infeasible_reason
```

| # | 列名 | 含义 |
| --- | --- | --- |
| 1 | `silent_days` | 无互动天数阈值（45/60/75/90） |
| 2 | `silent_max` | 健康分沉默线（30–55） |
| 3 | `active_min` | 健康分活跃线（50–75） |
| 4 | `is_production` | 是否为生产对照行（true/false） |
| 5 | `flagged_enterprises` | 窗口内至少新开过一次预警的企业数 |
| 6 | `true_positive` | 被预警且有流失标签的企业数 |
| 7 | `false_positive` | 被预警但无流失标签的企业数 |
| 8 | `false_negative` | 有流失标签但未被预警的企业数 |
| 9 | `precision` | 查准率 = TP /(TP+FP)，保留 6 位小数 |
| 10 | `recall` | 查全率 = TP /(TP+FN)，保留 6 位小数 |
| 11 | `f1` | 查准率与查全率的调和平均，保留 6 位小数 |
| 12 | `median_lead_days` | 首次预警日到流失日的中位天数（仅非负提前量），保留 2 位小数 |
| 13 | `lead_samples` | 参与提前天数统计的样本数 |
| 14 | `negative_lead` | 流失日早于首次预警的事后预警样本数（不计入中位数） |
| 15 | `alert_episodes` | 窗口内新进入预警的事件总数（双阈值迟滞，解除后重进记新事件） |
| 16 | `avg_flags_per_manager_month` | 人均月预警数 = 事件数 ÷ 经理数 ÷ 窗口月数，保留 3 位小数 |
| 17 | `feasible` | 是否可行（人均月预警数 ≤ 8 为 true） |
| 18 | `infeasible_reason` | 不可行原因，写明超限值；可行行为空串 |

CSV 文件共 121 行：1 行表头 + 120 行数据（120 个枚举组合，其中恰好 1 行的 `is_production=true`）。

## 3. 生产对照行的语义对齐（AC3）

题面写「当前生产阈值组合（60、40、60 天）」，但三个数字要落到三个字段上，顺序不明确。本仓库按语义对齐为：

| 题面数字 | 字段 | 理由 |
| --- | --- | --- |
| 60 | `silent_days` | 「60 天无互动」是沉默的判定天数，量纲为天 |
| 40 | `silent_max` | 健康分取值区间 0~100，40 落在沉默线取值域 30–55 内 |
| 60 | `active_min` | 活跃线取值域 50–75，60 在内且满足 `active_min >= silent_max + 10` |

即 `PRODUCTION_COMBO = ThresholdCombo(silent_days=60, silent_max=40, active_min=60)`，
结果表里以 `is_production=true` 单独标出一行，`production_row()` 可取回。

**它与枚举网格的关系**：这一行是**题面指定的对照行**，不是「被扫描出来的候选」。`active_min >= silent_max + 10`
只是枚举候选组合时的网格约束；对照行按题面直接注入结果表，不因为该约束被排除。事实上它也满足该约束
（`60 >= 40 + 10`，60 ≥ 50 成立），且三个字段都在取值域内，所以它同样出现在 `enumerate_combos()` 的
120 个组合里（`tests/test_combo_enumeration.py::test_production_combo_is_in_scan_space` 断言了这点），
CSV 中它只是被额外标记 `is_production=true`，不额外增加行数——`120 组枚举 + 其中 1 行标记为生产对照 = 120 行数据`。
**须知边界**：当前实现里对照行本身是枚举成员之一；若将来题面给的生产组合落在网格之外（例如不满足
`active_min >= silent_max + 10`），需要新增一条「单独构造并计算对照行、跳过网格校验」的注入路径，
本仓库尚未实现该路径。

## 4. 目录

```
cal/            scan-thresholds 实现（schema / data / scan / report / cli / config / db / models）
tests/          pytest 用例（AC1 / AC2 / AC3 全覆盖）
artifacts/      样例结果 CSV 与推荐说明（本仓库自带一次真实运行产物）
docs/checks/    AC 逐条检查记录与实跑日志
scripts/        一键取证脚本
```

## 5. 运行前提

- Python 3.11+（开发实测 3.11.9）
- 依赖见 `requirements.txt`（SQLAlchemy 2.0、pytest）；PostgreSQL 加验另见 `requirements-pg.txt`
- 两个依赖文件都是**纯 ASCII**（只用英文注释），因为部分 Windows 环境下 pip 按系统首选编码解码依赖文件，文件里出现非 ASCII 字节会直接报 `UnicodeDecodeError`；编辑时不要用记事本另存为其它编码
- 默认路径为 SQLite 内存库，**完全离线**，不需要任何外部服务；可选 PostgreSQL 16 加验
- 配置**全部来自环境变量**，见 `.env.example`：缺失 `CAL_DB_URL` 或 `CAL_OUTPUT_DIR` 时命令直接报错退出（退出码 2），代码内没有任何口令字面量与口令回退

## 6. 运行与验证

```bash
python -m venv .venv && . .venv/Scripts/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 1) 只跑扫描（空库会自动灌虚构数据）
export CAL_DB_URL="sqlite+pysqlite:///:memory:"
export CAL_OUTPUT_DIR="./artifacts"
python -m cal scan-thresholds
# 输出 JSON：combos=120、feasible 数、CSV/说明路径、run_id、run_status=pending_review

# 2) 单独重建虚构数据（先清空再重建，按 seed 得到同一份数据）
python -m cal seed

# 3) 单元测试
python -m pytest -q
```

依赖安装实测（全新 venv、首装）见 `docs/checks/run-install.log`。

可选 PostgreSQL 16 加验（本机常驻隧道或直连均可）：

```bash
pip install -r requirements-pg.txt
export CAL_DB_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<db>"
python -m cal scan-thresholds
```

## 7. 不做的事

- 不写 `live_threshold_policy`（线上阈值表），命令对该表只读；
- 不发送邮件 / IM / webhook，不产生对外副作用；
- 不做金额相关计算。

详细交付说明见平台交付正文；逐条验收证据见 `docs/checks/ac-states.log`。
