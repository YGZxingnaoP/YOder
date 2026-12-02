"""
powershell 工具 - 执行 Windows PowerShell（5.1 / 7+）命令

版本策略：
  - 优先使用 pwsh.exe（PowerShell 7+），未安装则回退 powershell.exe
    （Windows 10/11 自带的 Windows PowerShell 5.1）。
  - 已在本机 Windows PowerShell 5.1（Desktop，5.1.26100.9818）上验证：
    -NoLogo / -NoProfile / -NonInteractive、[Text.UTF8Encoding]::new($false)、
    Get-ChildItem / Select-String / Remove-Item / Get-CimInstance 等。
  - 语法按 5.1 与 7+ 的公共子集编写；5.1 不支持 `&&`，需要用 `;` 或分开执行。
"""
import os
import re
import shutil
import subprocess
from typing import Any, Callable, Dict, List, Optional

from ..base import BaseTool
from .. import runtime

_READONLY_CMDLETS = {
    "get-childitem", "gci", "ls", "dir", "get-content", "gc", "cat", "type",
    "get-item", "gi", "get-itemproperty", "gp", "get-process", "gps", "ps",
    "get-service", "gsv", "get-command", "gcm", "get-help", "help",
    "get-location", "gl", "pwd", "get-date", "get-computerinfo",
    "get-ciminstance", "gcim", "get-wmiobject", "gwmi", "get-acl",
    "get-filehash", "get-childitem", "get-module", "get-variable",
    "get-alias", "get-drive", "get-psdrive", "get-history", "get-host",
    "import-csv", "import-clixml", "import-powershelldatafile",
    "convertfrom-csv", "convertfrom-json",
    "select-string", "sls", "select-object", "select", "where-object",
    "where", "sort-object", "sort", "measure-object", "measure",
    "format-table", "ft", "format-list", "fl", "format-wide", "fw",
    "out-string", "out-host", "write-output", "write-host", "echo",
    "convertto-json", "convertfrom-json", "test-path", "test-connection",
    "resolve-path", "split-path", "join-path", "start-sleep", "sleep",
    "wait-process", "compare-object", "diff", "group-object", "foreach-object",
    "foreach", "tee-object",
}

_WRITE_CMDLETS = {
    "set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni",
    "copy-item", "cpi", "copy", "move-item", "mi", "move", "rename-item",
    "rni", "ren", "clear-content", "clc", "tee-object", "tee",
    "export-csv", "epcsv", "export-clixml", "convertto-html",
    "set-item", "si", "set-itemproperty", "sp", "new-itemproperty",
    "remove-itemproperty", "rp", "add-member", "set-acl",
}

_DELETE_CMDLETS = {
    "remove-item", "ri", "del", "erase", "rm", "rmdir", "rd",
    "remove-itemproperty", "rp", "clear-content", "clc",
    "remove-variable", "rv", "remove-module", "rmmod",
    "uninstall-package", "uninstall-module", "remove-localuser",
}

_SYSTEM_CMDLETS = {
    "stop-computer", "restart-computer", "stop-service", "spsv",
    "start-service", "sasv", "set-service", "ssv", "new-service",
    "sc", "set-executionpolicy", "set-itemproperty", "sp",
    "new-itemproperty", "remove-itemproperty", "rp", "set-acl",
    "register-scheduledtask", "unregister-scheduledtask",
    "enable-scheduledtask", "disable-scheduledtask", "set-scheduledtask",
    "disable-windowsoptionalfeature", "enable-windowsoptionalfeature",
    "set-netfirewallprofile", "new-netfirewallrule",
    "remove-netfirewallrule", "set-netipaddress", "set-dnsclientserveraddress",
    "stop-process", "spps", "kill", "taskkill", "logoff",
    "set-timezone", "set-date", "rename-computer", "add-localuser",
    "set-localuser", "disable-localuser", "enable-localuser",
}

_CODE_CMDLETS = {
    "invoke-expression", "iex", "start-process", "saps", "start-job",
    "sajb", "invoke-command", "icm", "enter-pssession", "new-pssession",
    "invoke-webrequest", "iwr", "invoke-restmethod", "irm",
    "add-type", "new-object", "start-threadjob", "register-objectevent",
}

_NETWORK_CMDLETS = {
    "invoke-webrequest", "iwr", "invoke-restmethod", "irm",
    "start-bitstransfer", "curl", "wget", "git", "winget", "choco", "scoop",
    "pip", "pip3", "npm", "pnpm", "yarn", "bun", "conda", "uv",
}

_BLOCKED_PATTERNS = [
    (re.compile(r"(?i)\b(clear-disk|format-volume|initialize-disk|remove-partition)\b"),
     "抹除/格式化磁盘分区"),
    (re.compile(r"(?i)\bremove-item\b[^\n]*(?:-recurse|-r\b)[^\n]*"
                r"(?:[a-z]:\\(?:\s|$|\*)|%systemdrive%|%systemroot%|\$env:SystemDrive)"),
     "递归删除系统盘/系统目录"),
    (re.compile(r"(?i)\b(remove-item|ri)\b[^\n]*(?:-path\s+)?(?:'|\")?(?:[a-z]:\\(?:\s|$|\*)|/(?:\s|$))"),
     "删除磁盘根目录"),
]

# 语句/管道分隔：; 换行 && || |（脚本块内部由 _scan_script_blocks 另行检查）
_SEGMENT_RE = re.compile(r"(?:\r?\n|;|&&|\|\||\|)")

# ── 命令级分类（避免“正则看见 git 就弹网络确认”这类误报）──────────
_PKG_COMMANDS = {
    "git", "pip", "pip3", "npm", "npx", "pnpm", "yarn", "bun",
    "conda", "uv", "winget", "choco", "scoop", "dotnet",
}
_PKG_READONLY_SUB = {
    "list", "ls", "show", "info", "view", "status", "log", "diff",
    "branch", "remote", "config", "root", "prefix", "freeze", "check",
    "outdated", "search", "why", "explain", "query", "get", "version",
    "help", "--version", "-v", "-h", "--help",
}
_GIT_NETWORK_SUB = {"clone", "fetch", "pull", "push", "submodule", "ls-remote"}

_CODE_EXTERNAL = {
    "python", "python3", "py", "node", "deno", "java", "cmd", "powershell",
    "pwsh", "cscript", "wscript", "mshta", "rundll32", "regsvr32", "bash", "sh",
}
_VERSION_FLAGS = {"-v", "-V", "-version", "--version", "-h", "--help", "-help", "/?", "version"}
_REDIRECT_TOKEN = re.compile(r"^(?:\d?>+|\d?<+|\d?>&\d+|&\d+)$")


def _version_only(rest: List[str]) -> bool:
    """判断参数是否只是版本/帮助查询（忽略 2>&1 等重定向）。"""
    meaningful = [t for t in rest if not _REDIRECT_TOKEN.match(t)]
    return bool(meaningful) and all(t in _VERSION_FLAGS for t in meaningful)

# 只读外部命令（不是 cmdlet，但也常被 AI 调用）
_READONLY_EXTERNAL = {
    "whoami", "hostname", "ver", "systeminfo", "ipconfig", "ping", "tracert",
    "tracert6", "pathping", "nslookup", "netstat", "getmac", "arp", "route",
    "tasklist", "quser", "query", "gpresult", "klist", "openfiles",
    "driverquery", "where", "date", "time", "findstr", "type", "cls",
    "chcp", "title", "timeout", "pause", "exit", "echo", "set", "path",
    "assoc", "ftype", "code", "explorer", "notepad", "msedge", "chrome",
    "firefox", "winword", "excel",
}
_CONTAINER_CLI = {
    "docker": {"ps", "images", "logs", "inspect", "info", "version", "stats",
               "top", "port", "history", "events", "diff", "search", "ls",
               "list", "get", "describe", "show", "config", "env"},
    "podman": {"ps", "images", "logs", "inspect", "info", "version", "stats",
               "top", "port", "history", "events", "diff", "search", "ls",
               "list", "get", "describe", "show", "config", "env"},
    "kubectl": {"get", "describe", "logs", "version", "config", "explain",
                "api-resources", "api-versions", "cluster-info", "top",
                "events", "auth"},
    "helm": {"list", "ls", "status", "show", "get", "history", "version",
             "env", "search"},
}

# 构建/文件/媒体类外部命令：按普通操作自动执行
_BUILD_FILE_EXTERNAL = {
    "gcc", "g++", "clang", "clang++", "cl", "make", "mingw32-make", "cmake",
    "ninja", "meson", "msbuild", "cargo", "rustc", "go", "javac", "mvn",
    "gradle", "gradlew", "node-gyp", "tar", "7z", "unzip", "rar", "unrar",
    "xz", "gzip", "zip", "magick", "ffmpeg", "ffprobe", "sox", "mkdir", "md",
    "robocopy", "xcopy",
}

_READONLY_PREFIXES = (
    "get-", "test-", "resolve-", "select-", "where-", "sort-", "measure-",
    "format-", "out-", "write-", "convertto-", "convertfrom-", "compare-",
    "group-", "join-", "split-", "find-", "search-", "show-", "read-",
    "wait-", "trace-",
)
_DELETE_PREFIXES = ("remove-", "clear-", "erase-")
_SYSTEM_PREFIXES = (
    "stop-", "restart-", "suspend-", "resume-", "disable-", "enable-",
    "register-", "unregister-", "install-", "uninstall-", "update-",
    "grant-", "revoke-", "block-", "unblock-", "deny-", "allow-",
    "protect-", "unprotect-", "optimize-", "repair-", "reset-", "restore-",
    "mount-", "dismount-", "lock-", "unlock-", "initialize-", "resize-",
    "set-", "new-", "add-", "import-", "export-", "save-", "publish-",
    "send-", "receive-", "compress-", "expand-", "convert-",
)
_CODE_PREFIXES = ("invoke-",)
_WRITE_PREFIXES = ("copy-", "move-", "rename-", "tee-")

# 脚本块内才扫描的高危命令；普通参数里的同名文本不应触发确认
_SCRIPT_BLOCK_RULES = [
    (re.compile(r"(?<![\w$-])(?:remove-item|clear-content|clear-recyclebin|"
                r"remove-itemproperty|remove-partition|remove-localuser|"
                r"\bri\b|\bdel\b|\berase\b|\brm\b|\brd\b)(?![\w-])", re.I),
     "delete"),
    (re.compile(r"(?<![\w$-])(?:stop-computer|restart-computer|stop-service|"
                r"start-service|stop-process|set-service|set-executionpolicy|"
                r"set-itemproperty|set-acl|register-scheduledtask|"
                r"unregister-scheduledtask|bcdedit|diskpart|dism|sfc|chkdsk|"
                r"cipher|takeown|icacls|attrib|mountvol|fsutil|wusa|msiexec|"
                r"regedit|runas|cmdkey|gpupdate|logoff|wmic|taskkill|shutdown|"
                r"sc\.exe|reg\.exe|net\.exe)(?![\w-])", re.I),
     "system"),
    (re.compile(r"(?<![\w$-])(?:invoke-expression|iex|start-process|start-job|"
                r"invoke-command|add-type|new-object|cmd|powershell|pwsh|mshta|"
                r"rundll32|regsvr32|cscript|wscript)(?![\w-])", re.I),
     "code"),
    (re.compile(r"(?<![\w$-])(?:invoke-webrequest|iwr|invoke-restmethod|irm|"
                r"start-bitstransfer|curl|wget|ssh|scp|sftp|ftp|tftp|nc|telnet)"
                r"(?![\w-])", re.I),
     "network"),
    (re.compile(r"(?<![\w$-])git\s+(?:clone|fetch|pull|push|submodule|ls-remote)"
                r"(?![\w-])", re.I),
     "network"),
]
_CATEGORY_PRIORITY = ("delete", "system", "code", "network")

# exe 路径 -> "5.1.26100.9818 (Desktop)" / "7.5.0 (Core)"
_VERSION_CACHE: Dict[str, str] = {}


def _find_exe() -> str:
    for name in ("pwsh.exe", "pwsh", "powershell.exe", "powershell"):
        path = shutil.which(name)
        if path:
            return path
    return "powershell.exe"


def _ps_version(exe: str) -> str:
    """查询并缓存 PowerShell 版本（不影响命令输出）。"""
    if exe in _VERSION_CACHE:
        return _VERSION_CACHE[exe]
    version = ""
    try:
        out = subprocess.check_output(
            [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             "$PSVersionTable.PSVersion.ToString() + '|' + $PSVersionTable.PSEdition"],
            stderr=subprocess.DEVNULL,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = (out or b"").decode("utf-8", errors="replace").strip()
        if "|" in text:
            ver, edition = text.split("|", 1)
            version = f"{ver.strip()} ({edition.strip()})"
        else:
            version = text
    except Exception:
        version = ""
    _VERSION_CACHE[exe] = version
    return version


def detect_powershell() -> str:
    """返回当前实际会使用的 PowerShell 描述（带版本），供提示词/健康检查使用。"""
    exe = _find_exe()
    ver = _ps_version(exe)
    return f"{os.path.basename(exe)} {ver}".strip()


_PS51_ONLY_PATTERNS = [
    ("&&", "&& 语句分隔符"),
    ("||", "|| 语句分隔符"),
    ("??", "?? 空值合并运算符"),
    ("-Parallel", "ForEach-Object -Parallel"),
    ("-AsHashtable", "ConvertFrom-Json -AsHashtable"),
    ("-AsByteStream", "-AsByteStream 参数"),
    ("$PSStyle", "$PSStyle 自动变量"),
    ("$IsWindows", "$IsWindows 自动变量"),
    ("Get-Error", "Get-Error cmdlet"),
    ("Test-Json", "Test-Json cmdlet"),
]


def _strip_quoted(command: str) -> str:
    """去掉字符串字面量，避免把引号里的 && 误判为语法。"""
    return re.sub(r'"[^"]*"|\'[^\']*\'', "", command or "")


def unsupported_ps51(command: str) -> List[str]:
    """返回命令中 PowerShell 5.1 不支持的 7+ 语法列表。"""
    code = _strip_quoted(command)
    return [desc for token, desc in _PS51_ONLY_PATTERNS if token in code]


class PowerShellTool(BaseTool):
    """Windows PowerShell 执行工具（优先 7+，回退 5.1）"""

    name = "powershell"
    description = (
        "执行 Windows PowerShell 命令（Get-ChildItem / Select-String / Remove-Item 等）。"
        "优先使用 PowerShell 7+（pwsh），未安装则使用 Windows 自带的 PowerShell 5.1。"
        "采用黑名单：普通查询、文件写入、脚本/构建（python script.py、java -cp、npm run build）自动执行；"
        "只有删除、系统修改、联网下载/安装、内联脚本（python -c / cmd /c / Invoke-Expression）才请求确认。"
        "不要用它执行 cmd 语法（dir /b、findstr 等请用 bash 工具）。"
    )
    permission = "dangerous"

    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "PowerShell 命令（兼容 Windows PowerShell 5.1 与 PowerShell 7+）"
            },
            "working_dir": {
                "type": "string",
                "description": "执行目录（默认项目根目录）"
            }
        },
        "required": ["command"]
    }

    DEFAULT_TIMEOUT = 60
    LONG_TASK_TIMEOUT = 900
    LONG_TASK_CMDLETS = {
        "invoke-webrequest", "iwr", "invoke-restmethod", "irm", "git",
        "winget", "pip", "npm", "pnpm", "yarn", "bun", "conda", "uv",
        "start-bitstransfer", "invoke-command",
    }

    def __init__(self, project_root: str = "",
                 confirm_callback: Optional[Callable[[str], bool]] = None):
        super().__init__(project_root)
        self.confirm_callback = confirm_callback

    @staticmethod
    def _segments(command: str) -> List[str]:
        return [s.strip() for s in _SEGMENT_RE.split(command or "") if s.strip()]

    @staticmethod
    def _first_cmdlet(segment: str) -> str:
        """取一段管道的第一个 cmdlet（去掉 & / . 调用符与赋值）。"""
        seg = segment.strip()
        seg = re.sub(r"^\$\w+\s*=\s*", "", seg)
        # 管道中每一段都检查；这里取第一段
        first = re.split(r"\s*\|\s*", seg)[0].strip()
        first = first.lstrip("&.").strip()
        m = re.match(r"([A-Za-z_][\w-]*)", first)
        return (m.group(1) if m else "").lower()

    @staticmethod
    def _all_cmdlets(command: str) -> List[str]:
        out = []
        for seg in PowerShellTool._segments(command):
            for part in re.split(r"\s*\|\s*", seg):
                c = PowerShellTool._first_cmdlet(part)
                if c:
                    out.append(c)
        return out

    def _check_blocked(self, command: str) -> Optional[str]:
        for pat, desc in _BLOCKED_PATTERNS:
            if pat.search(command):
                return desc
        return None

    @classmethod
    def _segment_tokens(cls, segment: str) -> List[str]:
        tokens = [t.strip('"').strip("'") for t in re.findall(
            r'"[^"]*"|\'[^\']*\'|\S+', segment or ""
        )]
        i = 0
        while i < len(tokens) and tokens[i] in ("&", "."):
            i += 1
        # 跳过 `$x = command` 形式的赋值前缀
        if i + 2 < len(tokens) and re.match(r"^\$\w+$", tokens[i]) and tokens[i + 1] == "=":
            i += 2
        return tokens[i:]

    @classmethod
    def _classify_segment(cls, segment: str) -> Optional[str]:
        """返回单个管道/语句段的风险类别；None 表示可直接执行。"""
        tokens = cls._segment_tokens(segment)
        if not tokens:
            return None
        raw = tokens[0]
        base = os.path.basename(raw).lower()
        cmd = base[:-4] if base.endswith(".exe") else base
        rest = tokens[1:]
        low_rest = [t.lower() for t in rest]
        sub = next((t for t in low_rest
                    if not t.startswith("-") and not t.startswith("/")), None)

        # 包管理 / VCS：按子命令区分只读与联网
        if cmd in _PKG_COMMANDS:
            if _version_only(low_rest):
                return None
            if cmd == "git":
                if sub == "clean":
                    return "delete"
                if sub == "reset" and "--hard" in low_rest:
                    return "system"
                if sub in _GIT_NETWORK_SUB:
                    return "network"
                if sub == "remote" and any(t in ("add", "remove", "set-url", "rename")
                                           for t in low_rest):
                    return "network"
                return None
            if cmd == "dotnet":
                if sub in ("build", "test", "publish", "pack", "restore", "clean"):
                    return None
                if sub == "run":
                    return "code"
                if sub in ("tool", "workload"):
                    return "network"
                return None
            if cmd in ("npm", "pnpm", "yarn", "bun") and sub in ("run", "test", "start"):
                return None
            if sub in _PKG_READONLY_SUB:
                return None
            return "network"

        # 外部解释器：只有“内联代码”才确认，普通脚本/程序直接执行
        if cmd in _CODE_EXTERNAL:
            if cmd in ("python", "python3", "py", "node", "deno"):
                if any(t in ("-c", "--command", "-e", "--eval") for t in low_rest):
                    return "code"
                return None
            if cmd in ("powershell", "pwsh", "cmd"):
                if any(t in ("-c", "-command", "/c", "-encodedcommand") for t in low_rest):
                    return "code"
                return None
            if cmd in ("mshta", "rundll32", "regsvr32", "cscript", "wscript"):
                return "code"
            # java / bash / sh 等：普通程序启动，按黑名单逻辑直接放行
            return None

        # 只读外部命令
        if cmd in _READONLY_EXTERNAL:
            if cmd == "ipconfig" and any(
                t in ("/release", "/renew", "/flushdns") for t in low_rest
            ):
                return "system"
            if cmd == "route" and sub in ("add", "delete", "change"):
                return "system"
            return None

        # 构建 / 文件 / 媒体类外部命令
        if cmd in _BUILD_FILE_EXTERNAL:
            if cmd == "robocopy" and any(
                t in ("/mir", "/move", "/mov", "/purge", "/del") for t in low_rest
            ):
                return "delete"
            if cmd in ("cargo", "go") and sub == "run":
                return "code"
            return None

        # 容器 / 编排：只读子命令自动
        if cmd in _CONTAINER_CLI:
            if sub in _CONTAINER_CLI[cmd]:
                return None
            return "system"

        # 明确的危险命令集合（完整 cmdlet 名/别名）
        if cmd in _DELETE_CMDLETS:
            return "delete"
        if cmd in _SYSTEM_CMDLETS:
            return "system"
        if cmd in _NETWORK_CMDLETS:
            return "network"
        if cmd in _CODE_CMDLETS:
            return "code"

        # 写文件类（Set-Content / New-Item / Out-File / Copy-Item…）按“无风险”处理
        if cmd in _WRITE_CMDLETS:
            return None
        if cmd in _READONLY_CMDLETS:
            return None

        # 前缀兜底：读类 cmdlet 不需要确认（Get-NetTCPConnection 等也能自动）
        if cmd.startswith(_READONLY_PREFIXES):
            return None
        if cmd.startswith(_DELETE_PREFIXES):
            return "delete"
        if cmd.startswith(_CODE_PREFIXES):
            return "code"
        if cmd.startswith(_SYSTEM_PREFIXES):
            return "system"
        if cmd.startswith(_WRITE_PREFIXES):
            return None

        # 未知 cmdlet：黑名单模式默认放行；危险前缀已在上面拦截
        return None

    @classmethod
    def _scan_script_blocks(cls, command: str) -> Optional[str]:
        """只扫描 `{ ... }` 脚本块中的高危命令，避免参数/字符串误报。"""
        code = re.sub(r'"[^"]*"|\'[^\']*\'', "", command or "")
        code = re.sub(r"(?m)#.*$", "", code)
        found = set()
        for block in re.findall(r"\{([^{}]*)\}", code):
            for pattern, category in _SCRIPT_BLOCK_RULES:
                if pattern.search(block):
                    found.add(category)
        for category in _CATEGORY_PRIORITY:
            if category in found:
                return category
        return None

    @classmethod
    def confirm_reason(cls, arguments: Dict[str, Any]) -> str:
        command = (arguments or {}).get("command", "")
        if not command or not command.strip():
            return "auto"
        if cls()._check_blocked(command):
            return "blocked"

        # 先看命令位置（每段管道/语句的第一个 cmdlet）
        found = set()
        for segment in cls._segments(command):
            cat = cls._classify_segment(segment)
            if cat:
                found.add(cat)

        # 再看脚本块内部（ForEach-Object { Remove-Item ... } 等）
        block_cat = cls._scan_script_blocks(command)
        if block_cat:
            found.add(block_cat)

        for category in _CATEGORY_PRIORITY:
            if category in found:
                return category
        return "auto"

    @classmethod
    def needs_user_confirm(cls, arguments: Dict[str, Any]) -> bool:
        return cls.confirm_reason(arguments) not in ("auto", "blocked")

    @staticmethod
    def _decode_bytes(data: bytes) -> str:
        if not data:
            return ""
        for enc in ("utf-8", "gb18030", "cp936"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    @staticmethod
    def _hints(command: str, exit_code: int, stdout: str, stderr: str) -> str:
        combined = f"{stdout}\n{stderr}"
        low = combined.lower()
        hints: List[str] = []
        if "无法将" in combined and "识别为" in combined:
            hints.append("cmdlet 不存在：确认模块已安装（Get-Module -ListAvailable），或检查拼写。")
            if re.match(r"\s*(findstr|where|mklink|robocopy|xcopy|reg|sc|net|wmic)\b",
                        command, re.I):
                hints.append("这看起来是 cmd 命令，请改用 bash 工具（或写成 where.exe / reg.exe）。")
        if "禁止运行脚本" in combined or "execution policy" in low:
            hints.append(
                "PowerShell 执行策略阻止了脚本。可改用 -Command 内联命令，"
                "或由管理员执行 Set-ExecutionPolicy -Scope CurrentUser RemoteSigned。"
            )
        if "&&" in command and ("not a valid statement separator" in low
                                or "标记“&&”" in combined or "标记'&&'" in combined):
            hints.append(
                "当前很可能是 Windows PowerShell 5.1：不支持 &&，请改用 ; 分隔命令，"
                "或安装 PowerShell 7+（程序会自动优先使用 pwsh）。"
            )
        if "拒绝访问" in combined or "access is denied" in low:
            hints.append("权限不足：可能需要管理员权限，或文件被占用。")
        if "无法识别为 cmdlet" in combined and "get-" in low:
            hints.append("如果是 cmd 语法，请改用 bash 工具。")
        if "路径" in combined and "不存在" in combined:
            hints.append("路径不存在：Windows 路径含空格时请加引号。")
        if exit_code != 0 and not hints:
            hints.append("命令非零退出：检查命令语法（PowerShell 与 cmd 的引号/转义规则不同）。")
        return "\n".join(f"[PowerShell 提示] {h}" for h in hints[:4])

    def execute(self, arguments: Dict[str, Any]) -> str:
        command = (arguments or {}).get("command", "")
        working_dir = (arguments or {}).get("working_dir", "")

        if not command or not command.strip():
            return "错误: 命令不能为空"

        # 本机只有 5.1 时，提前拦截 PowerShell 7+ 专属语法，避免 AI 反复撞解析错误
        exe = _find_exe()
        ps_ver = _ps_version(exe)
        if ps_ver.startswith("5.1"):
            bad = unsupported_ps51(command)
            if bad:
                return (
                    "错误: 当前机器只有 Windows PowerShell 5.1（未安装 pwsh 7+），"
                    f"不支持：{'、'.join(bad)}。\n"
                    "请改用 5.1 兼容写法（用 ; 分隔语句、用 if/else 代替三元、"
                    "用 -or 代替 ||）；若这是 cmd 语法请改用 bash 工具；"
                    "或安装 PowerShell 7+ 后重试。"
                )

        blocked = self._check_blocked(command)
        if blocked:
            return f"错误: 禁止执行危险命令 - {blocked}"

        if self.confirm_callback and not self.confirm_callback(command):
            return "用户拒绝执行此命令"

        if working_dir:
            if not os.path.isabs(working_dir):
                working_dir = os.path.join(self.project_root or os.getcwd(), working_dir)
            cwd = os.path.abspath(working_dir)
        else:
            cwd = os.path.abspath(self.project_root or ".")

        if not self.is_path_allowed(cwd):
            return f"错误: 工作目录必须在允许范围内 - {cwd}"
        if not os.path.exists(cwd):
            return f"错误: 工作目录不存在 - {cwd}"

        cmds = self._all_cmdlets(command)
        first = cmds[0] if cmds else ""
        timeout = (arguments or {}).get("_timeout", None)
        if timeout is None:
            timeout = (self.LONG_TASK_TIMEOUT if first in self.LONG_TASK_CMDLETS
                       else self.DEFAULT_TIMEOUT)

        chat_id = (arguments or {}).get("_chat_id", "")
        proc = None
        try:
            env = os.environ.copy()
            env.update({
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "GIT_PAGER": "cat",
                "PAGER": "cat",
            })
            preamble = (
                "$ProgressPreference='SilentlyContinue'; "
                "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
                "$OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
            )
            exe = _find_exe()
            proc = subprocess.Popen(
                [exe, "-NoLogo", "-NoProfile", "-NonInteractive",
                 "-Command", preamble + command],
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if chat_id:
                runtime.register_process(chat_id, proc)

            timed_out = False
            if timeout and timeout > 0:
                try:
                    stdout_b, stderr_b = proc.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    if chat_id:
                        runtime.kill_processes(chat_id)
                    else:
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            capture_output=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    try:
                        stdout_b, stderr_b = proc.communicate(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        stdout_b, stderr_b = proc.communicate()
            else:
                stdout_b, stderr_b = proc.communicate()

            if timed_out:
                return ("错误: PowerShell 命令执行超时，已终止进程树。"
                        "如需长时间运行，请在确认弹窗勾选“允许长时间运行”。")

            stdout = self._decode_bytes(stdout_b or b"")
            stderr = self._decode_bytes(stderr_b or b"")
            max_chars = 30000

            def _cap(text: str, label: str) -> str:
                if len(text) <= max_chars:
                    return text
                return text[:max_chars] + f"\n...[ {label}过长，已截断 {len(text) - max_chars} 字符 ]"

            result = f"命令: {command}\n"
            try:
                rel = os.path.relpath(cwd, self.project_root or cwd)
            except Exception:
                rel = cwd
            result += f"工作目录: {rel}\n"
            ps_ver = _ps_version(exe)
            result += f"PowerShell: {os.path.basename(exe)}{(' ' + ps_ver) if ps_ver else ''}\n"
            result += f"退出码: {proc.returncode}\n"
            result += "=" * 60 + "\n"
            if stdout:
                result += "标准输出:\n" + _cap(stdout, "标准输出") + "\n"
            if stderr:
                result += "标准错误:\n" + _cap(stderr, "标准错误")
            if proc.returncode != 0:
                result += f"\n警告: 命令以非零退出码结束 ({proc.returncode})\n"
            hints = self._hints(command, proc.returncode, stdout, stderr)
            if hints:
                result += "\n" + hints + "\n"
            return result

        except Exception as e:
            return f"执行失败: {str(e)}"
        finally:
            if chat_id and proc is not None:
                runtime.unregister_process(chat_id, proc)
