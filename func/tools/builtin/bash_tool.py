"""
bash 工具 - 执行 Windows 命令（cmd.exe，白名单 + 用户确认）

安全策略（三档式，保持原有权限思想不变）：
  1. 硬性拒绝（不弹窗）：磁盘级/不可逆命令 format/mkfs/dd/fdisk，
     以及删除系统盘根目录、fork bomb、抹除引导/卷影等组合。
  2. 需用户确认（弹窗）：删除文件/目录、下载/联网、安装/卸载包、
     系统级高危、执行任意代码等。
     写文件/解压/ffmpeg 输出等普通文件操作与 write/edit 工具一样自动执行。
  3. 自动执行：白名单内的本地只读/常规开发命令（dir/type/findstr/git status/
     ffprobe/pip list/gcc --version/dotnet build / echo > file / tar -xf 等）。

Windows 11 专项优化：
  - 每次执行前 chcp 65001，并注入 PYTHONUTF8 / PYTHONIOENCODING，
    避免中文输出乱码；
  - 输出按 UTF-8 → GB18030 回退解码，兼容未走 UTF-8 的旧程序；
  - 直接以参数数组调用 cmd，不做 shell=True 字符串拼接，避免引号/注入问题；
  - 退出码 9009 / “不是内部或外部命令”给出 PATH、App Execution Alias、
    winget 安装等针对性提示；
  - 超时后按进程树 taskkill，防止残留子进程。
"""
import os
import re
import shlex
import subprocess
from typing import Any, Callable, Dict, List, Optional

from ..base import BaseTool
from .. import runtime

# cmd 的命令分隔符（切段用）
_CMD_SEP = re.compile(r"(?i)\s*(?:&&|\|\||[&|])\s*")

# 去掉可执行文件后缀
_EXE_SUFFIXES = (".exe", ".cmd", ".bat", ".com", ".ps1", ".sh")

# 只读子命令（包管理器 / 服务 / 注册表等）
_READONLY_SUBCMDS = {
    "list", "show", "view", "info", "search", "ls", "outdated", "query",
    "status", "version", "help", "config", "source", "env", "doctor",
    "check", "why", "explain", "tree", "depends",
}
_READONLY_FLAGS = {"-v", "-V", "--version", "-h", "--help", "--help-all", "help", "/?"}
_PKG_READONLY_SUBCMDS = _READONLY_SUBCMDS | {"which", "prefix", "cache"}


class BashTool(BaseTool):
    """Shell 命令执行工具（Windows cmd.exe）"""

    name = "bash"
    description = (
        "执行 Windows cmd 命令（cmd.exe）。仅允许白名单内的命令；删除/下载/安装/"
        "执行脚本/系统高危命令会在执行前请求用户确认，并展示风险明细。"
        "需要 PowerShell 语法（Get-ChildItem、Remove-Item 等）时请改用 powershell 工具。"
    )
    permission = "dangerous"

    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "要执行的 cmd 命令（Windows 语法，不要用 PowerShell cmdlet）"
            },
            "working_dir": {
                "type": "string",
                "description": "命令执行的工作目录(默认项目根目录)"
            }
        },
        "required": ["command"]
    }

    # ── 白名单：命令名精确匹配（.exe/.cmd 等后缀会去掉）──────────
    ALLOWED_COMMANDS = [
        # 查看 / 导航
        "ls", "dir", "pwd", "cd", "chdir", "cat", "type", "more", "head", "tail",
        "find", "where", "which", "grep", "findstr", "tree", "sort", "uniq",
        "wc", "sed", "awk", "fc", "comp", "clip", "chcp", "title", "color",
        "prompt", "pause", "timeout", "choice", "cls", "exit", "echo", "print",
        "set", "path", "assoc", "ftype", "ver", "vol", "date", "time",
        "whoami", "hostname", "md",
        # 网络诊断（只读）
        "ping", "tracert", "tracert6", "pathping", "nslookup", "ipconfig",
        "netstat", "getmac", "arp", "route", "telnet", "curl", "wget",
        "systeminfo", "msinfo32", "driverquery", "tasklist", "quser", "query",
        "gpresult", "klist", "openfiles", "sc", "reg", "wmic", "netsh",
        # 文件 / 目录
        "mkdir", "md", "rmdir", "rd", "del", "erase", "rm", "deltree",
        "copy", "cp", "move", "mv", "ren", "rename", "xcopy", "robocopy",
        "mklink", "attrib", "compact", "expand", "replace", "cipher",
        "takeown", "icacls", "cacls", "subst", "pushd", "popd", "mountvol",
        "fsutil", "certutil", "wusa", "msiexec",
        # 归档 / 压缩
        "tar", "gzip", "7z", "unzip", "rar", "unrar", "xz", "zip",
        # Python 生态
        "python", "python3", "py", "pip", "pip3", "conda", "poetry", "uv",
        "pytest", "pyinstaller", "nuitka", "pyarmor", "virtualenv", "venv",
        # Node.js 生态
        "node", "npm", "npx", "yarn", "pnpm", "bun", "tsc", "eslint", "vite",
        "webpack", "rollup", "esbuild", "prettier", "jest", "mocha", "ts-node",
        "next", "nuxt", "deno",
        # Git / GitHub
        "git", "gh",
        # 编译 / 构建
        "gcc", "g++", "clang", "clang++", "cl", "link", "rc", "make",
        "mingw32-make", "cmake", "ninja", "meson", "bazel", "go", "rustc",
        "cargo", "java", "javac", "jar", "mvn", "mvnw", "gradle", "gradlew",
        "dotnet", "msbuild", "nuget", "csc", "vbc", "fsc",
        # 音视频 / 图像
        "ffmpeg", "ffprobe", "ffplay", "magick", "convert", "identify",
        "sox", "yt-dlp",
        # 数据库 / 容器 / 编排
        "mysql", "psql", "sqlite3", "redis-cli", "mongosh",
        "docker", "docker-compose", "podman", "kubectl", "helm",
        # Windows 11 常用
        "winget", "choco", "scoop", "powershell", "pwsh", "cmd", "start",
        "explorer", "control", "resmon", "perfmon", "regedit", "shutdown",
        "reboot", "powercfg", "bcdedit", "diskpart", "sfc", "dism", "chkdsk",
        "schtasks", "taskkill", "tskill", "runas", "cmdkey", "gpupdate",
        "logoff", "msg", "verifier", "ssh", "scp", "sftp", "ftp", "tftp",
        "nc", "if", "for", "call", "goto", "shift",
    ]

    # 硬性拒绝（磁盘级/不可逆）：无论参数如何都直接拒绝，不提供确认。
    BLOCKED_COMMANDS = {"format", "mkfs", "dd", "fdisk"}

    # 组合危险模式（正则, 说明）
    DANGEROUS_PATTERNS = [
        (re.compile(r":\(\s*\)\s*\{"), "fork bomb"),
        (re.compile(r"(?i)diskpart[^\n]*\bclean\b"), "diskpart clean（抹除磁盘分区）"),
        (re.compile(r"(?i)bcdedit[^\n]*/delete"), "bcdedit /delete（删除引导项）"),
        (re.compile(r"(?i)vssadmin[^\n]*delete\s+shadows"), "删除卷影副本"),
        (re.compile(r"(?i)wbadmin[^\n]*delete"), "删除 Windows 备份"),
        (re.compile(r"(?i)cipher[^\n]*/w"), "cipher /w（擦除磁盘空闲空间）"),
    ]

    # ── 需确认分类 ─────────────────────────────────────────────
    CONFIRM_DELETE = {"del", "erase", "rm", "rd", "rmdir", "deltree"}

    CONFIRM_NET = {
        "curl", "wget", "certutil", "ssh", "scp", "sftp", "ftp", "tftp",
        "nc", "yt-dlp",
    }
    GIT_NET_SUBCMDS = {"clone", "fetch", "pull", "push", "remote", "submodule", "ls-remote"}
    GIT_DANGEROUS_ARGS = {
        "clean": ("-f", "-fd", "-fdx", "-x"),
        "reset": ("--hard",),
        "checkout": ("--", "."),
        "restore": ("--source",),
    }

    CONFIRM_PKG = {
        "pip", "pip3", "conda", "poetry", "uv", "npm", "yarn", "pnpm",
        "bun", "npx", "winget", "choco", "scoop", "nuget", "dotnet", "cargo",
        "go", "apt", "apt-get",
    }

    CONFIRM_SYS = {
        "shutdown", "reboot", "poweroff", "su", "sudo", "passwd", "useradd",
        "userdel", "usermod", "groupadd", "kill", "pkill", "taskkill",
        "tskill", "sc", "reg", "net", "netsh", "schtasks", "powercfg",
        "bcdedit", "diskpart", "sfc", "dism", "chkdsk", "cipher", "takeown",
        "icacls", "cacls", "attrib", "mklink", "mountvol", "fsutil", "wusa",
        "msiexec", "regedit", "runas", "cmdkey", "gpupdate", "logoff", "msg",
        "subst", "verifier", "explorer",
    }

    # 执行任意代码 / 嵌套 shell
    CONFIRM_CODE = {
        "python", "python3", "py", "node", "deno", "powershell", "pwsh",
        "cmd", "start", "mshta", "rundll32", "regsvr32", "cscript",
        "wscript", "java", "if", "for", "call", "goto",
    }
    CODE_READONLY_FLAGS = {"-v", "-V", "--version", "-h", "--help", "--help-all", "/?"}

    # 写文件 / 覆盖类（避免 AI 静默覆盖源码）
    CONFIRM_WRITE = {"magick", "unzip", "rar", "unrar", "tar", "7z", "compress", "expand"}

    # 音频视频编码：确认（会写文件）
    CONFIRM_EXTRA = {"ffmpeg", "convert", "sox"}

    CONFIRM_READONLY = {
        "mysql", "psql", "sqlite3", "redis-cli", "mongosh", "docker",
        "docker-compose", "podman", "kubectl", "helm",
    }
    DOCKER_READONLY_SUBCMDS = {
        "ps", "images", "logs", "inspect", "info", "version", "stats", "top",
        "port", "history", "events", "diff", "wait", "search", "list", "get",
        "describe", "config", "show", "env",
    }

    DEFAULT_TIMEOUT = 30
    LONG_TASK_TIMEOUT = 900

    LONG_TASK_COMMANDS = {
        "curl", "wget", "pip", "pip3", "conda", "npm", "npx", "yarn",
        "pnpm", "bun", "python", "python3", "py", "ffmpeg", "ffprobe",
        "git", "docker", "mysql", "psql", "gcc", "g++", "clang", "cl",
        "make", "mingw32-make", "cmake", "ninja", "cargo", "dotnet",
        "msbuild", "uv", "pytest", "unzip", "tar", "7z", "winget",
    }

    def __init__(self, project_root: str = "",
                 confirm_callback: Optional[Callable[[str], bool]] = None):
        super().__init__(project_root)
        self.confirm_callback = confirm_callback

    # ─────────────────────────────────────────────
    # 解析工具
    # ─────────────────────────────────────────────

    @staticmethod
    def _clean_cmd_name(tok: str) -> str:
        """从 token 提取命令名(basename + 去扩展名 + 小写)"""
        tok = (tok or "").strip().strip('"').strip("'")
        if not tok:
            return ""
        name = os.path.basename(tok).lower()
        for suf in _EXE_SUFFIXES:
            if name.endswith(suf):
                name = name[: -len(suf)]
                break
        return name

    @staticmethod
    def _split_statements(command: str) -> List[List[str]]:
        """将 cmd 命令按 & / && / || / | 切分为若干子命令(tokens 列表)。"""
        lex = shlex.shlex(command, posix=False)
        lex.whitespace_split = True
        lex.commenters = ""
        try:
            toks = list(lex)
        except Exception:
            toks = command.split()

        statements: List[List[str]] = []
        cur: List[str] = []
        for t in toks:
            if t in ("&", "&&", "||", "|"):
                if cur:
                    statements.append(cur)
                    cur = []
                continue
            cur.append(t)
        if cur:
            statements.append(cur)
        return statements

    @staticmethod
    def _extract_main_cmd(tokens: List[str]) -> str:
        """取一段子命令的主命令名"""
        for t in tokens:
            if t in ("<", ">", ">>", "2>", "2>>", "1>", "1>>"):
                continue
            if t.startswith((">", "2>", "1>", "<")):
                continue
            return BashTool._clean_cmd_name(t)
        return ""

    @staticmethod
    def _first_subcmd(rest: List[str]) -> Optional[str]:
        """从剩余参数中取第一个“非开关”token 当作子命令（如 pip 的 install/list）"""
        for t in rest:
            low = t.lower()
            if low.startswith("-") or low.startswith("/"):
                continue
            return low
        return None

    @staticmethod
    def _args_without_redirects(tokens: List[str]) -> List[str]:
        out = []
        for t in tokens[1:]:
            if t in ("<", ">", ">>", "2>", "2>>", "1>", "1>>"):
                continue
            if re.match(r"^\d?>>?$", t) or re.match(r"^\d?<\d?$", t):
                continue
            out.append(t)
        return out

    # ── 组合危险判定 ──────────────────────────────────────────

    @staticmethod
    def _is_root_target(target: str) -> bool:
        t = (target or "").strip().strip('"').strip("'").replace("/", "\\")
        if not t:
            return False
        low = t.lower()
        if low in ("\\", "*", "\\*", "/*"):
            return True
        if re.fullmatch(r"[a-zA-Z]:\\?", t):
            return True
        if re.fullmatch(r"[a-zA-Z]:\\\*", t):
            return True
        roots = (
            "%systemdrive%", "%systemroot%", "%windir%", "%userprofile%",
            "c:\\windows", "c:\\windows\\", "c:\\users", "c:\\program files",
            "c:\\program files (x86)", "c:\\programdata",
        )
        return low in roots

    def _check_blocked(self, command: str) -> Optional[str]:
        """返回被拦截的原因字符串；None 表示未命中。"""
        for pat, desc in self.DANGEROUS_PATTERNS:
            if pat.search(command):
                return desc

        statements = self._split_statements(command)
        if not statements:
            return None

        # PowerShell 风格的根目录递归删除（即使误投到 cmd 也要拦）
        if re.search(
            r"(?i)(remove-item|\bri\b|\bdel\b|\brm\b)[^\n]*"
            r"(?:-recurse|-r\b|/s\b)[^\n]*"
            r"(?:[a-z]:\\(?:\s|$|\*)|%systemdrive%|%systemroot%)",
            command,
        ):
            return "递归删除系统盘/系统目录"

        for st in statements:
            name = self._extract_main_cmd(st)
            if not name:
                continue
            if name in self.BLOCKED_COMMANDS:
                return name

            if name in ("rm", "del", "erase", "rmdir", "rd", "deltree"):
                args = [a.lower().strip('"').strip("'") for a in st[1:]]
                flags = {a for a in args if a.startswith(("-", "/"))}
                recursive = bool(flags & {"-r", "-rf", "-fr", "/s", "/t"}) or name == "deltree"
                force = bool(flags & {"-f", "-rf", "-fr", "/f", "/q"}) or name == "deltree"
                # 注意：根路径 "/" 本身以 / 开头，不能先按“开关”过滤掉
                root_target = any(self._is_root_target(t) for t in st[1:])
                wildcard_root = any(
                    re.fullmatch(r"[a-zA-Z]:\\\*.*", (t or "").strip().strip('"').strip("'"))
                    for t in st[1:]
                )
                if root_target and (recursive or force or wildcard_root or name == "deltree"):
                    return f"{name} 删除根目录/盘符（不可逆）"
        return None

    # ── 确认分类 ──────────────────────────────────────────────

    @classmethod
    def confirm_reason(cls, arguments: Dict[str, Any]) -> str:
        """
        返回整条命令的确认类别：
          "auto"    - 自动执行（白名单内，无需确认）
          "blocked" - 硬性拒绝（execute 阶段会报错，无需弹窗）
          其它      - 需用户确认（delete/network/package/system/code）
        """
        command = (arguments or {}).get("command", "")
        if not command or not command.strip():
            return "auto"
        if cls()._check_blocked(command):
            return "blocked"

        for st in cls._split_statements(command):
            if not st:
                continue
            name = cls._clean_cmd_name(st[0])
            if not name:
                continue
            rest = cls._args_without_redirects(st)
            rest_low = [t.lower().strip('"').strip("'") for t in rest]
            sub = cls._first_subcmd(rest)

            # 1) 删除
            if name in cls.CONFIRM_DELETE:
                return "delete"

            # 2) 下载 / 联网
            if name in cls.CONFIRM_NET:
                # certutil -hashfile 是只读校验
                if name == "certutil" and rest_low and rest_low[0] in ("-hashfile", "/hashfile"):
                    continue
                return "network"
            if name == "git":
                if sub in cls.GIT_NET_SUBCMDS:
                    return "network"
                for danger_sub, flags in cls.GIT_DANGEROUS_ARGS.items():
                    if sub == danger_sub and any(f in rest_low for f in flags):
                        return "delete" if danger_sub == "clean" else "system"
                continue

            # 3) 包管理（只读查询 / 常规 run/test 自动）
            if name in cls.CONFIRM_PKG:
                if name == "dotnet" and sub in ("build", "test", "publish", "pack", "restore"):
                    continue
                if name in ("go", "cargo") and sub in ("build", "test", "check", "bench"):
                    continue
                if name in ("npm", "pnpm", "yarn", "bun") and sub in ("run", "test", "start"):
                    continue
                if sub in _PKG_READONLY_SUBCMDS and not any(
                    t.startswith("-") and t not in ("--version", "-v") for t in rest_low[1:]
                ):
                    continue
                if sub is None and rest and all(t in _READONLY_FLAGS for t in rest_low):
                    continue
                return "package"

            # 4) 容器/数据库（只读查看自动）
            if name in cls.CONFIRM_READONLY:
                if sub in cls.DOCKER_READONLY_SUBCMDS:
                    continue
                return "system"

            # 5) 系统级高危
            if name in cls.CONFIRM_SYS:
                # 只读查询子命令仍自动
                if name in ("sc", "reg", "net", "schtasks", "wmic", "fsutil") and sub in _READONLY_SUBCMDS:
                    continue
                if name == "attrib" and not any(t.startswith(("+", "-")) for t in rest_low):
                    continue
                if name == "netsh" and sub in ("show", "dump", "help"):
                    continue
                if name == "powercfg" and sub in ("query", "list", "help", "?"):
                    continue
                if name == "bcdedit" and "/enum" in rest_low:
                    continue
                if name == "dism" and any("/get-" in t or "/online" in t for t in rest_low) \
                        and not any("/add-" in t or "/remove-" in t or "/enable-" in t
                                    or "/disable-" in t or "/cleanup-image" in t for t in rest_low):
                    continue
                if name == "sfc" and any("/verifyonly" in t or "/scannow" in t for t in rest_low) \
                        and "/scannow" not in rest_low:
                    continue
                return "system"

            # 6) 输出重定向 / 写文件
            if name in cls.CONFIRM_WRITE:
                if name in ("tar", "7z", "unzip", "rar", "unrar"):
                    join = " ".join(rest_low)
                    if name == "tar":
                        # -x 解压 / -c 创建归档都会写文件；-t 列表只读
                        if not re.search(r"(^|\s)-?[a-z]*(?:x|c)", join):
                            continue
                    if name == "7z" and sub not in ("x", "e", "a"):
                        continue
                    if name == "unzip":
                        if any(t.startswith("-") and ("l" in t or t == "-v") for t in rest_low):
                            continue
                    if name in ("rar", "unrar") and sub not in ("x", "e", "a"):
                        continue
                if name == "expand" and "/f:" in " ".join(rest_low):
                    continue
                # 写文件/解压/图片处理与 write/edit 工具一样直接执行
                continue

            if name == "robocopy":
                join = " ".join(rest_low)
                if any(f in join for f in ("/mir", "/move", "/mov", "/purge", "/del")):
                    return "delete"
                continue
            if name in ("copy", "cp", "move", "mv", "xcopy", "ren", "rename"):
                # 目标覆盖是常规开发操作，保持自动；删除/镜像才确认
                continue

            # 7) 执行任意代码：普通脚本/程序自动，内联代码/嵌套 shell 才确认
            if name in cls.CONFIRM_CODE:
                if rest and all(t in cls.CODE_READONLY_FLAGS for t in rest_low):
                    continue
                if name in ("python", "python3", "py", "node", "deno"):
                    if any(t in ("-c", "--command", "-e", "--eval") for t in rest_low):
                        return "code"
                    continue
                if name == "java":
                    # java -version / -jar / -cp 都是普通程序启动
                    continue
                if name in ("powershell", "pwsh", "cmd"):
                    if any(t.startswith(("-command", "-c", "-encodedcommand", "/c"))
                           for t in rest_low):
                        return "code"
                    continue
                if name == "start":
                    return "code"
                return "code"

            # 8) 长编解码 / 图片处理
            if name in cls.CONFIRM_EXTRA:
                if name in ("ffmpeg", "ffprobe") and rest and not any(
                    t in ("-i",) or t.startswith("-i") for t in rest_low
                ) and any(t in ("-version", "-h", "-help", "-hide_banner") for t in rest_low):
                    continue
                # convert 在 Windows 上可能是磁盘文件系统转换工具，保留确认；
                # ffmpeg / sox 只是写输出文件，按普通文件写入处理。
                if name == "convert":
                    return "system"
                continue
        return "auto"

    @classmethod
    def needs_user_confirm(cls, arguments: Dict[str, Any]) -> bool:
        """采用“三档式”判定：硬拒不弹窗；确认类弹窗；其余自动。"""
        return cls.confirm_reason(arguments) not in ("auto", "blocked")

    # ─────────────────────────────────────────────
    # 输出解码 / 提示
    # ─────────────────────────────────────────────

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
    def _win_hints(command: str, exit_code: int, stdout: str, stderr: str) -> str:
        combined = f"{stdout}\n{stderr}"
        low = combined.lower()
        hints: List[str] = []

        if exit_code == 9009 or "不是内部或外部命令" in combined or "is not recognized" in low:
            cmd = (command.strip().split() or ["该命令"])[0]
            hints.append(
                f"`{cmd}` 未安装或不在 PATH。可先执行 `where {cmd}` 检查；"
                f"Windows 11 可用 `winget install <包名>` 安装。"
            )
            if cmd.lower() in ("python", "python3", "py"):
                hints.append(
                    "若弹出 Microsoft Store，说明是 App Execution Alias 占位："
                    "设置 → 应用 → 高级应用设置 → 应用执行别名，关闭 python.exe/py.exe，"
                    "或在命令中改用完整路径（如 env\\python.exe）。"
                )
        if "拒绝访问" in combined or "access is denied" in low:
            hints.append("权限不足：检查文件是否只读/被占用，或需要以管理员身份运行。")
        if "系统找不到指定的路径" in combined or "cannot find the path" in low:
            hints.append("路径不存在或含未转义空格：Windows 路径请用双引号包住。")
        if "无法将" in combined and "cmdlet" in combined:
            hints.append("这是 PowerShell 语法，bash 工具使用 cmd.exe；请改用 powershell 工具。")
        if "文件名、目录名或卷标语法不正确" in combined:
            hints.append("路径语法错误：检查盘符、冒号与引号；cmd 中不要用 / 开头的 Linux 路径。")
        if "另一个程序正在使用此文件" in combined or "being used by another process" in low:
            hints.append("文件被占用：先关闭相关程序/进程再重试。")
        if "不是有效的 Win32 应用程序" in combined:
            hints.append("可执行文件与系统架构不匹配（32/64 位或损坏）。")
        if "此命令需要管理员" in combined or "elevation" in low:
            hints.append("该命令需要管理员权限；AI 会话无法自动提权。")
        return "\n".join(f"[Windows 提示] {h}" for h in hints[:4])

    # ─────────────────────────────────────────────
    # 执行
    # ─────────────────────────────────────────────

    def execute(self, arguments: Dict[str, Any]) -> str:
        """执行 shell 命令"""
        command = (arguments or {}).get("command", "")
        working_dir = (arguments or {}).get("working_dir", "")

        if not command or not command.strip():
            return "错误: 命令不能为空"

        blocked = self._check_blocked(command)
        if blocked:
            return f"错误: 禁止执行危险命令 - {blocked}"

        statements = self._split_statements(command)
        for st in statements:
            main_cmd = self._extract_main_cmd(st)
            if not main_cmd:
                continue
            if main_cmd not in self.ALLOWED_COMMANDS:
                hint = ""
                if re.match(r"^[A-Z][a-zA-Z]+-[A-Z][a-zA-Z]+$", st[0].strip('"')):
                    hint = "\n这看起来是 PowerShell 命令，请改用 powershell 工具。"
                return (
                    f"错误: 命令 '{main_cmd}' 不在白名单内{hint}\n"
                    f"如需执行其他命令,请在UI中手动确认"
                )

        # 用户确认(如有回调，兼容旧调用方)
        if self.confirm_callback:
            if not self.confirm_callback(command):
                return "用户拒绝执行此命令"

        # 工作目录：working_dir > 加载文件夹(project_root) > 项目根
        if working_dir:
            if not os.path.isabs(working_dir):
                base = self.project_root or os.getcwd()
                working_dir = os.path.join(base, working_dir)
            cwd = os.path.abspath(working_dir)
        else:
            cwd = os.path.abspath(self.project_root or ".")

        if not self.is_path_allowed(cwd):
            return f"错误: 工作目录必须在允许范围内 - {cwd}"
        if not os.path.exists(cwd):
            return f"错误: 工作目录不存在 - {cwd}"

        stmts = self._split_statements(command)
        cmd_first = self._extract_main_cmd(stmts[0]) if stmts else ""
        timeout = (arguments or {}).get("_timeout", None)
        if timeout is None:
            timeout = (self.LONG_TASK_TIMEOUT if cmd_first in self.LONG_TASK_COMMANDS
                       else self.DEFAULT_TIMEOUT)

        chat_id = (arguments or {}).get("_chat_id", "")
        proc = None
        try:
            env = os.environ.copy()
            env.update({
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONLEGACYWINDOWSSTDIO": "0",
                "PYTHONUNBUFFERED": "1",
                "GIT_PAGER": "cat",
                "PAGER": "cat",
                "TERM": "dumb",
            })

            # chcp 65001 仅影响当前 cmd 进程；输出再按 UTF-8/GB18030 回退解码。
            # 注意：必须走 shell=True（cmd /c "<command>"）而不是把命令作为
            # 独立 argv 传给 cmd /c——后者在命令含引号时会被 cmd 吞掉参数。
            if os.name == "nt":
                full_command = f'chcp 65001>nul & {command}'
            else:
                full_command = command
            proc = subprocess.Popen(
                full_command,
                cwd=cwd,
                shell=True,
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

            stdout = self._decode_bytes(stdout_b or b"")
            stderr = self._decode_bytes(stderr_b or b"")

            if timed_out:
                hint = ("命令执行超时，如需长时间运行，请在确认弹窗中勾选"
                        "“允许长时间运行”后再让 AI 重试。"
                        if timeout < self.LONG_TASK_TIMEOUT else
                        f"命令执行超时(>{timeout}秒)。")
                return f"错误: 命令执行超时，已终止进程树。{hint}"

            # 控制回传体积，避免单条命令撑爆上下文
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
            result += f"退出码: {proc.returncode}\n"
            result += "=" * 60 + "\n"

            if stdout:
                result += "标准输出:\n" + _cap(stdout, "标准输出") + "\n"
            if stderr:
                result += "标准错误:\n" + _cap(stderr, "标准错误")
            if proc.returncode != 0:
                result += f"\n警告: 命令以非零退出码结束 ({proc.returncode})\n"

            hints = self._win_hints(command, proc.returncode, stdout, stderr)
            if hints:
                result += "\n" + hints + "\n"
            return result

        except Exception as e:
            return f"执行失败: {str(e)}"
        finally:
            if chat_id and proc is not None:
                runtime.unregister_process(chat_id, proc)
