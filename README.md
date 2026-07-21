# code-doc-cleanup

> 多 agent / vibe coding 协作中的「过程上下文精简压缩」skill。
> 安全识别 AI 反复生成的过程文档与临时脚本，按 **KEEP / DISTILL / PURGE** 三态分拣：
> 保留精华、把冗长过程文档蒸馏成精简上下文、再清理纯噪音。

**English:** A safety-first Claude-Code / agent skill that distills multi-agent "process cruft"
(handoﬀs, round/iteration reports, validation reports, drafts, tmp dirs, one-oﬀ scripts) into a
lean context. Three dispositions — KEEP / DISTILL / PURGE — instead of blind deletion.

---

## 一、特点（Features）

- **三态处置，而非一刀切删除**：`KEEP`（精华/真实文档）、`DISTILL`（有价值但冗长的过程文档，先蒸馏）、`PURGE`（纯噪音/临时产物，移回收站）。
- **角色感知**：从文件名/路径解析「疑似作者 agent」——协作交接 / 总规划·PMO / UX官 / 产品经理 / 代码执行者 / 审查者·QA / 总架构，辅助按团队分工决定保留粒度。
- **蒸馏判定阶梯 + 硬边界 + 二次复核**：拿不准的单元不强行归类，只保留原文+位置交人裁决，杜绝 AI 自由发挥做判断。
- **增量分片体系（上下文防爆）**：分片 + manifest 清单驱动 + 单文档原子处理，使上下文占用与项目规模无关——无论多少 agent、产出多少文档都不爆。
- **安全优先**：默认只扫描；"删除"= 移动到可恢复回收站并写 manifest；敏感目录（`.git`/`venv`/`.workbuddy`/`node_modules`…）与精华文档永不动。
- **零依赖 & 借鉴开源优点**：纯标准库 Python；吸收了 slop-stop 的 `.gitignore` 集成与 code-forge 的 `--dry-run`/`--all` 风格。

---

## 二、工作原理（How it works）

```
扫描(dry-run) ──► 三态分拣 ──► 角色标注 ──► 蒸馏(增量) ──► 回收(确认后)
                                   │
                                   └─ 冲突/溯源失败 ──► OPEN.md 待复核 ──► 交用户裁决
```

1. **扫描**：`walk` 目录，按「目录片段 + 文件名 + 内容提示」分类，跳过敏感目录与重要文件。
2. **三态分拣**：
   - `PURGE`：临时目录（`tmp*`/`round*/_results`）、临时文件名（`*_tmp`/`*_bak`）→ 移回收站。
   - `DISTILL`：过程文档（handoff / dev-loop / validation / smoke-test / preflight / batch / review / 一次性脚本）→ 先蒸馏。
   - `KEEP`：未命中过程规则的设计文档、契约、进行中日志 → 保留。
3. **角色标注**：每个命中项带「疑似作者 agent」标签，便于按分工判断。
4. **蒸馏（增量）**：`--distill-status` 取 delta（待蒸/已变）→ 逐篇只读 1 篇源 + patch 1 片 shard → `--distill-record` 登记。冲突/溯源失败进 `OPEN.md`。
5. **回收**：用户确认后 `--apply`（PURGE）/ `--apply-distill`（DISTILL）移入 `.cleanup_trash/<时间戳>/`；`--gitignore` 向项目 `.gitignore` 追加忽略段。

---

## 三、设计思路（Design rationale）

- **问题本质是"过程上下文精简压缩"，不是"删文件"**。多 agent（PM/PMO/UX官/代码执行者/总规划/审查者）协作会持续产出文档：既有可沉淀的精华（canonical 设计、契约、决策），也有大量过程噪音（handoff、validation 报告、batch 检查、dev-loop 草稿）。目标是保留决策与契约、压缩叙事、清理临时物，而不是无差别删除。

- **上下文必须防爆**。一次性把全部过程文档读进上下文会撑爆，且每次迭代重读不可持续。因此采用**分片（shards）+ 清单（manifest）驱动 + 单文档原子处理**：把精简上下文按主题拆成 `CONTRACTS/DECISIONS/RISKS/CONCLUSIONS/OPEN` 五片；manifest 记录每源的 sha 与 mtime，`--distill-status` 只算 delta（不读内容）；每轮只读 1 篇源 + 1 片 shard。上下文上界恒定，与项目规模无关。

- **防 AI 越权判断**。蒸馏用「阶梯止步式」判定：①与代码事实冲突→⚠️；②生效契约→原样保留；③决策+理由→保留；④风险/TODO→保留；⑤可溯源结论→保留；⑥被取代→丢；⑦叙事/复述→丢；⑧**判不出→🔶待复核**（兜底，绝不静默归类）。外加**硬边界**（契约、决策及其否决理由、未闭合风险、结论溯源路径、合规/隐私/安全、文档vs代码冲突记录永不下刀）与**二次复核**（多文档冲突 / 溯源失败 / 取代不明 / 高影响角色 / 不可逆损失 → 只输出"路径+行号+原文"成对证据，不判断、不归类、不评论，交用户下结论）。这契合"用户自行核对证据、AI 不代判断"的协作偏好。

- **安全可逆**。所有"删除"实为 `shutil.move` 到回收站并写 `manifest.json`，可恢复；默认 dry-run，任何移动都需显式 flag 且经用户确认；个人目录执行适用更严格规则（逐文件确认、优先系统回收站）。

---

## 四、快速开始（Quick start）

```bash
# 1) 扫描（dry-run，列出 PURGE + DISTILL + 角色标签）
python scripts/scan_artifacts.py <工作区根目录>

# 2) 看增量（哪些待蒸/已变，不读文档内容）
python scripts/scan_artifacts.py <根> --distill-status

# 3) 逐篇蒸馏：读 1 篇源 → patch 进 docs/_distilled/ 分片 → 登记
python scripts/scan_artifacts.py <根> --distill-record docs/xxx.md

# 4) 确认后回收
python scripts/scan_artifacts.py <根> --apply            # 仅 PURGE
python scripts/scan_artifacts.py <根> --apply-distill    # 仅 DISTILL（蒸馏文档已产出并确认）
python scripts/scan_artifacts.py <根> --gitignore        # 向 .gitignore 追加忽略段
```

详细规则见 `references/`：`distillation.md`（蒸馏判定核心）、`heuristics.md`（三态与角色映射）、`safety.md`（安全契约）。

---

## 五、安装（Install）

将本目录作为 user-level skill 放置于：

```
~/.workbuddy/skills/code-doc-cleanup/      # 跨项目可用
# 或项目级
<project>/.workbuddy/skills/code-doc-cleanup/
```

目录结构：

```
code-doc-cleanup/
├── SKILL.md                 # 用途、触发场景、三阶段工作流
├── scripts/scan_artifacts.py# 纯标准库扫描与回收（无依赖）
└── references/
    ├── distillation.md      # 蒸馏判定：阶梯 + 硬边界 + 二次复核 + 增量分片
    ├── heuristics.md        # 三态命中规则、角色映射、实测对照
    └── safety.md            # 安全契约、排除清单、agent 行为规范
```

---

## License

MIT（可自由复用与修改）。
