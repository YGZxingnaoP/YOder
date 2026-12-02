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
from func.tools.risk import build_confirm_payload
from func.chatbot.vision import strip_images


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
        save_callback=None,
    ):
        self.tools_port = tools_port
        self.tool_registry = tool_registry
        self.tool_executor = tool_executor
        self.chat_id = chat_id or ""
        self.chat_file = chat_file or ""
        self.save_callback = save_callback
        self.result = {}  # 执行结果, 调用方在 async for 结束后读取
        # 停止信号线程事件（工具可感知）
        self._stop_event = None

    def _persist(self, messages: List[Dict[str, Any]]) -> None:
        """落盘：优先用上层回调（保留被裁剪的完整历史），否则直接写 chat_file。"""
        # 工具加载的图片以隐藏 user 消息形式存在于 API 上下文中，
        # 但不写入 chat.json（避免 base64 膨胀历史）。
        clean = [m for m in messages if not (isinstance(m, dict) and m.get("_synthetic"))]
        if self.save_callback:
            try:
                self.save_callback(clean)
                return
            except Exception:
                pass
        if self.chat_file:
            _write_chat_file(self.chat_file, clean)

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
        - \\x05 + JSON: 需要用户确认 {req_id, tool, args_preview, risk, permission, allow_long}
        - \\x07 + JSON: TODOLIST 进度 {tasks:[...]}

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

        self.result = {"stopped": False, "tool_calls": 0, "iterations": 0}
        self._ai_result = {}
        self._vision_fallback_notified = False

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

                # 图片视觉回退：只在模型/接口明确不支持图片时发生。
                # 后续轮次去掉图片块，避免每轮都重试并重复提示。
                if (result.get("provider_extra") or {}).get("vision_fallback") \
                        and not self._vision_fallback_notified:
                    self._vision_fallback_notified = True
                    messages[:] = strip_images(messages)
                    yield "\x02" + "\n\n> 当前模型不支持图片输入，已自动回退为文本模式。\n"

                # 检查停止信号
                if should_stop():
                    stopped = True
                    partial = result.get("content", "")
                    if partial:
                        messages.append({"role": "assistant", "content": partial})
                        if result.get("thinking"):
                            messages[-1]["thinking"] = result["thinking"]
                            messages[-1]["reasoning_content"] = result["thinking"]
                        extra = result.get("provider_extra")
                        if isinstance(extra, dict) and extra:
                            messages[-1].update(extra)
                    break

                # ═══ 处理AI响应 ═══
                if result.get("tool_calls"):
                    tool_round += 1
                    tool_messages = []
                    followup_images = []
                    calls = result["tool_calls"]

                    for tc in calls:
                        fn = tc.get("function", {}) or {}
                        # 修复：把自动生成的 id 写回 tc，否则 assistant.tool_calls 与
                        # tool.tool_call_id 不一致，下一轮会 400。
                        tcid = tc.get("id") or f"call_{uuid.uuid4().hex[:8]}"
                        tc["id"] = tcid
                        name = fn.get("name", "unknown")
                        args_str = fn.get("arguments", "")

                        # yield \x03: 工具调用信息（含 id，前端按 id 精确配对结果）
                        yield "\x03" + json.dumps({
                            "id": tcid,
                            "name": name,
                            "arguments": args_str
                        }, ensure_ascii=False)

                        # 解析参数（参数损坏时不要假装成功：明确告知模型）
                        args_error = None
                        try:
                            args = json.loads(args_str) if isinstance(args_str, str) and args_str.strip() else {}
                            if not isinstance(args, dict):
                                raise ValueError("arguments 必须是 JSON 对象")
                        except Exception:
                            args = {}
                            args_error = "工具参数不是合法 JSON 对象"

                        # ── 确认门控 ──
                        tool = self.tool_registry.get(name) if self.tool_registry else None
                        permission = getattr(tool, "permission", "safe") if tool else "safe"
                        decision = {"action": "allow", "timeout_seconds": None}

                        auto = (confirm_enabled and self.chat_id and
                                tool_runtime.is_auto_approved(self.chat_id, name, args))
                        need_confirm = False
                        if (confirm_enabled and self.chat_id and not auto and
                                tool is not None and args_error is None):
                            _need_fn = getattr(tool, "needs_user_confirm", None)
                            if callable(_need_fn):
                                try:
                                    need_confirm = bool(_need_fn(args))
                                except Exception:
                                    need_confirm = True
                        if need_confirm:
                            req_id = str(uuid.uuid4())
                            category = None
                            reason_fn = getattr(tool, "confirm_reason", None)
                            if callable(reason_fn):
                                try:
                                    category = reason_fn(args)
                                except Exception:
                                    category = None
                            payload = build_confirm_payload(name, args, args_str,
                                                            category=category)
                            future = tool_runtime.new_confirm_future(self.chat_id, req_id)
                            long_cmd = name in ("bash", "powershell")
                            yield "\x05" + json.dumps({
                                "req_id": req_id,
                                "chat_id": self.chat_id,
                                "tool": name,
                                "permission": permission,
                                "args_preview": payload.get("preview", "")[:4000],
                                "risk": payload.get("risk", {}),
                                "allow_long": long_cmd,
                            }, ensure_ascii=False)
                            decision = await self._await_decision(
                                future, should_stop, req_id
                            )

                            # 会话内信任：shell 只能“信任这一条命令”，
                            # 绝不允许一次允许就放行后续所有命令。
                            if isinstance(decision, dict):
                                remember = (decision.get("remember") or "").strip()
                                if remember == "command" and long_cmd:
                                    tool_runtime.set_auto_approve(
                                        self.chat_id, name, args, scope="command"
                                    )
                                elif remember == "tool" and not long_cmd:
                                    tool_runtime.set_auto_approve(
                                        self.chat_id, name, scope="tool"
                                    )

                        # 注入运行时上下文
                        if self.chat_id:
                            args["_chat_id"] = self.chat_id
                        if self._stop_event is None and self.chat_id:
                            self._stop_event = tool_runtime.get_stop_event(self.chat_id)
                        if self._stop_event is not None:
                            args["_stop_event"] = self._stop_event

                        action = "reject"
                        if isinstance(decision, dict):
                            candidate = decision.get("action") or "reject"
                            if candidate in ("allow", "allow_long"):
                                action = candidate
                        if action not in ("allow", "allow_long"):
                            action = "reject"

                        if args_error:
                            content = f"错误: {args_error}。请重新生成合法的工具参数。"
                        elif action == "reject":
                            reason = decision.get("reason", "") if isinstance(decision, dict) else ""
                            content = (f"用户拒绝了工具 {name} 的执行"
                                       + (f"（原因: {reason}）" if reason else "")
                                       + "。请向用户说明需要此操作的原因，或改用允许范围内的其他方式。")
                        elif should_stop():
                            stopped = True
                            content = "用户已停止生成，工具未执行。"
                        else:
                            # allow / allow_long 走同一执行路径
                            if action == "allow_long":
                                args["_timeout"] = None
                            elif isinstance(decision, dict) and decision.get("timeout_seconds") not in (None, ""):
                                try:
                                    args["_timeout"] = int(decision["timeout_seconds"])
                                except (TypeError, ValueError):
                                    pass
                            if self._stop_event is not None:
                                self._stop_event.clear()
                            content = await asyncio.to_thread(
                                self._execute_tool_sync, name, args
                            )

                        if should_stop():
                            stopped = True

                        # view_image：图片不塞进 tool 文本，而是在 tool 结果之后
                        # 追加一条隐藏 user 多模态消息，供下一轮模型查看。
                        if name == "view_image" and tool is not None:
                            img = getattr(tool, "last_image", None)
                            if isinstance(img, dict) and img.get("data_url"):
                                followup_images.append(img)

                        # todolist：广播当前任务列表，前端实时渲染任务面板
                        if name == "todolist" and tool is not None:
                            try:
                                get_tasks = getattr(tool, "get_tasks", None)
                                if callable(get_tasks):
                                    tasks = get_tasks(self.chat_id)
                                    yield "\x07" + json.dumps(
                                        {"tasks": tasks}, ensure_ascii=False
                                    )
                            except Exception:
                                pass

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

                    # 添加到消息历史（所有 tool_calls 都有对应的 tool 结果，
                    # 即使中途停止也会用占位结果补齐，保证历史可回放）
                    assistant_msg = {
                        "role": "assistant",
                        "content": result.get("content") or "",
                        "tool_calls": calls
                    }
                    if result.get("thinking"):
                        assistant_msg["thinking"] = result["thinking"]
                        # Preserved Thinking 模型（kimi-k2.7-code/k3、deepseek-reasoner 等）
                        # 要求回传 reasoning_content，否则下一轮会丢失思考上下文
                        assistant_msg["reasoning_content"] = result["thinking"]
                    extra = result.get("provider_extra")
                    if isinstance(extra, dict) and extra:
                        assistant_msg.update(extra)
                    messages.append(assistant_msg)
                    messages.extend(tool_messages)

                    # 把 view_image 加载的图片放到工具结果之后；_synthetic 不会写盘
                    if not stopped:
                        for img in followup_images:
                            messages.append({
                                "role": "user",
                                "_synthetic": True,
                                "content": [
                                    {"type": "text",
                                     "text": f"[查看图片: {img.get('rel_path') or img.get('name')}]"},
                                    {"type": "image_url",
                                     "image_url": {"url": img["data_url"]}},
                                ],
                            })

                    # 增量落盘（整轮完成）
                    if self.chat_file or self.save_callback:
                        await asyncio.to_thread(self._persist, list(messages))

                    if stopped:
                        break
                    continue
                else:
                    # API 调用失败：错误已通过 callback 透传，不要再追加空消息/fallback
                    if result.get("finish_reason") == "error":
                        break

                    content = result.get("content") or ""
                    # 无工具调用 → 最终响应
                    if not content.strip() and tool_round == 0:
                        # 首轮就无内容：直接追加一条提示，不产生空 assistant 消息
                        fallback = "[AI思考后未产出内容，请重试]" if result.get("thinking") else "[AI未给出回复，请重试]"
                        messages.append({"role": "assistant", "content": fallback})
                        yield "\x02" + fallback
                    else:
                        final_msg = {"role": "assistant", "content": content}
                        if result.get("thinking"):
                            final_msg["thinking"] = result["thinking"]
                            final_msg["reasoning_content"] = result["thinking"]
                        extra = result.get("provider_extra")
                        if isinstance(extra, dict) and extra:
                            final_msg.update(extra)
                        messages.append(final_msg)
                    if self.chat_file or self.save_callback:
                        await asyncio.to_thread(self._persist, list(messages))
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

    async def _await_decision(self, future, should_stop, req_id: str = ""):
        """等待前端确认，直到用户决策 / 用户停止 / 断连 / 确认超时。

        CONFIRM_TIMEOUT>0 时超时自动拒绝并清理登记，避免前端刷新/崩溃后
        整个对话永久卡在“正在生成”。"""
        loop = asyncio.get_event_loop()
        start = loop.time()
        while True:
            if future.done():
                try:
                    return future.result()
                except asyncio.CancelledError:
                    return {"action": "reject", "reason": "确认已取消"}
            if should_stop():
                if req_id:
                    tool_runtime.discard_confirm(req_id)
                return {"action": "reject", "reason": "用户停止了生成"}
            timeout = getattr(tool_runtime, "CONFIRM_TIMEOUT", 0) or 0
            if timeout > 0 and (loop.time() - start) > timeout:
                if req_id:
                    tool_runtime.discard_confirm(req_id)
                return {"action": "reject", "reason": "确认超时（请重新发送消息）"}
            await asyncio.sleep(0.1)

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
