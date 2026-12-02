"""
AgentWorker - 非 HTTP 场景下的 Agent 便捷封装

注意：Web 服务使用 func.api.chat_routes + GoalExecutor 的异步流式接口。
本类只是给脚本/旧调用方一个同步入口，内部仍然复用同一套工具与端口。
"""
import asyncio
from typing import Any, Dict, List, Optional, Callable

from func.agent.goal_executor import GoalExecutor
from func.agent.prompts import build_system_prompt, list_workspace_root
from func.chatbot.platforms import DEFAULT_GOOGLE_MODE, get_label, resolve_model
from func.chatbot.tools_port_factory import ToolsPortFactory
from func.tools.executor import ToolExecutor
from func.tools.registry import ToolRegistry


class AgentWorker:
    """Agent 工作器 - 统一管理新旧两种模式（同步包装）"""

    def __init__(self, config: Dict[str, Any],
                 progress_callback: Optional[Callable[[str, str], None]] = None):
        self.config = config
        self.progress_callback = progress_callback

        project_root = config.get("project_root", "")
        self.tool_registry = ToolRegistry(project_root=project_root)
        self._register_builtin_tools()
        self.tool_executor = ToolExecutor(self.tool_registry)

        platform = config.get("platform", "阿里")
        mode = config.get("google_api_mode", DEFAULT_GOOGLE_MODE)
        model = resolve_model(platform, config.get("model"), mode)
        api_key = (config.get("api_keys", {}) or {}).get(platform, "")
        self.tools_port = ToolsPortFactory.create(
            platform=platform, api_key=api_key,
            base_url=config.get("google_base_url") or None,
            google_mode=mode,
        )
        self.platform = platform
        self.model = model

        self.goal_executor = GoalExecutor(
            tools_port=self.tools_port,
            tool_registry=self.tool_registry,
            tool_executor=self.tool_executor,
        )

        self.legacy_chain = config.get("legacy_chain", False)

    def _register_builtin_tools(self):
        from func.tools.builtin import (
            ReadTool, ViewImageTool, WriteTool, EditTool, GlobTool, GrepTool,
            BashTool, PowerShellTool, WebSearchTool, WebBrowseTool,
            EdgeCheckTool, TodoListTool,
        )
        for cls in (ReadTool, ViewImageTool, WriteTool, EditTool, GlobTool,
                    GrepTool, BashTool, PowerShellTool, WebSearchTool,
                    WebBrowseTool, EdgeCheckTool, TodoListTool):
            self.tool_registry.register(cls)

    def process_message(self, user_message: str,
                        messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        """同步执行一轮对话（会一直跑到 AI 不再调用工具）。"""
        if self.legacy_chain:
            return self._process_legacy(user_message, messages)
        return self._process_goal_driven(user_message, messages)

    def _process_goal_driven(self, user_message: str,
                             messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        msgs = list(messages) + [{"role": "user", "content": user_message}]
        try:
            from func.tools.builtin.powershell_tool import detect_powershell
            ps_info = detect_powershell()
        except Exception:
            ps_info = ""
        system_msg = {
            "role": "system",
            "content": build_system_prompt(
                os_info="Windows",
                project_root=self.tool_registry.project_root or ".",
                tools_enabled=True,
                platform_label=get_label(self.platform),
                model=self.model,
                ps_info=ps_info,
                root_listing=list_workspace_root(self.tool_registry.project_root or "."),
            ),
        }

        async def _run():
            chunks = []
            async for item in self.goal_executor.execute(
                messages=msgs,
                system_msg=system_msg,
                tools=self.tool_registry.get_schemas(),
                model=self.model,
                max_tokens=self.config.get("max_tokens", 65536),
                temperature=self.config.get("temperature", 0.7),
                thinking_level=self.config.get("thinking_level", "high"),
            ):
                if isinstance(item, str) and item.startswith("\x02"):
                    chunks.append(item[1:])
            return "".join(chunks), self.goal_executor.result

        content, result = asyncio.run(_run())
        return {
            "content": content,
            "tool_calls": result.get("tool_calls", 0),
            "mode": "goal_driven",
            "iterations": result.get("iterations", 0),
            "completed": not result.get("stopped", False),
            "todolist": self.get_todolist(),
        }

    def _process_legacy(self, user_message: str,
                        messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        msgs = list(messages) + [{"role": "user", "content": user_message}]
        result = self.tools_port.chat_with_tools(
            messages=msgs,
            tools=[],
            callback=(lambda et, d: self.progress_callback(et, d)) if self.progress_callback else None,
            model=self.model,
            max_tokens=self.config.get("max_tokens", 65536),
            temperature=self.config.get("temperature", 0.7),
        )
        return {
            "content": result.get("content", ""),
            "tool_calls": [],
            "mode": "legacy_chain",
            "todolist": [],
        }

    def toggle_legacy_mode(self, enabled: bool = None):
        self.legacy_chain = (not self.legacy_chain) if enabled is None else bool(enabled)
        self.config["legacy_chain"] = self.legacy_chain

    def _todo_tool(self):
        return self.tool_registry.get("todolist")

    def get_todolist(self) -> List[Dict[str, Any]]:
        tool = self._todo_tool()
        return tool.get_tasks() if tool and hasattr(tool, "get_tasks") else []

    def check_completion(self) -> Dict[str, Any]:
        tool = self._todo_tool()
        if tool and hasattr(tool, "check_completion"):
            return tool.check_completion()
        return {"completed": True, "progress": 0}
