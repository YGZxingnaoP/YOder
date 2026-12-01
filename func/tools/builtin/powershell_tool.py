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

# 语句分隔：; 换行 && ||（管道不拆，管道两侧都检查）
_SEGMENT_RE = re.compile(r"(?:\r?\n|;|&&|\|\|)")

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
        "优先使用 PowerShell 7+（pwsh），未安装则使用 Windows 自带的 PowerShell 5.1；"
        "只读 cmdlet 自动执行；删除、写文件、系统修改、下载、执行脚本等会先请求用户确认并展示风险。"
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
    def confirm_reason(cls, arguments: Dict[str, Any]) -> str:
        command = (arguments or {}).get("command", "")
        if not command or not command.strip():
            return "auto"
        if cls()._check_blocked(command):
            return "blocked"

        # 输出重定向 / tee 也是写文件
        if re.search(r"(?<![0-9&\\-])>{1,2}(?![&>])", command):
            return "write"

        cmds = cls._all_cmdlets(command)
        if not cmds:
            return "system"

        # 任何位置出现危险 cmdlet 都要确认（防止
        # Get-ChildItem | ForEach-Object { Remove-Item $_ } 这类绕过）
        low = command.lower()

        def _contains(names) -> bool:
            for n in names:
                if len(n) < 2:
                    continue
                if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", low):
                    return True
            return False

        if _contains(_NETWORK_CMDLETS) or any(c in _NETWORK_CMDLETS for c in cmds):
            return "network"
        if _contains(_DELETE_CMDLETS) or any(c in _DELETE_CMDLETS for c in cmds):
            return "delete"
        if _contains(_CODE_CMDLETS) or any(c in _CODE_CMDLETS for c in cmds):
            return "code"
        if _contains(_SYSTEM_CMDLETS) or any(c in _SYSTEM_CMDLETS for c in cmds):
            return "system"
        if _contains(_WRITE_CMDLETS) or any(c in _WRITE_CMDLETS for c in cmds):
            return "write"

        # 全为只读 cmdlet 才自动执行
        if all(c in _READONLY_CMDLETS for c in cmds):
            return "auto"
        return "system"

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
