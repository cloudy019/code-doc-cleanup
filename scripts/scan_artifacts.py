#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scan_artifacts.py — 多 agent 过程上下文精简/压缩扫描器（v2）

设计目标：在 vibe coding / 多 agent 协作中，把"过程产物"从"精华文档"里分拣出来，
而不是一刀切删除。每个命中项给出三态处置建议：

  - PURGE  （纯噪音/临时产物）：移动到 <root>/.cleanup_trash/<时间戳>/ 可恢复回收站。
  - DISTILL（有价值但冗长）：多 agent 写的过程文档（handoff / validation / dev-loop /
            review / batch 等），应先由 agent 蒸馏压缩成一份精简上下文，原文再清理。
  - KEEP  （精华/真实文档）：设计文档、契约、进行中日志等，永不标记、永不删除。

安全原则（铁律）：
  1. 默认只扫描（dry-run），不碰文件。PURGE 需 --apply，DISTILL 需先产出蒸馏文档再 --apply-distill。
  2. 删除 = 移动到回收站（可恢复），绝不永久删除。
  3. 明确排除敏感目录（.git / venv / .workbuddy / .artifacts / node_modules ...）与
     重要文件（配置、锁定文件、README、PROJECT.md、AGENTS.md、真实源树等）。
  4. 只对"文档 + 脚本"扩展名生效，不碰图片/音视频/数据库/二进制。

用法：
  python scan_artifacts.py <root>                  # 扫描，列出 PURGE + DISTILL
  python scan_artifacts.py <root> --all            # 同时列出 KEEP 候选（精华文档，透明展示）
  python scan_artifacts.py <root> --json           # 仅输出 JSON
  python scan_artifacts.py <root> --apply          # 把 PURGE 项移入回收站（需先确认）
  python scan_artifacts.py <root> --apply-distill  # 把 DISTILL 项移入回收站（蒸馏文档已产出并确认后）
  python scan_artifacts.py <root> --apply-all      # 同时移动 PURGE + DISTILL
  python scan_artifacts.py <root> --gitignore      # 向 <root>/.gitignore 追加回收站与临时产物忽略段

  # 增量蒸馏（避免一次性读全部文档导致上下文爆炸）
  python scan_artifacts.py <root> --distill-status            # 显示 delta：已蒸馏/已变/待蒸
  python scan_artifacts.py <root> --distill-record docs/x.md  # 蒸馏完一篇后登记（标记已处理）
  python scan_artifacts.py <root> --distill-unrecord docs/x.md # 源被清理后从清单移除
  # 单文档蒸馏后，agent 把信号 patch 进 docs/_distilled/ 下的分片，再 --distill-record 登记。
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime

# ----------------------------------------------------------------------------
# 1. 扫描范围：只对"文档 + 脚本"类扩展名生效
# ----------------------------------------------------------------------------
SCAN_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".rst", ".log",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx",
    ".sh", ".bat", ".ps1", ".ipynb", ".json",
}

# ----------------------------------------------------------------------------
# 2. 永远跳过的目录
# ----------------------------------------------------------------------------
EXCLUDED_DIR_NAMES = {
    ".git", ".workbuddy", ".claude", ".agents", ".vscode", ".artifacts",
    ".venv", "venv", "venv_anaconda_bak", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", "site-packages",
    "dist", "build", "out", "target", ".next", "coverage", ".cleanup_trash",
    ".tox", ".eggs", ".svn", ".hg", ".gradle", "vendor",
}
EXCLUDED_DIR_CONTAINS = {"egg-info", "node_modules", ".venv", "site-packages"}

# ----------------------------------------------------------------------------
# 3. 永远不标记 / 不删除的文件
# ----------------------------------------------------------------------------
EXCLUDED_FILE_EXACT = {
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "requirements.txt", "pipfile", "pyproject.toml",
    "setup.py", "setup.cfg", "dockerfile", "makefile", "license",
    ".gitignore", "readme.md", "readme", "project.md", "agents.md",
    "skill.md", "claude.md", "memory.md", "index.md", "changelog.md",
}
EXCLUDED_FILE_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg",
    ".mp4", ".mov", ".avi", ".mkv", ".mp3", ".wav", ".flac",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".db", ".sqlite", ".sqlite3", ".env", ".key", ".pem", ".cert",
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".bundle",
    ".csv", ".tsv", ".parquet", ".zip", ".tar", ".gz", ".rar",
}
SOURCE_DIR_ROOTS = {"backend-api", "frontend-miniapp", "src", "app", "lib", "packages"}

# 进行中项目日志：即便匹配过程关键字也保留
KEEP_DOC_EXACT = {"worklog.md", "progress.md", "docs/worklog.md", "docs/progress.md"}

# ----------------------------------------------------------------------------
# 3b. 增量蒸馏清单（避免一次性读全部文档导致上下文爆炸）
#     docs/_distilled/MANIFEST.json 记录每个已蒸馏源：path / mtime / sha256 / distilled_at
#     脚本只做"记账"，认知工作由 agent 完成。
# ----------------------------------------------------------------------------
DISTILLED_DIR = "docs/_distilled"
MANIFEST_REL = os.path.join(DISTILLED_DIR, "MANIFEST.json")
_norm = lambda p: p.replace("\\", "/")  # 统一为正斜杠，避免 Windows 反斜杠导致 manifest key 不匹配


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def _manifest_path(root: str) -> str:
    return os.path.join(root, MANIFEST_REL)


def load_manifest(root: str) -> dict:
    p = _manifest_path(root)
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"sources": {}}


def save_manifest(root: str, data: dict):
    p = _manifest_path(root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def record_source(root: str, rel_path: str) -> dict:
    rel_path = _norm(rel_path)
    full = os.path.join(root, rel_path)
    data = load_manifest(root)
    data["sources"][rel_path] = {
        "mtime": os.path.getmtime(full) if os.path.exists(full) else 0,
        "sha256": _sha256(full),
        "distilled_at": datetime.now().isoformat(timespec="seconds"),
    }
    save_manifest(root, data)
    return data["sources"][rel_path]


def unrecord_source(root: str, rel_path: str):
    rel_path = _norm(rel_path)
    data = load_manifest(root)
    if rel_path in data["sources"]:
        del data["sources"][rel_path]
        save_manifest(root, data)


def distill_status(root: str, distill_rels: list) -> dict:
    """对照 manifest 计算 delta：done（未变）/ changed（需重蒸）/ pending（待蒸）。"""
    data = load_manifest(root)
    out = {"done": [], "changed": [], "pending": []}
    for rel in distill_rels:
        nrel = _norm(rel)
        full = os.path.join(root, nrel)
        rec = data["sources"].get(nrel)
        if rec is None:
            out["pending"].append(rel)
        elif rec.get("sha256") != _sha256(full) or rec.get("mtime") != (os.path.getmtime(full) if os.path.exists(full) else 0):
            out["changed"].append(rel)
        else:
            out["done"].append(rel)
    return out


# ----------------------------------------------------------------------------
# 4. 命中规则
# ----------------------------------------------------------------------------
DIR_TEMP_RE = re.compile(
    r"(?:^|[-_])(tmp|temp|scratch|draft|artifact|artifacts|generated|"
    r"workdir|round\d+|iteration|runs?|cache)(?:[-_]|$)",
    re.IGNORECASE,
)


def dir_segment_is_temp(seg: str) -> bool:
    s = seg.lower()
    if DIR_TEMP_RE.search(s):
        return True
    if s.startswith("tmp_"):
        return True
    if s.endswith("_results"):
        return True
    return False


TEMP_FILE_HIGH_RE = re.compile(
    r"^(tmp|temp|tmp_|temp_|scratch|draft|wip|old|bak|backup|copy|copy_|"
    r"new|newer|untitled|新建|副本)",
    re.IGNORECASE,
)
TEMP_FILE_HIGH_END_RE = re.compile(
    r"(_tmp|_old|_bak|_backup|_copy|_draft|_final|_new|_wip|\.tmp)$|~$|\.bak$|\.backup$",
    re.IGNORECASE,
)
VERSION_FILE_RE = re.compile(
    r"(_v\d+|_final\d*|_copy\d*|_old\d*|_new\d*|\(1\)|\(2\)|\(3\)|\scopy\b|\b副本)$",
    re.IGNORECASE,
)
ONESHOT_SCRIPT_RE = re.compile(
    r"^(run_|gen_|generate_|convert_|extract_|fix_|patch_|debug_|analyze_|"
    r"analyse_|check_|migrate_|tmp_|test_|script_|do_|make_|build_|auto_)",
    re.IGNORECASE,
)

# 过程文档名关键字 -> 命中即 DISTILL（除非在排除清单）
PROCESS_DOC_MARKERS = [
    "handoff", "iteration", "batch", "smoke-test", "smoke_test", "preflight",
    "promptpilot", "dev-loop", "dev-closed", "online-validation", "baseline",
    "plan-discussion", "design-discussion", "playground", "experiment",
    "claude-import",
    "临时", "草稿", "迭代", "过程", "整理", "归档",
]
CONTENT_HINT_RE = re.compile(
    r"(本文件为临时|临时文件|ai 生成|由 ai|迭代记录|草稿|generated by|temporary|"
    r"session notes|round \d|迭代)",
    re.IGNORECASE,
)

# ----------------------------------------------------------------------------
# 5. 角色感知：从文件名/路径解析"疑似作者 agent 角色"
# ----------------------------------------------------------------------------
ROLE_PATTERNS = [
    ("协作交接", ["handoff", "cowork", "协作", "交接"]),
    ("总规划/PMO", ["dev-loop", "dev-closed", "iteration", "plan", "roadmap",
                   "sprint", "batch", "target", "milestone", "总规划", "规划"]),
    ("UX官", ["ux", "user-experience", "tone", "experience", "ui", "界面", "体验"]),
    ("产品经理", ["product", "prd", "需求", "persona", "产品"]),
    ("代码执行者", ["impl", "implementation", "code", "fix", "patch", "run_", "gen_",
                  "script_", "migrate_", "convert_", "extract_", "代码"]),
    ("审查者/QA", ["review", "audit", "smoke-test", "smoke_test", "validation",
                 "preflight", "test-report", "check", "审查", "校验", "测试报告"]),
    ("总架构", ["architecture", "master", "strategy", "overall", "system", "架构"]),
]


def role_of(name: str, rel: str) -> str:
    blob = (name + " " + rel).lower()
    hits = []
    for label, kws in ROLE_PATTERNS:
        for k in kws:
            if len(k) <= 3:
                if re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", blob):
                    hits.append(label)
                    break
            else:
                if k in blob:
                    hits.append(label)
                    break
    return "/".join(hits) if hits else ""


# ----------------------------------------------------------------------------
# 6. 分类：返回 (disposition, role, reasons)
#    disposition: "purge" | "distill" | None(=keep)
# ----------------------------------------------------------------------------
def classify(rel_path: str, base: str, name: str, ext: str):
    reasons = []
    segs = [s for s in rel_path.replace("\\", "/").split("/")]
    dir_segs = segs[:-1]
    for d in dir_segs:
        if dir_segment_is_temp(d):
            reasons.append(f"位于临时/产物目录 ({d})")
            return "purge", role_of(name, rel_path), reasons

    if TEMP_FILE_HIGH_RE.match(name) or TEMP_FILE_HIGH_END_RE.search(name):
        reasons.append("文件名含临时/备份关键字")
        return "purge", role_of(name, rel_path), reasons

    stem = os.path.splitext(name)[0]
    if VERSION_FILE_RE.search(stem):
        reasons.append("文件名含版本/副本标记（冗余过程产物）")
        return "distill", role_of(name, rel_path), reasons

    if ext in {".py", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".sh", ".bat", ".ps1"}:
        in_source = any(s in SOURCE_DIR_ROOTS for s in dir_segs)
        if not in_source and ONESHOT_SCRIPT_RE.match(name):
            reasons.append("根目录/脚本目录下的临时脚本命名")
            return "distill", role_of(name, rel_path), reasons

    if ext in {".md", ".markdown", ".txt", ".rst", ".log"}:
        if name.lower() in KEEP_DOC_EXACT:
            return None, "", []
        low_name = name.lower()
        hit = [m for m in PROCESS_DOC_MARKERS if m in low_name]
        if hit:
            reasons.append("过程文档关键字: " + ", ".join(hit))
            return "distill", role_of(name, rel_path), reasons
        try:
            with open(base, "r", encoding="utf-8", errors="ignore") as f:
                head = f.read(600)
            if CONTENT_HINT_RE.search(head):
                reasons.append("内容含临时/过程标记")
                return "distill", role_of(name, rel_path), reasons
        except Exception:
            pass

    return None, "", []


def should_scan_file(name: str, ext: str) -> bool:
    low = name.lower()
    if low in EXCLUDED_FILE_EXACT:
        return False
    if ext in EXCLUDED_FILE_EXT:
        return False
    if ext not in SCAN_EXTENSIONS:
        return False
    return True


def walk(root: str, include_keep: bool):
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        kept = []
        for d in dirnames:
            dl = d.lower()
            if dl in EXCLUDED_DIR_NAMES:
                continue
            if any(c in dl for c in EXCLUDED_DIR_CONTAINS):
                continue
            kept.append(d)
        dirnames[:] = kept

        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if not should_scan_file(fn, ext):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            disp, role, reasons = classify(rel, full, fn, ext)
            if disp is None:
                if include_keep:
                    try:
                        size = os.path.getsize(full)
                    except OSError:
                        size = 0
                    hits.append({"path": rel, "size": size, "mtime": "",
                                 "disposition": "keep", "role": role_of(fn, rel),
                                 "reasons": ["精华/真实文档（未命中过程规则）"]})
                continue
            try:
                size = os.path.getsize(full)
                mtime = os.path.getmtime(full)
            except OSError:
                size, mtime = 0, 0
            hits.append({
                "path": rel, "size": size,
                "mtime": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
                "disposition": disp, "role": role, "reasons": reasons,
            })
    return hits


def move_disposition(root: str, hits, dispositions):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    trash_root = os.path.join(root, ".cleanup_trash", ts)
    moved = []
    manifest = {"timestamp": ts, "root": os.path.abspath(root), "files": []}
    for h in hits:
        if h["disposition"] not in dispositions:
            continue
        src = os.path.join(root, h["path"])
        dst = os.path.join(trash_root, h["path"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        moved.append(h["path"])
        manifest["files"].append({"path": h["path"], "disposition": h["disposition"],
                                  "trash": os.path.relpath(dst, root)})
    man_path = os.path.join(trash_root, "manifest.json")
    os.makedirs(os.path.dirname(man_path), exist_ok=True)
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return trash_root, man_path, moved


GITIGNORE_BLOCK = """
# --- code-doc-cleanup: 回收站与临时产物忽略（自动追加） ---
.cleanup_trash/
# 如需忽略常见临时目录，取消下行注释：
# tmp*/ tmp_*/ output*/ draft*/ round*/
# 如需忽略一次性副本文档，取消下行注释：
# *_final* *_copy* *_tmp*
"""


def ensure_gitignore(root: str):
    gi = os.path.join(root, ".gitignore")
    if os.path.exists(gi):
        with open(gi, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        if "code-doc-cleanup" in content:
            return False, "已存在，跳过"
    with open(gi, "a", encoding="utf-8") as f:
        f.write("\n" + GITIGNORE_BLOCK + "\n")
    return True, gi


def fmt(n):
    return f"{n/1024:.1f} KB" if n < 1024 * 1024 else f"{n/1024/1024:.2f} MB"


def main():
    ap = argparse.ArgumentParser(description="多 agent 过程上下文精简/压缩扫描器 v2")
    ap.add_argument("root", nargs="?", default=os.getcwd())
    ap.add_argument("--all", action="store_true", help="同时列出 KEEP 候选（精华文档）")
    ap.add_argument("--apply", action="store_true", help="把 PURGE 项移入回收站")
    ap.add_argument("--apply-distill", action="store_true", help="把 DISTILL 项移入回收站（蒸馏后）")
    ap.add_argument("--apply-all", action="store_true", help="同时移动 PURGE + DISTILL")
    ap.add_argument("--gitignore", action="store_true", help="向 .gitignore 追加忽略段")
    ap.add_argument("--distill-status", action="store_true",
                    help="对照清单显示增量：已蒸馏/已变/待蒸（不读文档内容）")
    ap.add_argument("--distill-record", metavar="PATH", default=None,
                    help="蒸馏某文档后登记进清单（标记已处理）")
    ap.add_argument("--distill-unrecord", metavar="PATH", default=None,
                    help="从清单移除某源（如已被清理）")
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print(f"[错误] 目录不存在: {root}")
        return 1

    if args.distill_record:
        rec = record_source(root, args.distill_record)
        print(f"[登记] {args.distill_record} -> {rec['distilled_at']}（已记入蒸馏清单）")
        return 0
    if args.distill_unrecord:
        unrecord_source(root, args.distill_unrecord)
        print(f"[移除登记] {args.distill_unrecord}（已从蒸馏清单删除）")
        return 0
    if args.distill_status:
        all_hits = walk(root, False)
        distill_rels = [h["path"] for h in all_hits if h["disposition"] == "distill"]
        st = distill_status(root, distill_rels)
        print(f"蒸馏清单状态（对照 {MANIFEST_REL}）:")
        print(f"  已蒸馏·未变 : {len(st['done'])}")
        print(f"  已变·需重蒸 : {len(st['changed'])}")
        print(f"  待蒸馏      : {len(st['pending'])}")
        for r in st["pending"]:
            print(f"    [待蒸] {r}")
        for r in st["changed"]:
            print(f"    [重蒸] {r}")
        if not st["pending"] and not st["changed"]:
            print("  （无待处理项）")
        return 0

    if args.gitignore:
        ok, msg = ensure_gitignore(root)
        print(f"[.gitignore] {'已追加' if ok else '未改动'}: {msg}")
        if not (args.apply or args.apply_distill or args.apply_all or args.json):
            return 0

    hits = walk(root, args.all)
    hits.sort(key=lambda h: ({"purge": 0, "distill": 1, "keep": 2}[h["disposition"]], h["path"]))

    if args.manifest:
        man_path = args.manifest
    else:
        man_path = os.path.join(tempfile.gettempdir(),
                                f"cleanup_scan_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    os.makedirs(os.path.dirname(man_path), exist_ok=True)
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump({"root": root, "generated": datetime.now().isoformat(),
                   "count": len(hits), "files": hits}, f, ensure_ascii=False, indent=2)

    if args.json:
        print(json.dumps({"files": hits, "manifest": man_path}, ensure_ascii=False))
        return 0

    purge = [h for h in hits if h["disposition"] == "purge"]
    distill = [h for h in hits if h["disposition"] == "distill"]
    keep = [h for h in hits if h["disposition"] == "keep"]

    print(f"扫描根目录: {root}")
    print(f"manifest : {man_path}")
    print(f"命中总数 : {len(hits)}  (PURGE={len(purge)}, DISTILL={len(distill)}, KEEP={len(keep)})")
    print(f"预估体积 : {fmt(sum(h['size'] for h in hits))}")
    print("-" * 72)

    def show(grp, label):
        if not grp:
            return
        print(f"\n[{label}] ({len(grp)} 项, {fmt(sum(h['size'] for h in grp))})")
        for h in grp:
            role = f"  <{h['role']}>" if h.get("role") else ""
            print(f"  • {h['path']}  ({fmt(h['size'])}{', ' + h['mtime'] if h['mtime'] else ''}){role}")
            print(f"      ↳ {'; '.join(h['reasons'])}")

    show(purge, "PURGE  · 纯噪音/临时产物（建议回收站）")
    show(distill, "DISTILL · 有价值但冗长（建议先蒸馏再清理）")
    if args.all:
        show(keep, "KEEP   · 精华/真实文档（仅展示，不处理）")
    print("-" * 72)

    if args.apply or args.apply_distill or args.apply_all:
        disp = set()
        if args.apply or args.apply_all:
            disp.add("purge")
        if args.apply_distill or args.apply_all:
            disp.add("distill")
        trash_root, man_path2, moved = move_disposition(root, hits, disp)
        if "distill" in disp:
            for h in hits:
                if h["disposition"] == "distill":
                    unrecord_source(root, _norm(h["path"]))
        print(f"已移动到回收站: {trash_root}")
        print(f"回收站 manifest: {man_path2}")
        print(f"共移动 {len(moved)} 项（{', '.join(sorted(disp))}）。核验无误后可手动清空回收站做永久删除。")
    else:
        print("模式: 仅扫描（dry-run）。")
        print("  --apply 仅清理 PURGE；蒸馏文档产出并确认后 --apply-distill 清理 DISTILL。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
