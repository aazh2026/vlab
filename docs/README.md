# vlab 文档索引

> 这份索引存在的原因很直接：项目跑到第二年，文档堆到了 30 万字节以上，
> 新人不知道从哪读，老读者不知道哪份是当前有效的。
>
> [第二轮外部静态审查](REVIEW_ROUND2.md)第九节提了一条建议：
> 「区分面向新用户的产品介绍、面向开发者的计算规范，以及面向审查者的历史缺陷记录。」
> 这份索引就是按这三类读者把现有文档重新归位。

## 按读者分三条路

### 我想知道这个项目能做什么、结论怎么来的

| 文档 | 是什么 |
|---|---|
| [../README.md](../README.md) | 项目介绍、怎么跑、当前对外结论 |
| [../README.en.md](../README.en.md) | 同上（英文） |
| [prd/V1_PRD.md](prd/V1_PRD.md) | V1.0「个人财富账本」的产品需求 |
| [GROWTH.md](GROWTH.md) | 项目历程与当前状态（数值由脚本现算） |

### 我要改代码 / 判断某个数字是怎么算的

| 文档 | 是什么 |
|---|---|
| [INVARIANTS.md](INVARIANTS.md) | 八条系统不变量 + 每条现在由哪个测试盯着、还差什么 |
| [architecture/SYSTEM_ARCHITECTURE.md](architecture/SYSTEM_ARCHITECTURE.md) | 五层结构、模块边界、依赖方向 |
| [architecture/MODULE_BOUNDARIES.md](architecture/MODULE_BOUNDARIES.md) | 模块职责与不许混在一起的三组东西 |
| [domain/DOMAIN_MODEL.md](domain/DOMAIN_MODEL.md) | 13 个领域对象与 R1–R14 不变量 |
| [methodology/NET_WORTH_CALCULATION.md](methodology/NET_WORTH_CALCULATION.md) | 净资产怎么算（主公式、估值优先级、缺失语义） |
| [methodology/FX_CONVERSION.md](methodology/FX_CONVERSION.md) | 汇率换算口径 |
| [methodology/DATA_QUALITY.md](methodology/DATA_QUALITY.md) | 数据质量的两道闸与 11 个质量维度 |
| [database/SQLITE_SCHEMA.md](database/SQLITE_SCHEMA.md) | 20 张表的 DDL |
| [database/ER_DIAGRAM.md](database/ER_DIAGRAM.md) | 实体关系图 |

### 我在审这个项目 / 想看它以前的错

| 文档 | 是什么 |
|---|---|
| [REVIEW_RESPONSE.md](REVIEW_RESPONSE.md) | 对外部审查的逐条回应（第一轮 + 七轮自查 + 第二轮） |
| [REVIEW_ROUND2.md](REVIEW_ROUND2.md) | 第二轮外部审查**原文**，逐字保存 |
| [architecture/CODEBASE_ASSESSMENT.md](architecture/CODEBASE_ASSESSMENT.md) | Phase 0 代码级盘点（历史快照，不是当前状态） |

## 三条规则

**1. 「当前状态」只有一个地方说了算。**
`docs/GROWTH.md` 的当前状态块由 `scripts/status_snapshot.py` 现算；
README 里的回测数字由 `scripts/sync_readme.py` 现算。
文档正文里**不手抄计数**，所以测试数变了不用满仓库改。

**2. 历史记录要标成历史记录。**
`CODEBASE_ASSESSMENT.md` 记的是盘点当时（`0ac2f1b`）的样子，
`REVIEW_RESPONSE.md` 记的是修过什么。两者都不是现状的描述，
现状看上面第一类和第二类。

**3. 决策有编号。**
`decisions/ADR-00N-*.md` 是不可逆决策的理由与后果。
改主意要新开一篇 ADR，不要改旧的那篇。

## ADR 清单

| 编号 | 标题 | 状态 |
|---|---|---|
| [ADR-001](decisions/ADR-001-local-first.md) | Local-first，不做多用户云同步 | 已接受 |
| [ADR-002](decisions/ADR-002-sqlite.md) | 持久化迁到 SQLite | 已接受（Phase 2 已落地） |
| [ADR-003](decisions/ADR-003-money-precision.md) | 金额用 Decimal，不用浮点 | 已接受（Phase 1 已落地） |
| [ADR-004](decisions/ADR-004-historical-valuations.md) | 历史估值怎么记 | 已接受 |
| [ADR-005](decisions/ADR-005-keep-investment-engine.md) | 保留现有回测引擎，不重写 | 已接受 |
| [ADR-006](decisions/ADR-006-market-data-safeguards.md) | 行情数据三道闸（短历史不覆盖 + 原子写 + 行级 provenance） | 已接受（**尚未实现**，Phase 4） |
| [ADR-007](decisions/ADR-007-localhost-default.md) | 默认绑 127.0.0.1 | 已接受（Phase 6 落地） |

## 还没写的文档

第二轮审查建议、但现在还没有的：

- `COMPUTATION_SPEC.md` —— 计算规范。目前散在 `methodology/` 三篇里，
  内容够，但没合成一份「照着它就能实现」的规范。
- `DATA_CONTRACT.md` —— 数据契约。目前散在 `ADR-006` 与 `DATA_QUALITY.md` 里。

这两份等 Phase 4 把行情管道改成行级入库时一起写，
那时候才有真东西可写。
