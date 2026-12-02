# -*- coding: utf-8 -*-
"""平台注册表 / 命令确认分类 / 风险说明 / 会话内信任 测试"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from func.api.config import ensure_config_defaults, default_config_dict
from func.chatbot.gemini_port import GeminiToolsPort, GoogleOpenAIPort
from func.chatbot.platforms import (
    PLATFORMS, get_base_url, public_platforms, resolve_model,
)
from func.chatbot.tools_port_factory import ToolsPortFactory
from func.tools import runtime as tool_runtime
from func.tools.builtin import BashTool, PowerShellTool, WriteTool, EditTool
from func.tools.risk import analyze_command, build_confirm_payload


def test_platform_registry_has_gemini4():
    assert "Google" in PLATFORMS
    google = PLATFORMS["Google"]
    assert google["default_model"] == "gemini-4-argon"
    assert "gemini-4-carbon" in google["models"]
    assert google["api_style"] == "gemini"
    assert get_base_url("Google") == "https://generativelanguage.googleapis.com/v1beta"
    assert get_base_url("Google", "openai").endswith("/openai/")

    pub = {p["id"]: p for p in public_platforms()}
    assert pub["Google"]["native_gemini"] is True
    assert "gemini-4-argon" in pub["Google"]["models"]
    assert "qwen" in pub["阿里"]["keywords"]
    assert "qwen4-max" in pub["阿里"]["models"]


def test_resolve_model_keeps_google_and_fixes_mismatch():
    assert resolve_model("Google", "gemini-4-carbon") == "gemini-4-carbon"
    assert resolve_model("Google", "gemini-3.8-flash") == "gemini-3.8-flash"
    assert resolve_model("Google", "gemini-4") == "gemini-4-argon"
    assert resolve_model("Google", "qwen-max") == "gemini-4-argon"
    assert resolve_model("Google", "") == "gemini-4-argon"
    assert resolve_model("阿里", "deepseek-chat") == "qwen-max"
    assert resolve_model("阿里", "gemini-4") == "qwen-max"
    assert resolve_model("阿里", "qwen4-max") == "qwen4-max"
    assert resolve_model("阿里", "qwen4.5-plus") == "qwen4.5-plus"
    assert resolve_model("阿里", "my-custom-model") == "my-custom-model"


def test_factory_google_modes():
    native = ToolsPortFactory.create("Google", "key")
    assert isinstance(native, GeminiToolsPort)
    compat = ToolsPortFactory.create("Google", "key", google_mode="openai")
    assert isinstance(compat, GoogleOpenAIPort)
    try:
        ToolsPortFactory.create("不存在", "key")
    except ValueError as e:
        assert "未知平台" in str(e)
    else:
        raise AssertionError("未知平台应抛异常")


def test_config_defaults_add_google_key_and_keep_wallpaper():
    cfg = {
        "platform": "Google",
        "api_keys": {"阿里": "sk-old"},
        "wallpaper": {"path": "wallpapers/1.png", "opacity": 0.4},
        "legacy_chain": True,
    }
    merged = ensure_config_defaults(cfg)
    assert merged["api_keys"]["阿里"] == "sk-old"
    assert "Google" in merged["api_keys"]
    assert merged["google_api_mode"] == "native"
    assert merged["wallpaper"]["path"] == "wallpapers/1.png"
    assert merged["wallpaper"]["opacity"] == 0.4
    assert merged["legacy_chain"] is True
    assert "Google" in default_config_dict()["api_keys"]


def test_bash_confirmation_categories():
    cases = {
        "dir /b": "auto",
        "git status": "auto",
        "gcc main.c -o app.exe": "auto",
        "ffprobe -v error in.mp4": "auto",
        "del /s /q build": "delete",
        "rmdir /s /q old": "delete",
        "curl https://example.com/x.zip -o x.zip": "network",
        "git clone https://github.com/a/b": "network",
        "pip install requests": "package",
        "winget install Git.Git": "package",
        "npm run build": "auto",
        "shutdown /s /t 0": "system",
        "taskkill /F /IM notepad.exe": "system",
        "reg add HKCU\\Software\\X /v Y /d 1": "system",
        "python -c \"print(1)\"": "code",
        "node -e \"console.log(1)\"": "code",
        "python scripts/build.py": "auto",
        "node scripts/app.js": "auto",
        "java -cp a.jar Main": "auto",
        "java -jar app.jar": "auto",
        "powershell -Command Get-ChildItem": "code",
        "echo hi > out.txt": "auto",
        "tar -xf a.tar": "auto",
        "ffmpeg -y -i in.mp4 out.mp4": "auto",
        "convert C: /fs:ntfs": "system",
        "robocopy a b /MIR": "delete",
        "dotnet build": "auto",
        "python -V": "auto",
        "pip list": "auto",
    }
    for command, expected in cases.items():
        got = BashTool.confirm_reason({"command": command})
        assert got == expected, f"{command!r}: 期望 {expected}，实际 {got}"


def test_bash_hard_blocks():
    for command in ("format C:", "rm -rf /", "del /s /q C:\\*", "diskpart clean"):
        assert BashTool()._check_blocked(command), f"应硬拦截: {command}"
    assert BashTool()._check_blocked("del build\\a.txt") is None


def test_powershell_confirmation_and_blocks():
    auto = [
        "Get-ChildItem",
        "Get-Content .\\a.txt | Select-String foo",
        "Get-Process | Where-Object { $_.Name -eq 'pwsh' }",
        "Test-Path C:\\Windows",
        "Get-NetTCPConnection -State Listen",
        "Get-Volume",
        "Test-NetConnection example.com",
        "Get-Command Remove-Item",
        "git status",
        "git diff",
        "pip list",
        "python --version",
        "Set-Content a.txt hi",
        "New-Item -ItemType Directory abc",
        "Write-Output \"Remove-Item is just text\"",
        "Get-Content C:\\git\\notes.txt",
        "whoami",
        "ipconfig /all",
        "gcc --version",
        "ffmpeg -version",
        "robocopy a b /E",
        '& java -version 2>&1',
        'Get-ChildItem "C:\\Program Files\\Java\\latest" | Select-Object Name; '
        'Get-ChildItem "C:\\Program Files\\Java" -ErrorAction SilentlyContinue | Select-Object Name; '
        '& java -version 2>&1',
        "pip --version",
        "npm -v",
        "node --version 2>&1",
        "java -XshowSettings:properties -version 2>&1",
        "docker ps",
        "kubectl get pods",
        "code .",
        "explorer .",
    ]
    for cmd in auto:
        assert PowerShellTool.confirm_reason({"command": cmd}) == "auto", cmd

    assert PowerShellTool.confirm_reason(
        {"command": "ipconfig /release"}
    ) == "system"
    assert PowerShellTool.confirm_reason(
        {"command": "robocopy a b /MIR"}
    ) == "delete"
    assert PowerShellTool.confirm_reason({"command": "Remove-Item .\\a.txt"}) == "delete"
    assert PowerShellTool.confirm_reason(
        {"command": "Get-ChildItem | ForEach-Object { Remove-Item $_ }"}
    ) == "delete"
    assert PowerShellTool.confirm_reason(
        {"command": "Get-ChildItem | Remove-Item -Recurse"}
    ) == "delete"
    assert PowerShellTool.confirm_reason(
        {"command": "Get-Process | Stop-Process"}
    ) == "system"
    assert PowerShellTool.confirm_reason({"command": "git clone https://x/y"}) == "network"
    assert PowerShellTool.confirm_reason({"command": "pip install requests"}) == "network"
    assert PowerShellTool.confirm_reason(
        {"command": "Invoke-WebRequest https://example.com"}
    ) == "network"
    assert PowerShellTool.confirm_reason(
        {"command": "Stop-Computer -Force"}
    ) == "system"
    assert PowerShellTool.confirm_reason(
        {"command": "Set-ExecutionPolicy RemoteSigned"}
    ) == "system"
    assert PowerShellTool.confirm_reason(
        {"command": "python scripts/build.py"}
    ) == "auto"
    assert PowerShellTool.confirm_reason(
        {"command": "ForEach-Object { python scripts/build.py }"}
    ) == "auto"
    assert PowerShellTool.confirm_reason(
        {"command": "python -c \"print(1)\""}
    ) == "code"
    assert PowerShellTool.confirm_reason(
        {"command": "cmd /c del x"}
    ) == "code"
    assert PowerShellTool.confirm_reason(
        {"command": "Clear-Disk -Number 1"}
    ) == "blocked"


def test_risk_payload_highlights_delete():
    payload = build_confirm_payload(
        "bash", {"command": "del /s /q build"}, "{}", category="delete"
    )
    risk = payload["risk"]
    assert "删除" in risk["summary"]
    assert risk["level"] == "danger"
    assert any("build" in d for d in risk["details"])
    kinds = {t["kind"] for t in risk["tokens"] if t["text"].strip()}
    assert "danger" in kinds
    assert "danger-flag" in kinds
    # 关键字必须可被前端定位到
    assert any(t["text"].lower() == "del" and t["kind"] == "danger" for t in risk["tokens"])

    cmd = analyze_command("curl https://x/y -o y", category="network")
    assert any("https://x/y" in u for u in cmd["urls"])
    assert cmd["level"] == "warn"

    # 引号内带空格的路径不应被拆成多个“涉及路径”
    info = analyze_command(
        'Get-ChildItem "C:\\Program Files\\Java"', category="other"
    )
    assert any("Program Files\\Java" in t for t in info["targets"])


def test_powershell_51_guard(monkeypatch):
    from func.tools.builtin import powershell_tool as ps

    assert "&& 语句分隔符" in ps.unsupported_ps51(
        "Get-ChildItem && Get-ChildItem"
    )
    assert "|| 语句分隔符" in ps.unsupported_ps51("Get-Item a || Get-Item b")
    assert ps.unsupported_ps51('Write-Output "a && b || c"') == []

    # 模拟本机只有 5.1：执行前应直接给出可执行的改写提示，而不是让模型撞解析错误
    monkeypatch.setattr(ps, "_ps_version", lambda exe: "5.1.26100.9818 (Desktop)")
    tool = PowerShellTool(project_root=PROJECT_ROOT)
    result = tool.execute({"command": "Get-ChildItem && Get-ChildItem"})
    assert "PowerShell 5.1" in result
    assert "&&" in result
    assert ";" in result


def test_write_edit_do_not_require_confirmation():
    write = WriteTool(project_root=PROJECT_ROOT)
    edit = EditTool(project_root=PROJECT_ROOT)
    assert write.permission == "safe"
    assert edit.permission == "safe"
    assert not write.needs_user_confirm({"file_path": "a.txt", "content": "x"})
    assert not edit.needs_user_confirm({
        "file_path": "a.txt", "old_text": "a", "new_text": "b"
    })


def test_session_trust_is_command_scoped():
    chat = "test_scope_chat"
    tool_runtime.clear_auto_approve(chat)
    args = {"command": "del a.txt"}

    assert not tool_runtime.is_auto_approved(chat, "bash", args)
    tool_runtime.set_auto_approve(chat, "bash", args, scope="command")
    assert tool_runtime.is_auto_approved(chat, "bash", args)
    assert not tool_runtime.is_auto_approved(chat, "bash", {"command": "del b.txt"})

    # 整工具信任不会由 shell 的“记住”流程设置，但 runtime 本身支持按工具
    tool_runtime.set_auto_approve(chat, "read", scope="tool")
    assert tool_runtime.is_auto_approved(chat, "read")
    assert not tool_runtime.is_auto_approved(chat, "bash", {"command": "del c.txt"})
    tool_runtime.clear_auto_approve(chat)


def test_config_save_preserves_unsubmitted_keys_and_alias(monkeypatch):
    import asyncio
    from func.api import config_routes
    from func.api.models import ConfigModel

    saved = {}
    monkeypatch.setattr(config_routes, "get_config_dict", lambda: {
        "platform": "DeepSeek",
        "model": "deepseek-chat",
        "api_keys": {"DeepSeek": "sk-keep", "阿里": "sk-qwen"},
        "wallpaper": {"path": "w.png"},
    })
    monkeypatch.setattr(config_routes, "save_config_dict", lambda data: saved.update(data))

    # 只提交 Google 的 Key 与简写模型名
    cfg = ConfigModel(platform="Google", model="gemini-4",
                      api_keys={"Google": "AIza-test"})
    asyncio.run(config_routes.save_config(cfg))

    assert saved["model"] == "gemini-4-argon"
    assert saved["api_keys"]["Google"] == "AIza-test"
    assert saved["api_keys"]["DeepSeek"] == "sk-keep"
    assert saved["api_keys"]["阿里"] == "sk-qwen"
    assert saved["google_api_mode"] == "native"

    # 阿里平台下 qwen4-max 这类“包含本平台关键词但不在建议列表”的模型必须保留
    saved.clear()
    cfg2 = ConfigModel(platform="阿里", model="qwen4-max",
                       api_keys={"阿里": "sk-qwen"})
    asyncio.run(config_routes.save_config(cfg2))
    assert saved["model"] == "qwen4-max"
