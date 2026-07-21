---
name: code-doc-cleanup
description: "在多 agent / vibe coding 协作中做\"过程上下文精简压缩\"：把 AI 反复生成的文档与脚本分拣为 KEEP（精华/真实文档）、DISTILL（有价值但冗长的过程文档，先蒸馏压缩再清理）、PURGE（纯噪音/临时产物，移回收站）。适用于多个 agent（产品经理/项目经理/UX官/代码执行者/总规划/审查者）协作产出大量 handoff、round/iteration 报告、validation 报告、草稿、tmp 目录、一次性脚本的场景。This skill should be used when the user asks to \"清理/精简 AI 生成的过程文档\"、\"压缩多 agent 协作上下文\"、\"整理迭代产生的临时文件与草稿\"、\"distill 过程产物\"。默认仅扫描、按角色与三态展示、经确认后才回收，绝不自动永久删除；DISTILL 项必须先产出蒸馏文档再清理。"
---

# 代码与文档清理 · 过程上下文精简压缩（Code Doc Cleanup v2）

## 用途
多 agent 协作（产品经理、项目经理、UX 官、代码执行者、总规划、审查者等）在 vibe coding 中会持续产出文档与脚本。其中既有可沉淀的**精华**（canonical 设计、契约、决策），也有大量**过程噪音**（handoff、round/iteration 报告、validation 报告、草稿、tmp 目录、一次性脚本）。本 skill 的核心不是"删除"，而是**过程上下文的精简与压缩**：分拣、保留精华、把冗长过程文档蒸馏成一份精简上下文，再清理纯噪音。

## 何时使用
- 用户要求清理/精简 AI 生成的过程文档与脚本。
- 多 agent 协作或多次版本迭代后，工作区出现大量 `handoff-*`、`*round*`、`*validation*`、`*review*`、`*draft*`、`tmp*` 目录、`run_/fix_/patch_*` 脚本。
- 用户希望"压缩/瘦身"协作上下文，同时保留精华。
- 关键词触发：清理过程文档、精简上下文、蒸馏过程产物、distill。

## 核心安全原则（务必遵守）
1. **默认只扫描，不删除。** 任何移动都需显式 `--apply*` 且经用户确认。
2. **删除 = 移动到回收站。** 只 `shutil.move` 到 `<root>/.cleanup_trash/<时间戳>/` 并写 `manifest.json`，可恢复，不永久删除。
3. **DISTILL 先于 PURGE。** DISTILL 项必须先由 agent 产出蒸馏文档（见第 4 步），确认后才 `--apply-distill`；绝不允许先把原文删了再补文档。
4. **保护敏感区与精华。** `.git`、`.workbuddy`、`.claude`、`.artifacts`、`venv`、`node_modules`、真实源树（`backend-api/`、`frontend-miniapp/`、`src/` 等）、配置/锁定文件、图片/数据库/密钥一律不碰；`worklog.md`/`progress.md`/真实设计文档永不标记。
详见 `references/safety.md` 与 `references/heuristics.md`。

## 三态处置模型
| 处置 | 含义 | 典型命中 | 动作 |
|------|------|----------|------|
| **KEEP** | 精华/真实文档 | 设计文档、契约、进行中日志 | 不处理（仅 `--all` 时展示） |
| **DISTILL** | 有价值但冗长 | handoff、dev-loop、validation、smoke-test、preflight、promptpilot、batch、review、一次性脚本 | 先蒸馏压缩，确认后移回收站 |
| **PURGE** | 纯噪音/临时产物 | `tmp*` 目录、`*_tmp`/`*_bak`、临时结果 json | 确认后直接移回收站 |

每个命中项还带**角色标签**（疑似作者 agent）：协作交接 / 总规划·PMO / UX官 / 产品经理 / 代码执行者 / 审查者·QA / 总架构，帮助按团队分工判断保留粒度。

## 工作流
### 第 1 步：确认范围
确定扫描根目录（默认当前工作目录）。模糊或位于个人目录时先与用户确认，并适用更严格的个人文件规则（逐文件确认、优先系统回收站）。

### 第 2 步：扫描（dry-run）
```bash
python scripts/scan_artifacts.py <工作区根目录>
python scripts/scan_artifacts.py <工作区根目录> --all   # 同时展示 KEEP 候选
```
- 按 PURGE / DISTILL 分组列出，每项含体积、修改时间、角色标签、命中理由。
- 完整 JSON manifest 写入系统临时目录。

### 第 3 步：呈现并确认
把清单转述给用户：各态数量、预估体积、角色分布。说明：
- PURGE = 可直接回收的噪音。
- DISTILL = 含精华、需先蒸馏（第 4 步）的冗长过程文档。
- **在用户明确确认前，绝不执行任何 `--apply*`。**

### 第 4 步：蒸馏（DISTILL 项，增量分片、单文档有界）
仅对 DISTILL 项执行，且是 agent 的主动内容动作。**绝不一次性读全部文档**（会撑爆上下文、且不可持续）。采用"分片 + 清单驱动 + 单文档原子处理"体系：

1. 先跑 `python scripts/scan_artifacts.py <根> --distill-status`，得到 **delta**（待蒸 / 已变需重蒸），只处理这些，不重读全量。
2. **逐篇处理**：每轮只读**一篇**源文档 + 它要 patch 的那**一片** shard（上下文上界 = 1 篇源 + 1 片，与规模无关）。shard 分片：`CONTRACTS.md`(契约/接口/schema)、`DECISIONS.md`(决策+理由)、`RISKS.md`(风险/bug/TODO)、`CONCLUSIONS.md`(结论+指标)、`OPEN.md`(⚠️冲突+🔶待复核)。
3. 对每篇源过蒸馏阶梯（见下），把信号 **patch** 进对应分片，每条条目带 `来源: <相对路径>` 标签，便于日后按源增删修补。然后 `python scripts/scan_artifacts.py <根> --distill-record <该文档>` 登记。
4. 判不出哪一级的单元 → 🔶 待复核，保留原文+位置进 `OPEN.md`，交用户裁决（见"二次复核"）。
5. 全部 delta 处理完、并交用户确认（冲突/待复核项已处置）后，清理原文：`python scripts/scan_artifacts.py <根> --apply-distill`（脚本自动从清单移除登记）。

**蒸馏阶梯（对每个内容单元，止步于第一条成立的台阶）：**
```
1. 与当前代码/AGENTS 事实冲突？   → 保留为 ⚠️ 冲突项，标记复核（绝不静默调和）
2. 生效中的契约/接口/schema/API？ → 原文保留，标注来源
3. 决策 + 理由（尤其被否决的方案）？ → 保留，每条一行
4. 未闭合的风险 / 已知 bug / TODO？ → 保留为开放项
5. 已验证结论 / 可溯源的数值指标？ → 保留，附来源路径
6. 已被更晚的文档/决策取代？        → 丢弃，仅留一句"被 X 取代"
7. 过程叙事/重复论证/自我表扬/复述提示词？ → 丢弃
8. 判不出属于哪一级？               → 🔶 标 [待复核]，保留原文+位置，上交用户
```

**永不下刀的硬边界**（无论多冗长都保留）：生效契约/接口/schema、关键决策及其理由（尤其否决理由）、未闭合风险/bug/TODO、结论所依赖的数据来源与可复现路径、合规/隐私/安全结论、任何文档与代码冲突的记录。

**二次复核（拿不准 → 只给证据，交用户裁决）**：命中以下任一即进复核、不自行处置——① 多文档结论冲突；② 有数值/结论但溯源失败；③ 无法判断是否被后续取代；④ 来自审查者·QA/总架构的高影响结论；⑤ 蒸馏会造成不可逆信息损失。复核时**不判断、不归类、不评论**，只输出 `文件路径 + 行号/小节 + 原始文本`，成对列出，交用户下结论；**裁决前相关原文不清理**。

完整体系（分片/清单/单文档/增删修补）、阶梯、硬边界、复核触发、产出模板与走查示例见 `references/distillation.md`。

### 第 5 步：回收 PURGE（经确认后）
```bash
python scripts/scan_artifacts.py <根> --apply          # 仅 PURGE
python scripts/scan_artifacts.py <根> --apply-all      # PURGE + DISTILL 一起
```
- 命中项移动到 `<根>/.cleanup_trash/<时间戳>/`，写 `manifest.json`。
- 告知回收站位置，便于反悔恢复。

### 第 6 步：（可选）.gitignore 集成
借鉴 slop-stop 思路，避免把回收站/临时产物误提交：
```bash
python scripts/scan_artifacts.py <根> --gitignore
```
向 `<根>/.gitignore` 追加 `.cleanup_trash/` 与（注释态的）常见临时目录/副本文档忽略段。已存在则跳过。此步修改 `.gitignore`，需用户知晓。

### 第 7 步：永久删除（可选，需再次确认）
用户核验无误后，手动删除对应 `.cleanup_trash/<时间戳>/` 目录做永久清理；或明确要求下清空。不在上述步骤自动发生。

## 资源
- `scripts/scan_artifacts.py`：扫描与回收执行脚本（argparse：`root`、`--all`、`--apply`、`--apply-distill`、`--apply-all`、`--gitignore`、`--manifest`、`--json`）。
- `references/distillation.md`：**蒸馏判定核心**——阶梯、硬边界、二次复核触发与动作、产出模板、走查示例。
- `references/safety.md`：安全契约、排除清单、agent 行为规范（含蒸馏约束）。
- `references/heuristics.md`：三态判定规则、角色映射、PhotoCoach 实测对照、规则微调方法。

## 微调
规则集中在 `scripts/scan_artifacts.py` 常量：`PROCESS_DOC_MARKERS`、`ROLE_PATTERNS`、`EXCLUDED_DIR_NAMES`、`EXCLUDED_FILE_EXACT`、`KEEP_DOC_EXACT`、`SCAN_EXTENSIONS`。按项目增删后重跑即可，纯标准库无依赖。
