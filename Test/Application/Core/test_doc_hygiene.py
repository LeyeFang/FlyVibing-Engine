"""文档卫生与同步守卫 — 活跃路径真实性、退役词阻断、CLI stub 章节一致。

TIER: core

锁定:
  1. `Doc/Dev/README.md` 文档地图引用的本地文档均存在
  2. 活跃文档（Doc/Dev 活跃区、Doc/ExtDev、Doc/User 及可选 docs_content）显式标注的仓库路径真实存在
  3. 非归档活跃文档中不存在硬编码个人路径（`C:\\WorkSpace\\FLY`）、已移除后端（`ZenGL`）或未标注历史的旧品牌名（`MyGameEngine`）
  4. 当工具包 `engine_editor_mcp` 可导入时，全部 CLI 文档主题的引擎 stub 均含 `doc show <topic>` 且 `章节：` 行与正文二级标题一致

用法:
    .venv-py314t\\Scripts\\python.exe Test/Application/Core/test_doc_hygiene.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve()
while ROOT and not (ROOT / "startup.bat").exists():
    parent = ROOT.parent
    if parent == ROOT:
        ROOT = None
        break
    ROOT = parent
assert ROOT is not None, "repo root not found (startup.bat)"

_EXPLICIT_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_/-])`"
    r"((?:Application|Test|Utils|Doc|Examples|Resource)/[A-Za-z0-9_./-]+"
    r"\.(?:py|md|json|bat|cmd|sh|ps1|txt|scene|myproj|glsl|vert|frag))`"
)
_README_MD_RE = re.compile(r"`([^`\s]+\.md)`")
_SKIP_PREFIXES = (
    "Application/Editor/Config/",
    "Test/_runs/",
    "Test/TestProject/",
    "Utils/Dev/Installer/dist/",
    "Resource/runtime/",
    "Resource/wheels/",
)
_SKIP_PLACEHOLDERS = ("<", ">", "*", "...", "foo", "bar", "your_", "my_")
_SKIP_LINE_HINTS = (
    "规划",
    "提案",
    "建议",
    "已归档",
    "归档",
    "已删除",
    "不入库",
    "待办",
    "原位于",
    "旧名",
    "示例",
    "落盘位置",
    "占位",
    "~~",
)
_ZENGL_OK = ("移除", "已移除", "删除", "踢出", "清退", "evict", "旧", "冻结")
_MGE_OK = ("旧", "原", "legacy", "compat", "兼容", "重命名", "历史", "alias")

_failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not ok else ""))
    if not ok:
        _failures.append(name)


def _import_doclib():
    try:
        from engine_editor_mcp import doclib

        return doclib
    except ImportError:
        return None


def _active_doc_files(doclib_mod) -> list[Path]:
    files: list[Path] = []
    dev_dir = ROOT / "Doc" / "Dev"
    if dev_dir.is_dir():
        for p in sorted(dev_dir.glob("*.md")):
            if p.name.endswith("_plan.md") or p.name.startswith("roadmap_") or p.name == "print_inventory.md":
                continue
            files.append(p)
    for sub in ("ExtDev", "User"):
        d = ROOT / "Doc" / sub
        if d.is_dir():
            files.extend(sorted(d.glob("*.md")))
    if doclib_mod is not None:
        data_dir = Path(doclib_mod.DATA_DIR)
        if data_dir.is_dir():
            files.extend(sorted(data_dir.rglob("*.md")))
    return files


def check_dev_readme_map() -> None:
    readme = ROOT / "Doc" / "Dev" / "README.md"
    dev_dir = readme.parent
    missing: list[str] = []
    for line in readme.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.split("|")]
            scope = cells[1] if len(cells) > 1 else ""
        elif s.startswith("- ") and "archive/" in s:
            scope = s
        else:
            scope = ""
        for target_text in (scope, line):
            for m in _README_MD_RE.finditer(target_text):
                ref = m.group(1)
                if target_text is line and not ref.startswith(("Doc/", "../", "archive/")):
                    continue
                if ref.startswith("FlyVibing-User-And-Developer-Utils/"):
                    continue
                if ref.startswith("Doc/"):
                    target = ROOT / ref
                elif ref.startswith("../"):
                    target = (dev_dir / ref).resolve()
                else:
                    target = dev_dir / ref
                if not target.exists():
                    missing.append(f"{ref} -> {target}")
    check("Doc/Dev/README.md links resolve", not missing, "; ".join(sorted(set(missing))[:8]))


def check_explicit_paths(files: list[Path]) -> None:
    broken: list[str] = []
    for f in files:
        for idx, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if any(hint in line for hint in _SKIP_LINE_HINTS):
                continue
            for m in _EXPLICIT_PATH_RE.finditer(line):
                rel = m.group(1)
                if rel.startswith(_SKIP_PREFIXES) or any(tok in rel for tok in _SKIP_PLACEHOLDERS):
                    continue
                if not (ROOT / rel).exists():
                    broken.append(f"{f.name}:{idx}:{rel}")
    check("active doc explicit repo paths exist", not broken, "; ".join(broken[:8]))


def check_retired_terms(files: list[Path]) -> None:
    hits: list[str] = []
    for f in files:
        for idx, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            low = line.lower()
            if "c:\\workspace\\fly" in low or "c:/workspace/fly" in low:
                hits.append(f"{f.name}:{idx}:fly_path")
            if "zengl" in low and not any(ok in low for ok in _ZENGL_OK):
                hits.append(f"{f.name}:{idx}:zengl")
            if "mygameengine" in low and not any(ok in low for ok in _MGE_OK):
                hits.append(f"{f.name}:{idx}:mygameengine")
    check("no retired terms or hardcoded personal paths in active docs", not hits, "; ".join(hits[:8]))


def check_stub_parity(doclib_mod) -> None:
    if doclib_mod is None:
        print("  [SKIP] engine_editor_mcp not importable — stub parity skipped")
        return
    issues: list[str] = []
    topics = list(doclib_mod._iter_topics())
    for topic, src in topics:
        area, _, name = topic.partition("/")
        stub = ROOT / "Doc" / ("Dev" if area == "dev" else "ExtDev") / f"{name}.md"
        if not stub.is_file():
            issues.append(f"{topic}:missing_stub")
            continue
        stxt = stub.read_text(encoding="utf-8")
        if f"doc show {topic}" not in stxt:
            issues.append(f"{topic}:missing_doc_show")
        expected = f"章节：{doclib_mod.format_h2_chapters(Path(src).read_text(encoding='utf-8'))}"
        chaps = [ln.strip() for ln in stxt.splitlines() if ln.strip().startswith("章节：")]
        if expected not in chaps:
            issues.append(f"{topic}:chapter_mismatch")
    check(f"CLI stub H2 chapters parity ({len(topics)} topics)", not issues, "; ".join(issues[:8]))


def main() -> int:
    print("=" * 60)
    print("doc hygiene guard — map / paths / retired terms / CLI stub parity")
    print("=" * 60)
    doclib_mod = _import_doclib()
    files = _active_doc_files(doclib_mod)
    check_dev_readme_map()
    check_explicit_paths(files)
    check_retired_terms(files)
    check_stub_parity(doclib_mod)
    print()
    if _failures:
        print(f"RESULT: FAIL ({len(_failures)}): {', '.join(_failures)}")
        return 1
    print("RESULT: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
