"""
risk.py - 工具确认弹窗的“风险说明书”

只做展示与解释，不承担权限判定（判定仍在各工具的 needs_user_confirm /
_check_blocked 中）。目标：用户在点“允许”之前，能一眼看清这条命令会
碰什么：删哪个目录、下载什么、装什么包、改哪个系统项；危险关键字高亮。
"""
import os
import re
from typing import Any, Dict, List, Optional

CATEGORY_LABELS = {
    "delete": "删除文件/目录",
    "network": "联网 / 下载",
    "package": "安装 / 卸载依赖",
    "system": "修改系统状态",
    "code": "执行任意代码/脚本",
    "write": "写入 / 覆盖文件",
    "read": "只读操作",
    "web": "联网访问",
    "task": "任务规划",
    "other": "工具调用",
}

LEVEL_BY_CATEGORY = {
    "delete": "danger",
    "system": "danger",
    "network": "warn",
    "package": "warn",
    "code": "warn",
    "write": "warn",
    "web": "warn",
    "read": "info",
    "task": "info",
    "other": "info",
}

# 需要高亮的危险词（大小写不敏感；PowerShell cmdlet 保留连字符）
DANGER_WORDS = {
    "del", "erase", "rm", "rd", "rmdir", "deltree", "remove-item", "ri",
    "format", "diskpart", "mkfs", "dd", "fdisk", "clean", "clear-disk",
    "initialize-disk", "remove-partition", "format-volume",
    "shutdown", "reboot", "poweroff", "stop-computer", "restart-computer",
    "taskkill", "kill", "pkill", "stop-process", "tskill",
    "reg", "regedit", "bcdedit", "schtasks", "sc", "net", "wmic",
    "sfc", "dism", "chkdsk", "cipher", "vssadmin", "wbadmin", "takeown",
    "icacls", "attrib", "cacls", "mountvol", "powercfg", "wusa",
    "sudo", "su", "runas", "takeown", "set-executionpolicy",
    "invoke-expression", "iex", "start-process", "mshta", "rundll32",
    "regsvr32", "cscript", "wscript",
}

NETWORK_WORDS = {
    "curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm",
    "start-bitstransfer", "ftp", "tftp", "ssh", "scp", "sftp", "nc",
    "telnet", "git", "winget", "choco", "scoop", "pip", "pip3", "npm",
    "npx", "pnpm", "yarn", "bun", "conda", "uv", "poetry",
}

CODE_WORDS = {
    "python", "python3", "py", "node", "deno", "bun", "powershell", "pwsh",
    "cmd", "bash", "sh", "cscript", "wscript", "mshta", "java",
}

FLAG_RECURSIVE = {"-r", "-rf", "-fr", "/s", "/t", "-recurse", "-r"}
FLAG_FORCE = {"-f", "-rf", "-fr", "/f", "/q", "-force", "-q"}
FLAG_QUIET = {"/q", "-q", "-quiet", "-silent", "/silent"}

_TOKEN_RE = re.compile(r'(\s+|"[^"]*"|\'[^\']*\'|[^\s]+)')


def _strip_quotes(tok: str) -> str:
    return tok.strip().strip('"').strip("'")


def _is_flag(tok: str) -> bool:
    tok = tok.strip()
    return len(tok) > 1 and (tok.startswith("-") or tok.startswith("/"))


def _looks_like_path(tok: str) -> bool:
    t = _strip_quotes(tok)
    if not t:
        return False
    return (
        "\\" in t or "/" in t or ":" in t
        or t.startswith(".") or t.startswith("~") or t.startswith("%")
        or t.endswith((".exe", ".bat", ".cmd", ".ps1", ".py", ".js"))
    )


def _split_segments(command: str) -> List[List[str]]:
    """按 && || | & ; 与换行切段（保留引号内的内容）。"""
    # 用正则粗切即可：确认弹窗只需要“看起来像什么”，不需要严格 shell 解析
    parts = re.split(r'(?i)\s*(?:&&|\|\||[|&;\n])\s*', command or "")
    out = []
    for p in parts:
        if p.strip():
            out.append(p.strip().split())
    return out


def _urls(command: str) -> List[str]:
    return re.findall(r'(?i)\b(?:https?|ftp)://[^\s"\'<>]+', command or "")


def _paths(tokens: List[str]) -> List[str]:
    out = []
    for t in tokens:
        raw = _strip_quotes(t)
        if not raw:
            continue
        if raw.startswith((">", "<", "2>", "1>", ">>")):
            continue
        if _is_flag(raw) and not _looks_like_path(raw):
            continue
        if _looks_like_path(raw):
            out.append(raw)
    return out


def _tokenize(command: str, category: str, shell: str) -> List[Dict[str, str]]:
    """把命令切成带语义的 token，供前端高亮渲染。"""
    tokens: List[Dict[str, str]] = []
    segment_start = True
    danger_extra = set()
    if category == "delete":
        danger_extra |= {"del", "erase", "rm", "rd", "rmdir", "deltree"}
    if category == "system":
        danger_extra |= {"reg", "sc", "net", "bcdedit", "schtasks", "dism", "sfc", "diskpart"}

    for m in _TOKEN_RE.finditer(command or ""):
        text = m.group(0)
        if text.isspace():
            tokens.append({"text": text, "kind": "space"})
            continue
        low = _strip_quotes(text).lower()
        if low in ("&&", "||", "|", "&", ";", ">", ">>", "<"):
            tokens.append({"text": text, "kind": "operator"})
            segment_start = True
            continue
        if low in DANGER_WORDS or low in danger_extra:
            kind = "danger"
        elif low in NETWORK_WORDS:
            kind = "network"
        elif low in CODE_WORDS:
            kind = "code"
        elif _is_flag(text):
            if low in FLAG_RECURSIVE | FLAG_FORCE | FLAG_QUIET:
                kind = "danger-flag"
            else:
                kind = "flag"
        elif _looks_like_path(text):
            kind = "path"
        elif segment_start:
            kind = "cmd"
        else:
            kind = "arg"
        tokens.append({"text": text, "kind": kind})
        segment_start = False
    return tokens


def _delete_details(segments: List[List[str]]) -> List[str]:
    details = []
    for seg in segments:
        if not seg:
            continue
        name = _strip_quotes(seg[0]).lower()
        if name not in ("del", "erase", "rm", "rd", "rmdir", "deltree",
                        "remove-item", "ri", "clear-content", "clc"):
            continue
        flags = {_strip_quotes(t).lower() for t in seg[1:] if _is_flag(t)}
        targets = [t for t in seg[1:] if not _is_flag(t)]
        recursive = bool(flags & FLAG_RECURSIVE) or any(
            "recurse" in f for f in flags
        )
        force = bool(flags & FLAG_FORCE) or any("force" in f for f in flags)
        quiet = bool(flags & FLAG_QUIET) or "/q" in flags
        if targets:
            details.append("将删除：" + "、".join(_strip_quotes(t) for t in targets[:6]))
        if recursive:
            details.append("包含递归删除（/s 或 -Recurse）：目录及其全部子项都会被删除")
        if force:
            details.append("包含强制参数：不会二次确认，直接覆盖/删除")
        if quiet:
            details.append("包含静默参数：删除过程不会提示")
        details.append("删除不进回收站，无法撤销；请确认目标不是项目源码/系统目录")
    if not details:
        details.append("该命令包含删除操作，请确认目标路径")
    return details


def _network_details(command: str, segments: List[List[str]]) -> List[str]:
    details = []
    urls = _urls(command)
    if urls:
        for u in urls[:4]:
            details.append(f"访问网络地址：{u}")
    for seg in segments:
        if not seg:
            continue
        name = _strip_quotes(seg[0]).lower()
        low = " ".join(_strip_quotes(t).lower() for t in seg)
        if name in ("pip", "pip3") and any(k in low for k in ("install", "uninstall", "download")):
            details.append("会联网下载并修改 Python 环境（pip install/uninstall）")
        elif name in ("npm", "npx", "pnpm", "yarn", "bun"):
            details.append("会联网下载依赖并写入 node_modules / 全局缓存")
        elif name == "git" and any(k in low for k in ("clone", "fetch", "pull", "push")):
            details.append("会与远程 Git 仓库同步（可能覆盖本地分支/上传代码）")
        elif name in ("winget", "choco", "scoop"):
            details.append("会安装/卸载 Windows 软件包，并修改系统 PATH/环境")
    details.append("下载的内容可能被执行；请确认来源可信")
    return details


def _system_details(command: str, segments: List[List[str]]) -> List[str]:
    details = []
    for seg in segments:
        if not seg:
            continue
        name = _strip_quotes(seg[0]).lower()
        low = " ".join(_strip_quotes(t).lower() for t in seg)
        if name in ("shutdown", "reboot", "poweroff", "stop-computer", "restart-computer"):
            details.append("会关机 / 重启 / 注销当前 Windows 会话，未保存的工作会丢失")
        elif name in ("taskkill", "kill", "pkill", "stop-process", "tskill"):
            details.append("会强制结束进程（/F 或 -Force 时可能丢失未保存数据）")
        elif name == "reg" or "registry" in low:
            details.append("会修改 Windows 注册表，错误修改可能导致系统或软件异常")
        elif name in ("sc", "net", "schtasks"):
            details.append("会修改 Windows 服务 / 用户 / 计划任务等系统配置")
        elif name in ("bcdedit", "diskpart", "format", "mkfs", "fdisk", "chkdsk", "sfc", "dism"):
            details.append("涉及磁盘 / 引导 / 系统组件，属于不可逆高危操作")
        elif name in ("icacls", "takeown", "attrib", "cacls", "set-executionpolicy"):
            details.append("会修改文件权限 / 所有者 / PowerShell 执行策略")
    if not details:
        details.append("该命令会修改系统状态，请确认已了解影响")
    details.append("建议先在测试环境验证；确认弹窗关闭后无法撤销")
    return details


def _package_details(command: str) -> List[str]:
    details = []
    low = (command or "").lower()
    if any(k in low for k in ("install", "uninstall", "remove", "upgrade")):
        details.append("会下载并安装/卸载软件包，修改当前环境或系统 PATH")
    if " -g" in low or "--global" in low:
        details.append("使用了全局安装：会影响整台机器的所有项目")
    if "requirements" in low:
        details.append("会按 requirements.txt 批量安装依赖")
    details.append("安装脚本可能执行任意代码，请确认包名拼写正确（防投毒）")
    return details


def _code_details(command: str) -> List[str]:
    details = [
        "会执行任意脚本/代码：AI 生成的代码未经过人工审查，建议先阅读命令内容",
    ]
    low = (command or "").lower()
    if "-c " in low or " -e " in low or "<(" in low:
        details.append("以内联代码方式执行（-c/-e），内容不可见时尤其危险")
    if any(k in low for k in ("-executionpolicy", "bypass", "iex", "invoke-expression")):
        details.append("绕过 PowerShell 执行策略 / 动态执行字符串，风险更高")
    return details


def _write_details(command: str) -> List[str]:
    targets = []
    m = re.findall(r'(?:^|\s)(?:>|>>|1>|2>)\s*("[^"]+"|\'[^\']+\'|[^\s|&;]+)', command or "")
    for t in m:
        targets.append(_strip_quotes(t))
    details = []
    if targets:
        details.append("会写入/覆盖文件：" + "、".join(targets[:6]))
    details.append("输出重定向会直接覆盖同名文件（>），请确认路径")
    return details


def analyze_command(command: str, shell: str = "cmd",
                    category: Optional[str] = None) -> Dict[str, Any]:
    command = command or ""
    segments = _split_segments(command)
    low = command.lower()

    if not category:
        if any(w in low for w in ("del ", "del\t", "erase ", "rm ", "rd ", "rmdir ",
                                  "remove-item", "deltree")):
            category = "delete"
        elif any(w in low for w in ("curl ", "wget ", "git clone", "git pull",
                                    "invoke-webrequest", "iwr ", "pip install",
                                    "npm install", "winget install")):
            category = "network"
        elif any(w in low for w in ("pip ", "npm ", "conda ", "winget ", "choco ",
                                    "scoop ", "dotnet tool")):
            category = "package"
        elif any(w in low for w in ("shutdown", "taskkill", "reg ", "sc ", "net user",
                                    "bcdedit", "diskpart", "sfc ", "dism ")):
            category = "system"
        elif any(w in low for w in ("powershell", "pwsh", "python ", "node ",
                                    "cscript", "wscript", "mshta")):
            category = "code"
        elif any(w in low for w in (" > ", " >> ", "out-file", "set-content",
                                    "add-content")):
            category = "write"
        else:
            category = "other"

    details: List[str] = []
    if category == "delete":
        details += _delete_details(segments)
    elif category == "network":
        details += _network_details(command, segments)
    elif category == "package":
        details += _package_details(command)
    elif category == "system":
        details += _system_details(command, segments)
    elif category == "code":
        details += _code_details(command)
    elif category == "write":
        details += _write_details(command)
    else:
        details.append("该操作需要你的确认")

    if shell == "powershell":
        details.append("执行环境：Windows PowerShell（语法与 cmd 不同，已自动适配）")

    targets = _paths([
        m.group(0) for m in _TOKEN_RE.finditer(command) if not m.group(0).isspace()
    ])
    urls = _urls(command)

    return {
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, CATEGORY_LABELS["other"]),
        "level": LEVEL_BY_CATEGORY.get(category, "warn"),
        "summary": CATEGORY_LABELS.get(category, CATEGORY_LABELS["other"]),
        "details": details[:10],
        "targets": list(dict.fromkeys(targets))[:12],
        "urls": urls[:6],
        "tokens": _tokenize(command, category, shell),
        "shell": shell,
    }


def _tool_path(args: Dict[str, Any]) -> str:
    return str(
        args.get("file_path") or args.get("path") or args.get("working_dir") or ""
    )


def analyze_tool_call(tool_name: str, args: Dict[str, Any],
                      category: Optional[str] = None) -> Dict[str, Any]:
    """通用工具确认信息（非 shell 工具）。"""
    args = args or {}
    if tool_name in ("bash", "powershell"):
        shell = "powershell" if tool_name == "powershell" else "cmd"
        command = str(args.get("command") or "")
        return analyze_command(command, shell=shell, category=category)

    path = _tool_path(args)
    permission = "warn" if tool_name in ("write", "edit") else "info"
    details = []
    if tool_name == "write":
        details.append("将写入文件：" + (path or "(未指定)"))
        if path and os.path.exists(path):
            details.append("目标文件已存在，内容将被整体覆盖")
        details.append("写入后无法通过撤销恢复，请确认路径与内容")
    elif tool_name == "edit":
        details.append("将编辑文件：" + (path or "(未指定)"))
        details.append("会对文件做精确文本替换；替换失败时不会修改")
    elif tool_name in ("web_search", "web_browse", "selenium_browse"):
        details.append("将访问互联网 / 第三方网页：" + str(args.get("url") or args.get("query") or ""))
        details.append("网页内容不可信，请勿据此执行危险命令")
    elif tool_name == "read":
        details.append("将读取文件：" + (path or "(未指定)"))
    elif tool_name == "glob":
        details.append("将遍历目录匹配文件：" + str(args.get("pattern") or ""))
    elif tool_name == "grep":
        details.append("将搜索文件内容：" + str(args.get("pattern") or ""))
    elif tool_name == "todolist":
        details.append("仅更新任务列表，不修改文件或系统")
    else:
        details.append("工具：" + tool_name)

    return {
        "category": category or ("write" if tool_name in ("write", "edit") else "other"),
        "category_label": CATEGORY_LABELS.get(
            category or ("write" if tool_name in ("write", "edit") else "other"),
            CATEGORY_LABELS["other"],
        ),
        "level": permission,
        "summary": {
            "write": "写入 / 覆盖文件",
            "edit": "编辑文件",
            "read": "读取文件",
            "web_search": "联网搜索",
            "web_browse": "网页分析",
            "selenium_browse": "动态网页分析",
        }.get(tool_name, "工具调用"),
        "details": details,
        "targets": [path] if path else [],
        "urls": [],
        "tokens": [],
        "shell": "",
    }


def build_confirm_payload(tool_name: str, args: Dict[str, Any],
                          args_str: str = "", category: Optional[str] = None) -> Dict[str, Any]:
    """生成 \\x05 确认事件所需的预览 + 风险说明。"""
    args = args or {}
    if tool_name in ("bash", "powershell"):
        preview = str(args.get("command") or "")
    elif _tool_path(args):
        preview = f"{tool_name} -> {_tool_path(args)}"
    else:
        preview = f"{tool_name} {args_str}"
    risk = analyze_tool_call(tool_name, args, category=category)
    return {
        "preview": preview[:4000],
        "risk": risk,
        "category": risk.get("category", "other"),
        "summary": risk.get("summary", ""),
        "details": risk.get("details", []),
        "level": risk.get("level", "warn"),
    }
