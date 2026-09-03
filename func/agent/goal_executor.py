"""
GoalExecutor - 目标驱动异步执行器
基于渐进式软限制的多轮工具调用管理,替代 main.py 中的内联循环

v2 变更：
  - 工具执行改到线程池(asyncio.to_thread)，不再阻塞事件循环
  - moderate/dangerous 工具执行前进入“用户确认”门控（协议标记 \\x05）
  - 支持执行中途用户点“停止”时给工具注入停止信号、杀进程树
  - 每完成一轮即增量保存 chat.json（断连/刷新最多丢当前半轮）
"""
import asyncio
import json
import os
import uuid
from typing import Dict, Any, List, Callable, Optional

from func.tools import runtime as tool_runtime


def _write_chat_file(chat_file: str, messages: List[Dict[str, Any]]) -> None:
    """原子写入 chat.json（tmp + os.replace）"""
    if not chat_file:
        return
    try:
        os.makedirs(os.path.dirname(chat_file), exist_ok=True)
        tmp = chat_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(messages, f, ensure_ascii=False, indent=2)
        os.replace(tmp, chat_file)
    except Exception:
        pass


# 确认请求的元信息，用于生成前端弹窗内容
def _describe_confirm(tool_name: str, args_str: str) -> str:
    try:
        args = json.loads(args_str) if isinstance(args_str, str) else args_str
    except Exception:
        args = {}
    if tool_name == "bash" and args.get("command"):
        return args["command"]
    if args.get("file_path") or args.get("path"):
        return f"{tool_name} -> {args.get('file_path') or args.get('path')}"
    return f"{tool_name} {args_str}"


class GoalExecutor:
    """
    异步目标驱动执行器 - 管理多轮工具调用循环
    无轮次限制，AI 自行决定何时结束
    """

    # 限制参数（已禁用轮次限制）
    MAX_ITERATIONS = 999       # 安全上限，远高于正常使用范围

    def __init__(
        self,
        tools_port,
        tool_registry,
        tool_executor,
        chat_id: str = "",
        chat_file: str = "",
    ):
        self.tools_port = tools_port
        self.tool_registry = tool_registry
        self.tool_executor = tool_executor
        self.chat_id = chat_id or ""
        self.chat_file = chat_file or ""
        self.result = {}  # 执行结果, 调用方在 async for 结束后读取
        # 停止信号线程事件（工具可感知）
        self._stop_event = None
    async def execute(
        self,
        messages: List[Dict[str, Any]],
        system_msg: Dict[str, str],
        tools: List[Dict[str, Any]],
        model: str,
        max_tokens: int,
        temperature: float,
        thinking_level: str = "high",
        should_stop: Callable[[], bool] = None,
        chat_file: str = "",
        confirm_enabled: bool = True,
    ) -> Dict[str, Any]:
        """
        异步执行多轮工具调用循环, 流式 yield 协议标记

        协议标记:
        - \\x01 + text: thinking内容
        - \\x02 + text: 正文内容
        - \\x03 + JSON: 工具调用信息 {id,name,arguments}
        - \\x04 + JSON: 工具执行结果 {id,content}
        - \\x05 + JSON: 需要用户确认 {req_id, tool, args_preview, permission, allow_long}

        Returns:
            {
                "stopped": bool,      # 是否被用户停止
                "tool_calls": int,    # 总工具调用轮数
                "iterations": int,    # 实际迭代次数
            }
        """
        if should_stop is None:
            should_stop = lambda: False
        if chat_file:
            self.chat_file = chat_file

        # 每轮生成开始：重置该 chat 的停止事件（新建）
        self._stop_event = None
        if self.chat_id:
            tool_runtime.reset_stop(self.chat_id)

        iteration = 0
        tool_round = 0
        stopped = False

        try:
            while iteration < self.MAX_ITERATIONS:
                if should_stop():
                    stopped = True
                    break

                iteration += 1

                # ═══ 调用AI ═══
                current_messages = [system_msg] + messages

                queue = asyncio.Queue()
                async for item in self._call_ai(
                    queue=queue,
                    messages=current_messages,
                    tools=tools,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    thinking_level=thinking_level,
                    should_stop=should_stop,
                ):
                    yield item
                result = self._ai_result

                # 检查停止信号
                if should_stop():
                    stopped = True
                    partial = result.get("content", "")
                    if partial:
                        messages.append({"role": "assistant", "content": partial})
                        if result.get("thinking"):
                            messages[-1]["thinking"] = result["thinking"]
                            messages[-1]["reasoning_content"] = result["thinking"]
                    break

                # ═══ 处理AI响应 ═══
                if result["tool_calls"]:
                    tool_round += 1

                    tool_messages = []
                    for tc in result["tool_calls"]:
                        fn = tc.get("function", {})
                        tcid = tc.get("id") or str(uuid.uuid4())[:8]
                        name = fn.get("name", "unknown")
                        args_str = fn.get("arguments", "")

                        # yield \x03: 工具调用信息（含 id，前端按 id 精确配对结果）
                        yield "\x03" + json.dumps({
                            "id": tcid,
                            "name": name,
                            "arguments": args_str
                        }, ensure_ascii=False)

                        # 解析参数
                        try:
                            args = json.loads(args_str) if isinstance(args_str, str) and args_str.strip() else {}
                        except json.JSONDecodeError:
                            args = {}

                        # ── 确认门控 ──
                        tool = self.tool_registry.get(name) if self.tool_registry else None
                        permission = getattr(tool, "permission", "safe") if tool else "safe"
                        decision = {"action": "allow", "timeout_seconds": None}

                        auto = confirm_enabled and self.chat_id and tool_runtime.is_auto_approved(self.chat_id, name)
                        need_confirm = False
                        if confirm_enabled and self.chat_id and not auto and tool is not None:
                            _need_fn = getattr(tool, "needs_user_confirm", None)
                            if callable(_need_fn):
                                try:
                                    need_confirm = bool(_need_fn(args))
                                except Exception:
                                    need_confirm = True
                        if need_confirm:
                            req_id = str(uuid.uuid4())
                            preview = _describe_confirm(name, args_str)
                            future = tool_runtime.new_confirm_future(self.chat_id, req_id)
                            long_cmd = (name == "bash")
                            yield "\x05" + json.dumps({
                                "req_id": req_id,
                                "chat_id": self.chat_id,
                                "tool": name,
                                "permission": permission,
                                "args_preview": preview[:4000],
                                "allow_long": long_cmd,
                            }, ensure_ascii=False)
                            decision = await self._await_decision(future, should_stop)
                            # 处理“本次会话信任此工具”
                            if isinstance(decision, dict) and decision.get("remember") in ("tool", "chat"):
                                tool_runtime.set_auto_approve(self.chat_id, name)

                        # 注入运行时上下文
                        if self.chat_id:
                            args["_chat_id"] = self.chat_id
                        if self._stop_event is None and self.chat_id:
                            self._stop_event = tool_runtime.get_stop_event(self.chat_id)
                        if self._stop_event is not None:
                            args["_stop_event"] = self._stop_event

                        action = decision.get("action", "allow") if isinstance(decision, dict) else "allow"
                        # 用户选择长时间运行/超时无限制 → bash 不设硬超时
                        if action in ("allow_long", "allow"):
                            if action == "allow_long":
                                args["_timeout"] = None
                            elif decision.get("timeout_seconds") not in (None, ""):
                                try:
                                    args["_timeout"] = int(decision["timeout_seconds"])
                                except (TypeError, ValueError):
                                    pass

                        if action == "reject":
                            reason = decision.get("reason", "") if isinstance(decision, dict) else ""
                            content = (f"用户拒绝了工具 {name} 的执行"
                                       + (f"（原因: {reason}）" if reason else "")
                                       + "。请向用户说明需要此操作的原因，或改用允许范围内的其他方式。")
                        else:
                            # allow / allow_long 走同一执行路径
                            if should_stop():
                                stopped = True
                                content = "用户已停止生成，工具未执行。"
                            else:
                                if self._stop_event is not None:
                                    self._stop_event.clear()
                                content = await asyncio.to_thread(self._execute_tool_sync, name, args)

                        if should_stop():
                            stopped = True

                        # yield \x04: 工具执行结果（含 tool_call_id）
                        yield "\x04" + json.dumps({
                            "id": tcid,
                            "content": content[:50000]
                        }, ensure_ascii=False)

                        tool_messages.append({
                            "role": "tool",
                            "tool_call_id": tcid,
                            "name": name,
                            "content": content[:30000]
                        })

                        if stopped:
                            break

                    # 添加到消息历史
                    assistant_msg = {
                        "role": "assistant",
                        "content": result["content"],
                        "tool_calls": result["tool_calls"]
                    }
                    if result.get("thinking"):
                        assistant_msg["thinking"] = result["thinking"]
                        # Preserved Thinking 模型（kimi-k2.7-code/k3、deepseek-reasoner 等）
                        # 要求回传 reasoning_content，否则下一轮会丢失思考上下文
                        assistant_msg["reasoning_content"] = result["thinking"]
                    messages.append(assistant_msg)
                    messages.extend(tool_messages)

                    # 增量落盘（整轮完成）
                    if self.chat_file:
                        await asyncio.to_thread(_write_chat_file, self.chat_file, list(messages))

                    if stopped:
                        break
                    continue
                else:
                    # API 调用失败：错误已通过 callback 透传，不要再追加空消息/fallback
                    if result.get("finish_reason") == "error":
                        break

                    # 无工具调用 → 最终响应
                    if not result["content"].strip() and tool_round == 0:
                        # 首轮就无内容：直接追加一条提示，不产生空 assistant 消息
                        fallback = "[AI思考后未产出内容，请重试]" if result.get("thinking") else "[AI未给出回复，请重试]"
                        messages.append({"role": "assistant", "content": fallback})
                        yield "\x02" + fallback
                    else:
                        messages.append({"role": "assistant", "content": result["content"]})
                        if result.get("thinking"):
                            messages[-1]["thinking"] = result["thinking"]
                            messages[-1]["reasoning_content"] = result["thinking"]
                    if self.chat_file:
                        await asyncio.to_thread(_write_chat_file, self.chat_file, list(messages))
                    break
        finally:
            # 无论正常结束 / 停止 / 断连，都清理该 chat 的进程与待确认项
            if self.chat_id:
                tool_runtime.kill_processes(self.chat_id)
                tool_runtime.cancel_confirm_by_chat(self.chat_id)

        # 将结果存入实例属性 (async generator不能用return带值)
        self.result = {
            "stopped": stopped,
            "tool_calls": tool_round,
            "iterations": iteration,
        }

    async def _await_decision(self, future, should_stop):
        """等待前端确认，直到用户决策 / 用户停止 / 断连。
        不设超时：确认弹窗未收到回复就一直等待（断连/停止由 cancel_confirm_by_chat 置 reject 释放）。"""
        while True:
            if future.done():
                return future.result()
            if should_stop():
                return {"action": "reject", "reason": "用户停止了生成"}
            await asyncio.sleep(0.2)

    def _execute_tool_sync(self, name: str, args: Dict[str, Any]) -> str:
        """在线程中执行工具（registry.execute 为同步实现）"""
        return self.tool_executor.registry.execute(name, args) if self.tool_executor else f"错误: 工具执行器不可用"

    async def _call_ai(
        self,
        queue: asyncio.Queue,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        model: str,
        max_tokens: int,
        temperature: float,
        thinking_level: str,
        should_stop: Callable[[], bool],
    ) -> Dict[str, Any]:
        """
        调用AI, 将同步的chat_with_tools桥接到asyncio Queue,
        由回调函数将thinking/content标记推入queue,
        返回AI调用结果Dict
        """
        def callback(event_type, data):
            if event_type == "thinking":
                queue.put_nowait("\x01" + data)
            elif event_type == "content":
                queue.put_nowait("\x02" + data)
            elif event_type == "error":
                # 错误信息必须透传，否则前端只看到空回复，真实报错被吞掉
                queue.put_nowait("\x02" + data)

        loop = asyncio.get_event_loop()

        bg_task = loop.run_in_executor(
            None,
            lambda: self.tools_port.chat_with_tools(
                messages=messages,
                tools=tools if tools else None,
                callback=callback,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                thinking_level=thinking_level,
                stop_check=should_stop,
            )
        )

        # 实时流式输出: 轮询queue直到后台任务完成
        try:
            while not bg_task.done():
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.1)
                    if item is not None:
                        yield item
                except asyncio.TimeoutError:
                    continue

            # 清空队列中剩余项
            queue.put_nowait(None)
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.5)
                    if item is None:
                        break
                    yield item
                except asyncio.TimeoutError:
                    if bg_task.done():
                        break
                    continue

            # 通过实例属性传递AI调用结果 (async generator不能用return带值)
            self._ai_result = bg_task.result()
        except asyncio.CancelledError:
            # 断连/生成器被提前关闭：置位工具停止信号，让子进程/长任务尽快退出
            if self.chat_id:
                tool_runtime.set_stop(self.chat_id)
            raise
