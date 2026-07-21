# 安全契约（使用本 skill 前必读）

本 skill 处理破坏性操作（移动/删除文件）且涉及**内容蒸馏**（agent 读取并压缩文档）。任何动作都必须满足以下条件，缺一不可：

## 1. 三阶段 + 蒸馏的刚性顺序
1. **扫描（scan）**：只生成清单，不触碰文件。
2. **确认（confirm）**：把清单呈现用户，由用户决定；agent 绝不在未获明确确认前移动文件。
3. **蒸馏（distill）**：仅对 DISTILL 项，agent 先产出精简上下文文档并交用户确认；**原文此时仍在**。
4. **回收（trash）**：确认后只移动到 `<root>/.cleanup_trash/<时间戳>/`，不直接永久删除。

关键约束：**DISTILL 原文必须先有蒸馏文档落地并确认，才允许 `--apply-distill` 移动原文**。绝不允许"先删后补"。

## 2. 永远不碰的目录
`.git`、`.workbuddy`、`.claude`、`.agents`、`.vscode`、`.artifacts`、`.venv`、`venv`、`venv_anaconda_bak`、`node_modules`、`__pycache__`、`site-packages`、`.pytest_cache`、`.mypy_cache`、`.ruff_cache`、`dist`、`build`、`out`、`target`、`.next`、`coverage`、`.cleanup_trash`，及包含 `egg-info`/`node_modules`/`.venv`/`site-packages` 的片段。

## 3. 永远不标记/删除的文件
- 配置与锁定：`package.json`、`package-lock.json`、`requirements.txt`、`pyproject.toml`、`tsconfig.json`、`*.config.js/ts`、`Dockerfile`、`Makefile` 等。
- 项目核心文档：`README*`、`PROJECT.md`、`AGENTS.md`、`SKILL.md`、`CLAUDE.md`、`MEMORY.md`、`INDEX.md`、`CHANGELOG.md`。
- 进行中日志：`worklog.md`、`progress.md`（即便匹配过程关键字也保留）。
- 二进制/媒体/数据：`*.jpg/*.png/*.mp4/*.pdf/*.db/*.csv/*.bundle/*.env/*.key/*.pem` 等（避免误删照片、数据库、密钥）。

## 4. 只扫描"文档 + 脚本"扩展名
`.md .markdown .txt .rst .log .py .js .mjs .cjs .ts .jsx .tsx .sh .bat .ps1 .ipynb .json`
（`.json` 仅在命中临时目录/文件名规则时才算数，正常配置文件不被误伤）

## 5. 可恢复性
- 所有"删除"实为 `shutil.move` 到回收站并写 `manifest.json`。
- 用户核验无误后，可手动或显式命令清空 `.cleanup_trash` 做永久删除（需再次确认）。

## 6. .gitignore 集成（借鉴 slop-stop）
- `--gitignore` 向 `<root>/.gitignore` 追加 `.cleanup_trash/` 与注释态的临时目录/副本文档忽略段。
- 已存在标记则跳过，不重复追加。
- 此步修改仓库文件，需用户知晓；不自动执行。

## 7. agent 行为规范
- 默认只扫描，绝不自动带 `--apply*`。
- 呈现清单必须按 PURGE / DISTILL 分组，并标明体积、角色标签、命中理由。
- 对 DISTILL 项，agent 必须真实读取并产出精简文档，不可只给"建议删除"而不蒸馏。
- 蒸馏文档应保留决策/契约/结论/风险，剔除闲聊与重复论证。
- 个人目录（Desktop/Downloads/Documents/Home）执行时，适用更严格个人文件规则：扫描即可、删除前逐文件列出并确认、优先系统回收站。
