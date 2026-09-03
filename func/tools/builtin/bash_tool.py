"""
bash 工具 - 执行cmd命令(白名单 + 用户确认)
安全策略（三档式）：
  1. 硬性拒绝（不弹窗）：仅磁盘级/不可逆命令 format/mkfs/dd/fdisk；
     以及组合危险模式（rm -rf 根目录、fork bomb）。
  2. 需用户确认（弹窗）：凡“删除文件/目录、下载/联网、安装/卸载包、
     系统级高危、执行任意代码(python/node 脚本)”等一律确认后执行。
  3. 自动执行：本地只读/常规操作（dir/type/findstr/copy/mv/echo/git status/
     python -V/pip list/docker ps 等），不逐条询问。
  其余：白名单外命令仍直接拒绝；工作目录仍限定在允许范围内。
"""
import os
import re
import shlex
import subprocess
from typing import Dict, Any, Callable, Optional, List

from ..base import BaseTool
from .. import runtime

# cmd 的命令分隔符（切段用）
_CMD_SEP = re.compile(r"(?i)\s*(?:&&|\|\||[&|])\s*")

# 去掉可执行文件后缀
_EXE_SUFFIXES = (".exe", ".cmd", ".bat", ".com", ".ps1", ".sh")


class BashTool(BaseTool):
    """Shell命令执行工具"""

    name = "bash"
    description = "执行cmd命令（Windows下为cmd.exe）。仅允许白名单内的安全命令,危险命令会被拒绝；下载/安装/执行脚本等高风险命令执行前会请求确认。"
    permission = "dangerous"

    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "要执行的cmd命令"
            },
            "working_dir": {
                "type": "string",
                "description": "命令执行的工作目录(默认项目根目录)"
            }
        },
        "required": ["command"]
    }

    # 白名单: 允许执行的命令(按命令名精确匹配)
    ALLOWED_COMMANDS = [
        # 查看命令
        "ls", "dir", "pwd", "cd",
        "cat", "type", "more", "head", "tail",
        "find", "where", "which",
        "grep", "findstr",
        "tree",
        "sort", "uniq", "wc", "sed", "awk",
        # 文件操作
        "mkdir", "rmdir",
        # 删除类命令：一律需用户确认后执行（见 CONFIRM_DELETE）
        "del", "erase", "rm", "rd", "deltree",
        "cp", "copy",
        "mv", "move",
        # 系统信息
        "echo", "print",
        "date", "time",
        "whoami", "hostname",
        # 系统级高危命令：允许“用户确认后执行”（自动执行会被 needs_user_confirm 拦截）
        "shutdown", "reboot", "poweroff",
        "su", "sudo", "passwd", "useradd", "userdel", "usermod", "groupadd",
        "kill", "pkill", "taskkill",
        # Python相关
        "python", "python3", "py",
        "pip", "pip3",
        "conda", "poetry", "uv", "pytest",
        # Node.js相关
        "node", "npm", "npx", "yarn", "pnpm", "bun",
        "tsc", "eslint", "vite",
        # Git命令
        "git",
        # 编译/构建工具
        "gcc", "g++", "make", "cmake",
        "go", "rustc", "cargo", "java", "javac", "dotnet",
        # 音视频处理
        "ffmpeg", "ffprobe",
        # 图像处理
        "magick", "convert",
        # 数据库客户端
        "mysql", "psql", "sqlite3", "redis-cli",
        # 容器
        "docker",
        # 其他
        "curl", "wget",
        "tar", "gzip", "7z", "unzip", "rar", "xz",
    ]

    # 硬性拒绝（磁盘级/不可逆）：无论参数如何都直接拒绝，不提供确认。
    # 其余原“黑名单”命令（shutdown/sudo/del/rm/taskkill 等）已降级为
    # “需用户确认后执行”（见下方 CONFIRM_* 分类，且已加入白名单）。
    BLOCKED_COMMANDS = {
        "format", "mkfs", "dd", "fdisk",
    }

    # 组合危险模式：(正则, 说明)
    DANGEROUS_PATTERNS = [
        (re.compile(r":\(\s*\)\s*\{"), "fork bomb"),
    ]

    # 判定为“潜在长任务”的命令（下载/安装/编解码/数据库等），默认给更长超时
    LONG_TASK_COMMANDS = {
        "curl", "wget", "pip", "pip3", "conda", "npm", "npx", "yarn",
        "pnpm", "bun", "python", "python3", "py", "ffmpeg", "ffprobe",
        "git", "docker", "mysql", "psql", "gcc", "g++", "make", "cmake",
        "cargo", "dotnet", "uv", "pytest", "unzip", "tar", "7z",
    }

    # ================================================================
    # “需用户确认”分类（三档式中的“确认”档）
    #   命中以下任一分类 → 弹窗确认；否则（白名单内且非硬拒）自动执行。
    # ================================================================

    # A. 删除文件/目录：一律确认（无论单文件还是递归）
    CONFIRM_DELETE = {"del", "erase", "rm", "rd", "rmdir", "deltree"}

    # B. 下载 / 联网（有外部副作用）
    CONFIRM_NET = {"curl", "wget"}
    #    git 仅在“联网写/拉取”子命令时确认，本地只读(status/log/diff…)自动
    GIT_NET_SUBCMDS = {"clone", "fetch", "pull", "push", "remote", "submodule"}

    # C. 安装 / 卸载 / 包管理（联网 + 改动环境）
    CONFIRM_PKG = {"pip", "pip3", "conda", "poetry", "uv", "npm", "yarn", "pnpm", "bun", "npx"}
    #    这些命令的“只读查询”子命令自动执行，其余(install/uninstall/run…)确认
    PKG_READONLY_SUBCMDS = {"list", "show", "view", "info", "search", "ls", "outdated"}
    READONLY_FLAGS = {"-v", "-V", "--version", "-h", "--help", "help"}

    # D. 系统级高危（原本黑名单，降级为“确认后执行”）
    CONFIRM_SYS = {
        "shutdown", "reboot", "poweroff",
        "su", "sudo", "passwd", "useradd", "userdel", "usermod", "groupadd",
        "kill", "pkill", "taskkill",
    }

    # E. 执行任意代码（python/node 等）：仅“只读版本/帮助”自动，其余确认
    CONFIRM_CODE = {"python", "python3", "py", "node"}
    CODE_READONLY_FLAGS = {"-v", "-V", "--version", "-h", "--help", "--help-all"}

    # 沿用原有“确认”策略的其它工具命令（数据库写/长编解码）
    CONFIRM_EXTRA = {"mysql", "psql", "ffmpeg"}

    # 容器：只读查看自动，拉取/运行/构建/删除等确认
    DOCKER_READONLY_SUBCMDS = {
        "ps", "images", "logs", "inspect", "info", "version", "stats",
        "top", "port", "history", "events", "diff", "wait", "search",
    }

    DEFAULT_TIMEOUT = 30          # 普通命令
    LONG_TASK_TIMEOUT = 900       # 长任务(下载/安装等)

    def __init__(self, project_root: str = "", confirm_callback: Optional[Callable[[str], bool]] = None):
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
        # 硬拒/组合危险模式：不会执行，也就无需先弹窗
        if cls()._check_blocked(command):
            return "blocked"
        for st in cls._split_statements(command):
            if not st:
                continue
            name = cls._clean_cmd_name(st[0])
            if not name:
                continue
            # 过滤重定向标记(< > 2> 1> 等)
            rest = [t for t in st[1:]
                    if not (t in ("<", ">", ">>", "2>", "2>>", "1>", "1>>") or ">" in t or "<" in t)]

            # A. 删除文件/目录：一律确认
            if name in cls.CONFIRM_DELETE:
                return "delete"
            # B. 下载/联网
            if name in cls.CONFIRM_NET:
                return "network"
            if name == "git":
                if cls._first_subcmd(rest) in cls.GIT_NET_SUBCMDS:
                    return "network"
                continue
            # C. 安装/卸载/包管理（只读查询自动）
            if name in cls.CONFIRM_PKG:
                sub = cls._first_subcmd(rest)
                if sub is not None and sub in cls.PKG_READONLY_SUBCMDS:
                    continue
                if sub is None and rest and all(t.lower() in cls.READONLY_FLAGS for t in rest):
                    continue
                return "package"
            # 容器：只读查看自动，其余确认
            if name == "docker":
                if cls._first_subcmd(rest) in cls.DOCKER_READONLY_SUBCMDS:
                    continue
                return "system"
            # D. 系统级高危：一律确认
            if name in cls.CONFIRM_SYS:
                return "system"
            # E. 执行任意代码：仅只读版本/帮助自动，脚本/-c/-m/REPL 均确认
            if name in cls.CONFIRM_CODE:
                if rest and all(t.lower() in cls.CODE_READONLY_FLAGS for t in rest):
                    continue
                return "code"
            # 沿用确认策略：数据库写 / 长编解码
            if name in cls.CONFIRM_EXTRA:
                return "system"
        return "auto"

    @classmethod
    def needs_user_confirm(cls, arguments: Dict[str, Any]) -> bool:
        """
        是否需要在执行前请求用户确认？
        采用“三档式”判定：硬拒不弹窗；确认类(删除/联网/包管理/高危/任意代码)弹窗；
        其余白名单内的只读/常规命令自动执行。
        """
        return cls.confirm_reason(arguments) not in ("auto", "blocked")

    def _check_blocked(self, command: str) -> Optional[str]:
        """返回被拦截的原因字符串；None 表示未命中"""
        lower = command.lower()
        for pat, desc in self.DANGEROUS_PATTERNS:
            if pat.search(command):
                return desc

        statements = self._split_statements(command)
        if not statements:
            return None

        for st in statements:
            name = self._extract_main_cmd(st)
            if not name:
                continue
            if name in self.BLOCKED_COMMANDS:
                return name

            # rm -rf 根目录 / 通配根目录 / deltree 盘符根 等（其余删除行为走“用户确认”）
            if name in ("rm", "del", "erase", "rmdir", "rd", "deltree"):
                args = [a.lower() for a in st[1:]]
                flags = {a for a in args if a.startswith(("-", "/"))}
                recursive = bool(flags & {"-r", "-rf", "-fr", "/s", "/q", "/t"}) or name == "deltree"
                force = bool(flags & {"-f", "-rf", "-fr", "/f", "/q"}) or name == "deltree"
                targets = [a for a in args if not a.startswith(("-", "/"))]
                root_target = any(
                    t in ("/", "/*", "\\", "\\*", "*")
                    or re.match(r"^[a-zA-Z]:[\\/]?\*?$", t)
                    for t in targets
                )
                if root_target and ((name == "rm" and recursive) or (recursive and force)):
                    return f"{name} 递归删除根目录/盘符"
        return None

    # ─────────────────────────────────────────────
    # 执行
    # ─────────────────────────────────────────────

    def execute(self, arguments: Dict[str, Any]) -> str:
        """执行shell命令"""
        command = arguments.get("command", "")
        working_dir = arguments.get("working_dir", "")

        # 1. 命令非空检查
        if not command or not command.strip():
            return "错误: 命令不能为空"

        # 2. 危险命令检查（词法级）
        blocked = self._check_blocked(command)
        if blocked:
            return f"错误: 禁止执行危险命令 - {blocked}"

        # 3. 白名单检查（每一段子命令的主命令都必须在白名单内）
        statements = self._split_statements(command)
        for st in statements:
            main_cmd = self._extract_main_cmd(st)
            if not main_cmd:
                continue
            if main_cmd not in self.ALLOWED_COMMANDS:
                return (
                    f"错误: 命令 '{main_cmd}' 不在白名单内\n"
                    f"允许的命令: {', '.join(self.ALLOWED_COMMANDS[:10])}...\n"
                    f"如需执行其他命令,请在UI中手动确认"
                )

        # 4. 用户确认(如有回调，兼容旧调用方)
        if self.confirm_callback:
            if not self.confirm_callback(command):
                return "用户拒绝执行此命令"

        # 5. 设置工作目录：working_dir > 加载文件夹(project_root) > 项目根
        if working_dir:
            if not os.path.isabs(working_dir):
                base = self.project_root or os.getcwd()
                working_dir = os.path.join(base, working_dir)
            cwd = os.path.abspath(working_dir)
        else:
            cwd = os.path.abspath(self.project_root or ".")

        # 路径验证
        if not self.is_path_allowed(cwd):
            return f"错误: 工作目录必须在允许范围内 - {cwd}"

        if not os.path.exists(cwd):
            return f"错误: 工作目录不存在 - {cwd}"

        # 6. 超时判定（内部参数 _timeout：executor 根据用户确认结果注入）
        #    None = 不设上限(用户选择长时间运行)；0 等同不设
        stmts = self._split_statements(command)
        cmd_first = self._extract_main_cmd(stmts[0]) if stmts else ""
        timeout = arguments.get("_timeout", None)
        if timeout is None:
            if cmd_first in self.LONG_TASK_COMMANDS:
                timeout = self.LONG_TASK_TIMEOUT
            else:
                timeout = self.DEFAULT_TIMEOUT

        # 7. 执行命令
        proc = None
        chat_id = arguments.get("_chat_id", "")
        try:
            # Windows下使用cmd.exe
            if os.name == "nt":
                full_command = f'cmd /c "{command}"'
            else:
                full_command = command

            proc = subprocess.Popen(
                full_command,
                cwd=cwd,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if chat_id:
                runtime.register_process(chat_id, proc)

            if timeout and timeout > 0:
                try:
                    stdout, stderr = proc.communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    runtime.kill_processes(chat_id) if chat_id else proc.kill()
                    hint = ("命令执行超时，如需长时间运行，请在确认弹窗中勾选“允许长时间运行”后再让AI重试。"
                            if timeout < self.LONG_TASK_TIMEOUT else
                            f"命令执行超时(>{timeout}秒)。")
                    return f"错误: 命令执行超时，已终止进程。{hint}"
            else:
                stdout, stderr = proc.communicate()

            # 格式化输出
            result = f"命令: {command}\n"
            result += f"工作目录: {os.path.relpath(cwd, self.project_root or cwd)}\n"
            result += f"退出码: {proc.returncode}\n"
            result += "=" * 60 + "\n"

            if stdout:
                result += "标准输出:\n"
                result += stdout
                result += "\n"

            if stderr:
                result += "标准错误:\n"
                result += stderr

            if proc.returncode != 0:
                result += f"\n警告: 命令以非零退出码结束 ({proc.returncode})\n"

            return result

        except Exception as e:
            return f"执行失败: {str(e)}"
        finally:
            if chat_id and proc is not None:
                runtime.unregister_process(chat_id, proc)
