# ADR-002：持久化用 SQLite，单文件本地数据库

- 状态：已接受（V1.0 设计基线）
- 日期：2026-11-30
- 相关：[SQLite Schema](../database/SQLITE_SCHEMA.md)、[ADR-001](ADR-001-local-first.md)

## 背景

现状（实测）：**整个仓库没有任何 SQLite 代码**。持久化只有两种：

1. 行情缓存 `data/<symbol>.json`（21 个）+ `data/fx_usdcny.json` + `data/fx_usdcny_meta.json`，共 23 个文件 8.5 MB。
2. 产物 `docs/report.json`、`docs/data.js`、`docs/market.js`。

所有写入都是 `open(path, "w")` 直写，**没有原子替换、没有事务**。

V1.0 需要的关系型数据：账户、资产、持仓、交易、负债、估值、快照、导入批次、审计。
这些数据有外键、有历史、有事务边界，用平文件表达会立刻遇到一致性问题。

## 决策

1. 引入 **SQLite**（Python 标准库 `sqlite3`），单文件数据库 `vlab.db`。
2. **每次创建连接都执行 `PRAGMA foreign_keys = ON`**（写在连接工厂里，不在初始化脚本里）。
3. 开启 **WAL** 模式，`busy_timeout = 5000`。
4. **金额用 TEXT 十进制字符串存储**，Python 侧 `Decimal` 解析；**禁止 REAL 存金额**。
5. 用 `schema_migrations` 表 + 顺序迁移脚本；**迁移必须幂等**。
6. 事务边界在 **Application Service**，不在 Repository。
7. 行情缓存最终也进库（`market_quotes` 表），但**保留 JSON 导出兼容**，迁移期旧 JSON 仍是只读来源。

> **用户 2026-11-30 拍板**：行情缓存**确定迁到 SQLite**，`market_quotes` 表成为权威源，
> `data/*.json` 降级为**只读导出**（供老脚本与人工查看）。
> 迁移在 Phase 4 收口，一次性导入现有 23 个 JSON 文件（8.5 MB），
> `provenance='actual'`、`source_id` 指向各供应商。

## 理由

- **零依赖**：`sqlite3` 是标准库，不违反 ADR-001 的零第三方依赖承诺（CI 有专门 job 守）。
- **单机单人**：SQLite 的并发模型对"一个人 + 一个本地服务"完全够用；不需要 Postgres。
- **事务**：导入（staging → 正式表）与交易写入（交易 + 持仓投影 + 现金流 + 审计）必须原子，
  这正是平文件做不到的。
- **外键**：资产与账户必须同属一个 household（复合外键），平文件无法保证。
- **可备份**：单文件 → 备份/恢复/迁移都简单。
- **行级元数据**：`market_quotes` 每行可带 `provider / retrieved_at / provenance / quality_status`，
  这是平文件方案做不到的（现状：行情行**完全没有**来源信息）。

## 后果

### 正面

- 一致性由数据库保证，不再靠应用层自觉。
- 备份 = 复制一个文件。
- 可以写 SQL 做资产配置、流动性、变化归因等分析查询。

### 负面

- **二进制文件进 git 不合适**：`vlab.db` 必须 `.gitignore`（和 `data/` 一样），只有 schema 迁移脚本入库。
- **迁移脚本成为新的"代码"**：写错会导致用户库打不开 → 必须有"全新库"和"上一版库"两条迁移测试。
- **并发写受限**：WAL 下单写者没问题，但多进程同时写会 `database is locked` → 超时 + 明确报错，不静默重试。
- **Decimal 存 TEXT 带来排序/聚合问题**：SQL 里 `ORDER BY amount` 是字典序 → 金额排序必须在应用层做，
  或存一个额外的数值列仅供排序（需在 schema 里显式声明，不能隐式）。

## 被否决的方案

| 方案 | 否决理由 |
|---|---|
| 继续用 JSON 文件 | 无法表达外键、事务与历史；一致性只能靠约定 |
| 引入 SQLAlchemy | 第三方依赖；且会模糊 Domain 不碰 SQL 的边界 |
| DuckDB / pandas | 分析型，不是事务型；且引入依赖 |
| Postgres（本地或托管） | 运维成本与 ADR-001 的本地优先冲突 |
| 保留 JSON 但加索引文件 | 半吊子：既没有事务，又多一份要同步的元数据 |

## 与现状的衔接

1. Phase 2 先建库与 Repository，**不动现有 `data/*.json`**。
2. Phase 4 把 `datasource.py` 的 sink 从"写 JSON"改为"写 `market_quotes`"，
   同时保留 JSON 导出（老用户与既有脚本仍能读）。
3. 迁移脚本一次性把现有 JSON 导入 `market_quotes`，`provenance='actual'`、`source_id` 指向各供应商。
4. 导入时**短历史不覆盖长历史**（见 [ADR-006](ADR-006-market-data-safeguards.md)）。

## 落地记录（Phase 2 已实现）

| 决策 | 落地位置 | 状态 |
|---|---|---|
| 每次连接开外键 | `src/vlab/infrastructure/database/connection.py` 的 `connect()` | ✅ 每次连接都执行 `PRAGMA foreign_keys = ON`（有专门测试断言） |
| WAL + busy_timeout | 同上 | ✅ `journal_mode=WAL`、`busy_timeout=5000`、`synchronous=NORMAL` |
| 金额存 TEXT | `repositories/base.py` 的 `decimal_to_text()` / `decimal_from_text()` | ✅ 定点十进制字符串，**不写科学计数法** |
| 顺序迁移 + 幂等 | `database/migrations.py` | ✅ 2 个迁移（20 表 schema + 7 个默认资产分类），可重复执行 |
| 事务边界在 Application Service | `Database.transaction()` 上下文管理器 | ✅ 最外层 `BEGIN IMMEDIATE`，嵌套退化成 `SAVEPOINT` |
| 备份用 SQLite backup API | `src/vlab/infrastructure/backup.py` | ✅ `Connection.backup()`；恢复前留 `.pre-restore` 旁挂文件 |

**Phase 2 顺手改掉的两件设计稿里的事**（都写进了
[`../database/SQLITE_SCHEMA.md`](../database/SQLITE_SCHEMA.md) §0.7 与 §4）：

- **质量状态词表统一成 `OK / STALE / SUSPECT / QUARANTINED`**，
  作废设计稿初版的 `FRESH / MANUAL_OK` —— `MANUAL_OK` 是估值方式不是质量，
  `FRESH` 与 `STALE` 在同一维度上重名，而缺少 `QUARANTINED` 就没法表达
  "已隔离但保留"。
- **`assets.category_id` 可空** —— 强制先归类才能录入，等于让人干脆不录。

> `data/*.json` 的行情导入仍在 **Phase 4**：那时 `datasource.py` 的 sink 才改成
> `market_quotes`，现在 JSON 仍是唯一的行情来源，**没有被改动**。
