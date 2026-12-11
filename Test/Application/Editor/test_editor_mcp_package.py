"""
EditorMcp 独立包离线测试（无引擎、无 GUI）:

  1. op 注册表 vs 引擎 LiveCommandServer 完整性（82 ops）
  2. MCP 档位: lite 6 工具 / schema 预算; full 恢复旧 45 工具 + engine_launch
  3. 兼容符号（dev shim / E2E 脚本契约）: _send/_send_raw/_capture_png/...
  4. CLI: ops / help / call（离线友好错误）/ batch / exec / 未知 op
  5. setup: 向任意工作区安装 skill + mcp.json（dry-run / 安装 / 卸载）
  6. docgen 新鲜度（references/ops.md 与 ops.py 同步）
  7. wheel 构建内容（skills 数据 + engine-editor-cli console script）

用法:
    .venv-py314t\\Scripts\\python.exe Test/Application/Editor/test_editor_mcp_package.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
while ROOT and not os.path.exists(os.path.join(ROOT, "startup.bat")):
    parent = os.path.dirname(ROOT)
    if parent == ROOT:
        ROOT = ""
        break
    ROOT = parent
assert ROOT, "repo root not found"
SRC = os.path.join(ROOT, "Utils", "ExtDev", "EditorMcp", "src")
for _p in (ROOT, SRC):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine_editor_mcp import __version__, docgen, ops  # noqa: E402
from engine_editor_mcp import client as mcp_client  # noqa: E402
from engine_editor_mcp import server  # noqa: E402

_failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not ok else ""))
    if not ok:
        _failures.append(name)


def _run_cli_subprocess(args: list[str], stdin: str | None,
                        env_extra: dict[str, str] | None) -> tuple[int, str, str]:
    """原始实现（子进程）— 作为 in-process 失败时的保底路径。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(env_extra or {})
    proc = subprocess.run(
        [sys.executable, "-m", "engine_editor_mcp.cli", *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=ROOT,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _run_cli(args: list[str], stdin: str | None = None,
             env_extra: dict[str, str] | None = None) -> tuple[int, str, str]:
    """跑一次 CLI（**in-process**，省掉每次 ~1.2s 的解释器启动）。

    2026-11-17: 这里原本每次起一个 `python -m engine_editor_mcp.cli` 子进程，
    24 次调用 ≈ 29s —— 而 CLI 本身是纯函数式（无全局状态，除自增请求 id）。
    改为进程内调用 + 重定向 stdio，语义等价。任何异常（argparse 的 SystemExit、
    reconfigure 失败等）都退回子进程，避免"优化让测试误报"。
    """
    try:
        import contextlib
        import io as _io

        from engine_editor_mcp import cli as cli_mod
    except Exception:  # noqa: BLE001 — 包不可导入 → 走子进程（保底）
        return _run_cli_subprocess(args, stdin, env_extra)

    saved_env: dict[str, str | None] = {}
    old_cwd = os.getcwd()
    old_stdin = sys.stdin
    out, err = _io.StringIO(), _io.StringIO()
    try:
        for key, value in (env_extra or {}).items():
            saved_env[key] = os.environ.get(key)
            os.environ[key] = value
        os.chdir(ROOT)
        if stdin is not None:
            sys.stdin = _io.StringIO(stdin)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli_mod.main(list(args))
        return int(code or 0), out.getvalue(), err.getvalue()
    except SystemExit as exc:      # argparse 用法错误 — 与子进程退出码一致
        return int(exc.code or 0), out.getvalue(), err.getvalue()
    except BaseException:          # noqa: BLE001 — 任何意外都回退，别让测试失真
        return _run_cli_subprocess(args, stdin, env_extra)
    finally:
        sys.stdin = old_stdin
        os.chdir(old_cwd)
        for key, old in saved_env.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def test_registry() -> None:
    print("-- 1. op 注册表完整性 --")
    src = os.path.join(ROOT, "Application", "Editor", "Services", "LiveCommandServer.py")
    with open(src, encoding="utf-8") as fh:
        engine_ops = set(re.findall(r'"([a-z_]+\.[a-z_.]+)":\s*cls\._op_', fh.read()))
    check("engine ops found (84)", len(engine_ops) == 84, str(sorted(engine_ops)))
    check("registry covers engine ops", engine_ops <= set(ops.OPS), str(engine_ops - set(ops.OPS)))
    check("no extra registry ops", set(ops.OPS) <= engine_ops, str(set(ops.OPS) - engine_ops))
    check("aliases resolve", ops.resolve("editor_run_pie") == ("sim.play", {}), str(ops.resolve("editor_run_pie")))
    check("alias with defaults", ops.resolve("editor_switch_2d") == ("view.set_mode", {"mode": "2d"}))
    check("unknown alias", ops.resolve("nope") == ("", {}))
    check("internal ops hidden", set(ops.op_names()) == set(ops.OPS) - {"frame.request", "frame.fetch"})

    # 扩展节点包: 内置 Serial pack 自动发现 + 运行期注册/反注册
    from Application.Core.NodeGraph import _TYPES
    from Application.Core.NodeGraph.node_packs import NodePackRegistry

    catalog = {item["type"]: item for item in NodePackRegistry.catalog()}
    check("SerialSend discovered from device pack",
          catalog.get("SerialSend", {}).get("owner") == "device", str(catalog.get("SerialSend")))
    check("SerialSend has pin metadata",
          any(p["name"] == "exec_in" for p in catalog.get("SerialSend", {}).get("pins", [])))
    check("graph.types op registered", "graph.types" in ops.OPS)
    probe = {
        "id": "probe_pack", "owner": "probe_owner",
        "nodes": [{
            "type": "ext.probe.Node", "label": "Probe", "category": "Probe",
            "pins": [{"name": "exec_in", "kind": "exec", "direction": "input"}],
            "fields": [{"key": "gain", "label": "Gain", "kind": "float"}],
        }],
        "menu": [("Probe", [("Probe", "ext.probe.Node")])],
    }
    NodePackRegistry.register(probe)
    check("runtime pack registered", "ext.probe.Node" in _TYPES
          and NodePackRegistry.owner_of("ext.probe.Node") == "probe_owner")
    probe_sig = {item["type"]: item for item in NodePackRegistry.catalog()}.get(
        "ext.probe.Node", {}).get("signature")
    check("runtime pack defaults to @Community", probe_sig == "@Community", str(probe_sig))
    check("runtime pack fields",
          NodePackRegistry.fields_for("ext.probe.Node"),
          str(NodePackRegistry.fields_for("ext.probe.Node")))
    again = NodePackRegistry.register(probe)
    check("runtime pack re-register is idempotent",
          again.get("types") == ["ext.probe.Node"] and "ext.probe.Node" in _TYPES,
          str(again))
    removed = NodePackRegistry.unregister_owner("probe_owner")
    check("runtime pack unregistered", removed == ["ext.probe.Node"] and "ext.probe.Node" not in _TYPES,
          str(removed))


def test_profiles() -> None:
    print("-- 2. MCP 档位与 schema 预算 --")

    async def tool_sizes() -> dict[str, int]:
        tools = await server.mcp.list_tools()
        return {
            t.name: len(
                json.dumps(
                    {"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema},
                    ensure_ascii=False,
                )
            )
            for t in tools
        }

    raw = asyncio.run(tool_sizes())
    check("raw import has both sets (45+6=51)", len(raw) == 51, str(len(raw)))
    check("legacy tools present", {"editor_run_pie", "editor_graph_validate", "editor_capture"} <= set(raw))

    server.apply_profile("lite")
    lite = asyncio.run(tool_sizes())
    check("lite = 6 tools", set(lite) == set(server.LITE_TOOL_NAMES), str(sorted(lite)))
    check("lite includes engine_launch", "engine_launch" in lite, str(sorted(lite)))
    total = sum(lite.values())
    check(f"lite schema budget < 4000 chars (now {total})", total < 4000, str(total))

    server.apply_profile("full")
    full = asyncio.run(tool_sizes())
    lite_only = set(server.LITE_TOOL_NAMES) - set(server._SHARED_TOOL_NAMES)
    check("full drops lite-only tools", not (set(full) & lite_only), str(sorted(set(full) & lite_only)))
    check("full keeps engine_launch (shared)", "engine_launch" in full)
    check("full keeps 45 legacy + launch", len(full) == 46, str(len(full)))

    check("profile parse --profile=full", server._requested_profile(["--profile=full"]) == "full")
    check("profile parse --profile lite", server._requested_profile(["--profile", "lite"]) == "lite")
    os.environ["MGE_MCP_PROFILE"] = "lite"
    try:
        check("profile env when no arg", server._requested_profile([]) == "lite")
        check("arg beats env", server._requested_profile(["--profile", "full"]) == "full")
    finally:
        os.environ.pop("MGE_MCP_PROFILE", None)


def test_compat() -> None:
    print("-- 3. 兼容符号（dev shim / E2E 契约）--")
    for name in (
        "mcp",
        "FRAMES_DIR",
        "DEFAULT_PORT",
        "_send",
        "_send_raw",
        "_port",
        "_capture_png",
        "_encode_and_save",
        "_wipe_frames_dir",
        "apply_profile",
        "main",
    ):
        check(f"server.{name}", hasattr(server, name))
    check("version 0.8.0", __version__ == "0.8.0", __version__)
    check("default port 8977", server.DEFAULT_PORT == 8977)
    os.environ["MGE_EDITOR_MCP_PORT"] = "9123"
    try:
        check("port env override", server._port() == 9123)
    finally:
        os.environ.pop("MGE_EDITOR_MCP_PORT", None)


def test_cli() -> None:
    print("-- 4. CLI --")
    # offline 段强制指向空闲端口 — 真引擎在 8977 运行时也能稳定测"未连接"路径
    import socket
    with socket.socket() as _s:
        _s.bind(("127.0.0.1", 0))
        _offline_port = str(_s.getsockname()[1])
    offline_env = {"MGE_EDITOR_MCP_PORT": _offline_port}

    code, out, err = _run_cli(["ops"])
    check("ops exit 0", code == 0, err)
    check("ops lists sim.play", "sim.play" in out)
    # C2 (2026-11-01): 非 op 子命令必须能从 ops 目录发现（probe 曾经只能靠猜）
    check("ops lists non-op channels", "非 op 通道" in out and "probe" in out, out[-400:])
    check("ops lists help topics", "exitcodes" in out, out[-300:])

    code, out, err = _run_cli(["help", "entity.add"])
    check("help entity.add exit 0", code == 0, err)
    check("help shows params", "parent" in out and "new_name" not in out)

    code, out, err = _run_cli(["help", "editor_run_pie"])
    check("help alias -> sim.play", code == 0 and "sim.play" in out, out)

    code, out, err = _run_cli(["help", "probe"])
    check("help probe exit 0", code == 0 and "顶左" in out, out[:200])
    check("help probe explains blank frames", "blank" in out or "全透明" in out, out[:300])

    code, out, err = _run_cli(["help", "exitcodes"])
    check("help exitcodes documents exit codes", code == 0 and "2 =" in out, out[:200])

    code, out, err = _run_cli(["call", "sim.state"], env_extra=offline_env)
    check("call offline exit 1", code == 1, str(code))
    check("call offline friendly error", "编辑器未运行" in out, out)

    code, out, err = _run_cli(["call", "bogus.op"])
    check("unknown op exit 2", code == 2, str(code))

    code, out, err = _run_cli(["batch", "-"], stdin='[{"op": "sim.state"}]', env_extra=offline_env)
    check("batch runs (offline -> error result)", code == 1 and '"results"' in out, out)

    code, out, err = _run_cli(["batch", "-"], stdin="not json")
    check("batch bad json exit 2", code == 2, str(code))

    code, out, err = _run_cli(["exec", "-"], stdin='print("engine ok:", hasattr(engine, "ok"))')
    check("exec stdin exit 0", code == 0, err)
    check("exec injects engine client", "engine ok: True" in out, out)

    code, out, err = _run_cli(["doc"])
    check("doc list exit 0", code == 0, err)
    check("doc list shows Dev topic", "dev/project_export_protocol" in out, out[:160])
    check("doc index shows secondary headings", "路径规则" in out, out[:300])

    code, out, err = _run_cli(["doc", "dev"])
    check("doc dev area index exit 0", code == 0, err)
    check("doc dev lists pilot topic", "dev/project_export_protocol" in out, out[:160])

    code, out, err = _run_cli(["doc", "show", "dev/project_export_protocol#3"])
    check("doc show #section exit 0", code == 0, err)
    check("doc show #section content", "Save As" in out, out[:160])

    code, out, err = _run_cli(["doc", "show", "bogus/topic"])
    check("doc unknown topic exit 2", code == 2 and "doc:" in err, err[:120])

    code, out, err = _run_cli(["doc", "tools"])
    check("doc tools exit 0", code == 0, err)
    check("doc tools lists dev tools",
          all(n in out for n in ("test_runner", "thread_probe", "i18n_tool", "setup_env")), out[:220])

    code, out, err = _run_cli(["doc", "tool", "test_runner"])
    check("doc tool test_runner exit 0", code == 0, err)
    check("doc tool shows usage", "--tier" in out, out[:200])

    code, out, err = _run_cli(["doc", "tool", "no_such_tool"])
    check("doc tool unknown exit 2", code == 2 and "doc:" in err, err[:120])

    code, out, err = _run_cli(["engines", "--start", "65000", "--end", "65001"])
    check("engines scan exit 0", code == 0, err)
    check("engines scan returns count", '"count": 0' in out, out[:160])

    code, out, err = _run_cli(["launch", "--port", "80", "--timeout", "1"])
    check("launch invalid port exit 1", code == 1, str(code))
    check("launch invalid port error", "1024..65535" in out, out[:240])


def test_setup() -> None:
    print("-- 5. setup（skill + mcp.json）--")
    with tempfile.TemporaryDirectory() as tmp:
        # setup 默认按 --target auto 探测 .vscode/.claude 等标记；空临时目录需显式指定 --target vscode
        code, out, err = _run_cli(["setup", "--workspace", tmp, "--target", "vscode", "--dry-run"])
        check("setup dry-run exit 0", code == 0, err)
        check("dry-run mentions skill", "[dry-run] skill" in out, out)

        code, out, err = _run_cli(["setup", "--workspace", tmp, "--target", "vscode"])
        check("setup exit 0", code == 0, err)
        skill_md = os.path.join(tmp, ".github", "skills", "engine-editor", "SKILL.md")
        ops_md = os.path.join(tmp, ".github", "skills", "engine-editor", "references", "ops.md")
        wf_md = os.path.join(tmp, ".github", "skills", "engine-editor", "references", "workflows.md")
        check("skill copied", os.path.isfile(skill_md))
        check("references copied", os.path.isfile(ops_md) and os.path.isfile(wf_md))
        mcp_path = os.path.join(tmp, ".vscode", "mcp.json")
        check("mcp.json written", os.path.isfile(mcp_path))
        if os.path.isfile(mcp_path):
            with open(mcp_path, encoding="utf-8") as fh:
                cfg = json.load(fh)
            entry = cfg.get("servers", {}).get("engine-editor-live", {})
            check(
                "mcp entry lite profile",
                list(entry.get("args", []))[-2:] == ["--profile", "lite"],
                json.dumps(entry, ensure_ascii=False),
            )

        code, out, err = _run_cli(["setup", "--workspace", tmp, "--target", "vscode",
                                   "--port", "8988", "--engine-root", ROOT])
        check("setup --port exit 0", code == 0, err)
        if os.path.isfile(mcp_path):
            with open(mcp_path, encoding="utf-8") as fh:
                cfg = json.load(fh)
            entry = cfg.get("servers", {}).get("engine-editor-live", {})
            check("mcp entry includes --port",
                  list(entry.get("args", []))[-2:] == ["--port", "8988"],
                  json.dumps(entry, ensure_ascii=False))
            check("mcp entry includes engine root",
                  entry.get("env", {}).get("MGE_ENGINE_ROOT") == ROOT,
                  json.dumps(entry, ensure_ascii=False))

        code, out, err = _run_cli(["setup", "--workspace", tmp, "--target", "vscode", "--uninstall"])
        check("uninstall exit 0", code == 0, err)
        check("skill removed", not os.path.exists(skill_md))
        if os.path.isfile(mcp_path):
            with open(mcp_path, encoding="utf-8") as fh:
                cfg = json.load(fh)
            check("mcp entry removed", "engine-editor-live" not in cfg.get("servers", {}))


def test_docgen() -> None:
    print("-- 6. docgen 新鲜度 --")
    path = docgen.ops_md_path()
    check("ops.md exists", path.is_file(), str(path))
    if path.is_file():
        check("ops.md fresh (regenerate with docgen)", path.read_text(encoding="utf-8") == docgen.render())


def test_doc() -> None:
    print("-- 7. doc CLI + 指针 stub 守卫 --")
    from engine_editor_mcp import doclib

    topics = doclib.list_all()
    check("doc list has pilot topic", "dev/project_export_protocol" in topics, topics[:200])
    check("index has purpose line", "面向:" in topics, topics[:300])
    check("index has secondary headings",
          "职责与文件地图" in topics and "路径规则" in topics, topics[:300])
    ol = doclib.outline("dev/project_export_protocol")
    check("outline has previews", "—" in ol and "面向:" in ol, ol[:300])
    section = doclib.show("dev/project_export_protocol", "3")
    check("doc show #3 returns section", "Save As" in section, section[:120])
    # ── 三层寻址（2026-11-10）: 长协议文档的 ### 小节必须能单独拉取 ──
    ol_sec = doclib.outline("dev/shader_protocol")
    check("outline lists ### subsections with numbers",
          "2.1." in ol_sec and "2.3." in ol_sec, ol_sec[:400])
    sub = doclib.show("dev/shader_protocol", "2.3")
    check("doc show #2.3 returns the subsection only",
          "uniform 类型" in sub and "注册与解析链" not in sub, sub[:160])
    parent = doclib.show("dev/shader_protocol", "2")
    check("doc show #2 (H2) still spans its subsections",
          "注册与解析链" in parent and "uniform 类型" in parent, parent[:160])
    check("doc show #6.1 reaches the annotation section",
          "//!" in doclib.show("dev/shader_protocol", "6.1"))
    hits = doclib.search("提交点")
    check("doc search finds hits", "dev/project_export_protocol" in hits, hits[:160])
    check("doc search labels name the subsection when the hit is inside one",
          "dev/shader_protocol#6." in doclib.search("哨兵约定"), doclib.search("哨兵约定")[:160])

    tools = doclib.list_tools()
    check("tool index lists core dev tools",
          all(n in tools for n in ("test_runner", "thread_probe", "i18n_tool", "setup_env")), tools[:220])
    usage = doclib.tool_help("thread_probe")
    check("tool help has usage", "--assert-alive" in usage, usage[:200])
    try:
        doclib.tool_help("no_such_tool")
        check("tool unknown raises ValueError", False)
    except ValueError as e:
        check("tool unknown raises ValueError", "未知工具" in str(e), str(e))

    # 迁移约束: 内容在 CLI (docs_content), 引擎仓 Doc/** 只留指针 stub — 一一对应且章节行同步
    area_dirs = {"dev": "Doc/Dev", "extdev": "Doc/ExtDev"}
    missing: list[str] = []
    chapter_mismatch: list[str] = []
    for topic, _path in doclib._iter_topics():
        area, name = topic.split("/", 1)
        stub = os.path.join(ROOT, *area_dirs[area].split("/"), f"{name}.md")
        if not os.path.isfile(stub):
            missing.append(topic)
            continue
        text = open(stub, encoding="utf-8").read()
        if f"doc show {topic}" not in text:
            missing.append(topic)
            continue
        expected_chap = f"章节：{doclib.format_h2_chapters(open(_path, encoding='utf-8').read())}"
        chap_lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("章节：")]
        if expected_chap not in chap_lines:
            chapter_mismatch.append(topic)
    check("engine Doc stubs point at CLI", not missing, str(missing))
    check("engine Doc stub chapters match docs_content H2", not chapter_mismatch, str(chapter_mismatch))

    ex_outline = doclib.outline("extdev/example_development")
    check(
        "fenced headings excluded from outline",
        "范式" not in ex_outline and "时间线" not in ex_outline,
        ex_outline[:300],
    )


def test_wheel() -> None:
    print("-- 8. wheel 构建 --")
    builder = os.path.join(ROOT, "Utils", "ExtDev", "EditorMcp", "build_wheel.py")
    proc = subprocess.run(
        [sys.executable, builder],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
    )
    check("build exit 0", proc.returncode == 0, proc.stderr or proc.stdout)
    wheel = os.path.join(ROOT, "Utils", "ExtDev", "EditorMcp", "dist", f"engine_editor_mcp-{__version__}-py3-none-any.whl")
    check("wheel exists", os.path.isfile(wheel), wheel)
    if os.path.isfile(wheel):
        with zipfile.ZipFile(wheel) as zf:
            names = zf.namelist()
            ep = zf.read(f"engine_editor_mcp-{__version__}.dist-info/entry_points.txt").decode("utf-8")
        check("wheel has skill payload", "engine_editor_mcp/skills/engine-editor/SKILL.md" in names)
        check("wheel has ops.md", any(n.endswith("references/ops.md") for n in names))
        check("wheel has docs payload (doc CLI)",
              "engine_editor_mcp/docs_content/dev/project_export_protocol.md" in names)
        check("wheel has cli.py", "engine_editor_mcp/cli.py" in names)
        check("wheel cli console script", "engine-editor-cli" in ep)


def test_probe_blank() -> None:
    """C3 (2026-11-01): 全透明帧不能静静当“颜色就是黑”报出去。

    锁定: fetch_raw_frame 透出引擎的 blank 标志；CLI probe 遇 blank 自动重抓。
    """
    print("-- 9. probe blank 透传 / 重试 --")
    import contextlib
    import io
    import types

    from engine_editor_mcp import cli as cli_mod

    calls = {"request": 0, "fetch": 0}

    def fake_send(op, args=None, timeout=15.0, **kwargs):
        if op == "frame.request":
            calls["request"] += 1
            return {"generation": calls["request"]}, None
        if op == "frame.fetch":
            calls["fetch"] += 1
            return ({"ready": True, "width": 2, "height": 1, "blank": True,
                     "generation": (args or {}).get("generation")},
                    bytes(2 * 1 * 4))
        return {"error": f"unexpected op {op}"}, None

    original = mcp_client.send_raw
    mcp_client.send_raw = fake_send
    try:
        frame = mcp_client.fetch_raw_frame("editor", 1.0)
        check("fetch_raw_frame exposes blank", frame.get("blank") is True, str(frame.get("blank")))

        calls["request"] = calls["fetch"] = 0
        ns = types.SimpleNamespace(target="editor", points="0:0", timeout=1.0, no_retry=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = cli_mod.cmd_probe(ns)
        payload = json.loads(buf.getvalue().strip() or "{}")
        check("probe exit 0 on blank frame", code == 0, str(code))
        check("probe retries blank frames", calls["request"] > 1, str(calls))
        check("probe reports blank", payload.get("frame", {}).get("blank") is True,
              json.dumps(payload)[:200])
        check("probe reports attempts", payload.get("frame", {}).get("attempts") == calls["request"],
              json.dumps(payload)[:200])

        calls["request"] = calls["fetch"] = 0
        ns_norety = types.SimpleNamespace(target="editor", points="0:0", timeout=1.0, no_retry=True)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cli_mod.cmd_probe(ns_norety)
        check("--no-retry disables retries", calls["request"] == 1, str(calls))
    finally:
        mcp_client.send_raw = original


def main() -> int:
    print("== EditorMcp 独立包离线测试 ==")
    test_registry()
    test_profiles()
    test_compat()
    test_cli()
    test_setup()
    test_docgen()
    test_doc()
    test_probe_blank()
    test_wheel()
    print()
    if _failures:
        print(f"RESULT: FAIL ({len(_failures)}): " + "; ".join(_failures))
        return 1
    print("RESULT: OK (all checks passed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
