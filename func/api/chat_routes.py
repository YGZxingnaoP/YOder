"""
对话核心路由（/api/chat、/api/chat/stop、/api/chat/confirm）
包含标准模式（GoalExecutor）和旧版思维链模式（chainmode）

关键修复：
  - 上下文裁剪只作用于“发给模型的副本”，落盘仍保留完整历史，
    并支持按轮增量保存（断连/刷新不丢历史、也不误删旧消息）；
  - 工具链历史自动修复（缺失 tool 结果 / 孤立 tool 消息 / 空 tool_call_id）；
  - Google 平台按 google_api_mode 选择 Gemini 原生或 OpenAI 兼容端点；
  - 记忆概括真正注入系统提示词（此前只生成、从未使用）。
"""
import asyncio
import json
import os
import uuid
import platform as _platform

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from func.api import config
from func.api.config import BASE_DIR, _stop_flags, get_config_dict
from func.api.models import ChatRequest, ToolConfirmRequest
from func.chatbot.tools_port_factory import ToolsPortFactory
from func.chatbot.platforms import (
    DEFAULT_GOOGLE_MODE,
    get_base_url,
    get_label,
    get_platform,
    resolve_model,
)
from func.chatbot.memory_manager import build_memory_context
from func.agent.goal_executor import GoalExecutor
from func.agent.prompts import build_system_prompt, list_workspace_root
from func.agent.context import prepare_messages, repair_tool_pairs
from func.tools import runtime as tool_runtime
from func.tools.executor import ToolExecutor

router = APIRouter()

# 正在生成的对话（防止同一对话重复请求/并发写盘）
_active_chats = set()


def _atomic_write_chat(chat_file: str, messages: list) -> None:
    """原子写 chat.json（tmp + os.replace），避免并发/中断写坏文件"""
    try:
        os.makedirs(os.path.dirname(chat_file), exist_ok=True)
        tmp = chat_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(messages, f, ensure_ascii=False, indent=2)
        os.replace(tmp, chat_file)
    except Exception:
        pass


def _safe_chat_id(chat_id: str) -> bool:
    import re
    if not chat_id or ".." in chat_id or chat_id in (".", ".."):
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", chat_id))


# ──────────────────────────────────────────────
# 旧版思维链模式（chainmode）桥接器
# ──────────────────────────────────────────────

async def _run_legacy_chain(
    client, model, platform, user_message, selected_files,
    root_path, thinking_level, history, max_tokens, temperature,
    system_prompt, conversation_folder, agent_mode, should_stop,
    output_holder=None,
):
    """
    旧版思维链模式：在后台线程运行 chainmode 四阶段管线，
    通过 asyncio.Queue 桥接到 async generator，输出前端兼容的协议标记。

    协议标记：
    - \\x01 + text: thinking/折叠块内容
    - \\x02 + text: 正文内容
    """
    from func.chainmode.agent_core import run_agent_pipeline
    from func.chainmode.taskchunks.api_caller import UserStoppedError

    queue = asyncio.Queue()
    accumulated_content = []  # 收集最终输出内容

    def stream_cb(type_, content):
        """chainmode 流式回调 → queue"""
        if type_ == "content":
            accumulated_content.append(content)
            queue.put_nowait(("content", content))
        elif type_.startswith("fold:"):
            queue.put_nowait(("fold", content))

    def progress_cb(status, tasklist):
        queue.put_nowait(("progress", status))

    def stop_cb(question):
        queue.put_nowait(("stop", question))

    def run_in_thread():
        try:
            run_agent_pipeline(
                client=client,
                model=model,
                platform=platform,
                user_message=user_message,
                selected_files=selected_files,
                root_path=root_path,
                thinking_level=thinking_level,
                progress_callback=progress_cb,
                stream_callback=stream_cb,
                thinking_callback=None,
                history=history,
                max_tokens=max_tokens,
                temperature=temperature,
                system_prompt=system_prompt,
                conversation_folder=conversation_folder,
                stop_callback=stop_cb,
                agent_mode=agent_mode,
                user_stop_check=should_stop,
            )
        except (UserStoppedError, Exception) as e:
            queue.put_nowait(("error", str(e)))
        finally:
            queue.put_nowait(None)  # 哨兵值，表示完成

    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, run_in_thread)

    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=0.5)
        except asyncio.TimeoutError:
            if should_stop():
                yield "\x02\n\n> ⏹ **用户停止了生成**"
                break
            continue

        if item is None:
            break

        type_, data = item
        if type_ == "content":
            yield "\x02" + data
        elif type_ == "fold":
            yield "\x01" + data
        elif type_ == "progress":
            yield "\x01" + f"> 📋 {data}\n"
        elif type_ == "stop":
            yield "\x02" + f"\n> ❓ **AI 叫停并提问**: {data}"
            break
        elif type_ == "error":
            if not should_stop():
                yield "\x02" + f"\n> ⚠️ 错误: {data}"
            break

    while not queue.empty():
        try:
            remaining = queue.get_nowait()
            if remaining is not None:
                type_, data = remaining
                if type_ == "content":
                    accumulated_content.append(data)
                    yield "\x02" + data
        except asyncio.QueueEmpty:
            break

    # 供调用方读取（生成器的 return 值拿不到；用列表避免并发对话串数据）
    if isinstance(output_holder, list):
        output_holder.append("".join(accumulated_content))


# ──────────────────────────────────────────────
# /api/chat/stop
# ──────────────────────────────────────────────

@router.post("/api/chat/stop")
async def stop_chat(chat_id: str):
    """停止指定对话的AI输出（置标志 + 杀进程树 + 取消待确认）"""
    _stop_flags[chat_id] = True
    tool_runtime.set_stop(chat_id)
    tool_runtime.kill_processes(chat_id)
    tool_runtime.cancel_confirm_by_chat(chat_id)
    return {"status": "success"}


# ──────────────────────────────────────────────
# /api/chat/confirm  (工具执行用户确认回传)
# ──────────────────────────────────────────────

@router.post("/api/chat/confirm")
async def chat_confirm(body: ToolConfirmRequest):
    """前端确认工具执行的回传"""
    action = body.action if body.action in ("allow", "allow_long", "reject") else "reject"
    ok = tool_runtime.resolve_confirm(body.req_id, {
        "action": action,
        "timeout_seconds": body.timeout_seconds,
        "reason": body.reason,
        "remember": body.remember,
    })
    return {"status": "success" if ok else "not_found"}


# ──────────────────────────────────────────────
# /api/chat（核心对话端点）
# ──────────────────────────────────────────────

@router.post("/api/chat")
async def chat(request: ChatRequest):
    """发送消息并获取AI响应(支持Tool Calls)"""

    async def generate():
        try:
            if not _safe_chat_id(request.chat_id):
                yield "[错误] 非法的对话 ID"
                return

            # 防止同一对话并发生成（并发写盘/状态串扰）
            if request.chat_id in _active_chats:
                yield "[错误] 该对话正在生成中，请等待完成或先停止"
                return
            _active_chats.add(request.chat_id)

            # 清除停止标志（新一轮生成）
            _stop_flags.pop(request.chat_id, None)

            # 1. 加载全局配置
            cfg = get_config_dict()
            platform = cfg.get("platform", "阿里")
            model = cfg.get("model", "")
            max_tokens = cfg.get("max_tokens", 65536)
            temperature = cfg.get("temperature", 0.7)
            thinking_level = cfg.get("thinking_level", "high")
            memory_rounds = cfg.get("memory_rounds", 50)
            try:
                memory_rounds = int(memory_rounds)
            except (TypeError, ValueError):
                memory_rounds = 50
            agent_mode = request.agent_mode or ""
            chat_system_prompt = ""
            google_mode = cfg.get("google_api_mode", DEFAULT_GOOGLE_MODE)

            # 1.5 检查对话级配置覆盖
            chat_config_path = os.path.join(BASE_DIR, "records", request.chat_id, "model.json")
            if os.path.exists(chat_config_path):
                try:
                    with open(chat_config_path, "r", encoding="utf-8") as f:
                        chat_config = json.load(f)
                    if chat_config.get("platform"):
                        platform = chat_config["platform"]
                    if chat_config.get("model"):
                        model = chat_config["model"]
                    if chat_config.get("max_tokens"):
                        max_tokens = chat_config["max_tokens"]
                    if chat_config.get("temperature") is not None:
                        temperature = chat_config["temperature"]
                    if chat_config.get("thinking_level"):
                        thinking_level = chat_config["thinking_level"]
                    if chat_config.get("agent_mode"):
                        agent_mode = chat_config["agent_mode"]
                    if chat_config.get("system_prompt"):
                        chat_system_prompt = chat_config["system_prompt"]
                except Exception:
                    pass

            try:
                get_platform(platform)
            except ValueError as e:
                yield f"[错误] {e}"
                return

            # 平台 / 模型校验（跨平台错配时自动纠正为默认模型）
            if google_mode not in ("native", "openai"):
                google_mode = DEFAULT_GOOGLE_MODE
            model = resolve_model(platform, model, google_mode)

            # 2. API Key + 创建 ToolsPort
            api_keys = cfg.get("api_keys", {}) or {}
            api_key = (api_keys.get(platform) or "").strip()
            if not api_key:
                yield f"[错误] {get_label(platform)} API Key 未配置，请打开「全局设置」填写"
                return

            custom_base = ""
            if platform == "Google":
                custom_base = (cfg.get("google_base_url") or "").strip()
            try:
                tools_port = ToolsPortFactory.create(
                    platform=platform,
                    api_key=api_key,
                    base_url=custom_base or None,
                    google_mode=google_mode,
                )
            except Exception as e:
                yield f"[错误] 初始化 {get_label(platform)} 接口失败: {e}"
                return

            # 2.5 构建系统提示词（项目路径 + OS + 加载文件夹 + 记忆）
            os_info = f"{_platform.system()} {_platform.release()} ({_platform.machine()})"
            loaded_folder = request.loaded_folder or ""

            if loaded_folder and os.path.isdir(loaded_folder):
                project_root = os.path.abspath(loaded_folder)
            else:
                project_root = BASE_DIR
            tool_reg = config.tool_registry.spawn_for(
                project_root, allowed_folders=[project_root]
            ) if config.tool_registry else None
            if tool_reg is None:
                yield "[错误] 工具系统未初始化"
                return

            tool_executor = ToolExecutor(tool_reg)

            try:
                from func.tools.builtin.powershell_tool import detect_powershell
                ps_info = detect_powershell()
            except Exception:
                ps_info = ""

            system_msg = {
                "role": "system",
                "content": build_system_prompt(
                    os_info=os_info,
                    project_root=project_root,
                    loaded_folder=loaded_folder,
                    tools_enabled=bool(request.tools_enabled),
                    extra_system_prompt=chat_system_prompt,
                    memory_context=build_memory_context(request.chat_id),
                    platform_label=get_label(platform),
                    model=model,
                    ps_info=ps_info,
                    root_listing=list_workspace_root(project_root),
                ),
            }

            # 3. 加载完整历史；发给模型的副本按轮裁剪
            chat_file = os.path.join(BASE_DIR, "records", request.chat_id, "chat.json")
            all_messages = []
            if os.path.exists(chat_file):
                try:
                    with open(chat_file, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, list):
                        all_messages = repair_tool_pairs(
                            [m for m in loaded if isinstance(m, dict)]
                        )
                except Exception as e:
                    yield f"[错误] 读取对话历史失败: {e}"
                    return

            api_messages = prepare_messages(all_messages, memory_rounds)

            # 4. 构建给 AI 的用户消息：文本附件 + 图片多模态块
            user_files_data = request.files or []
            text_sections = []
            image_blocks = []
            for f in user_files_data:
                f = f if isinstance(f, dict) else {}
                name = f.get("name", "?")
                data_url = str(f.get("data_url") or "")
                kind = f.get("kind") or (
                    "image" if data_url.startswith("data:image/") else "text"
                )
                if kind == "image" and data_url.startswith("data:image/"):
                    image_blocks.append({
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    })
                    text_sections.append(f"\n\n[图片附件: {name}]")
                else:
                    text_sections.append(
                        f"\n\n[附件文件: {name}]\n"
                        f"--- 内容 ---\n{f.get('content', '')}\n--- 结束 ---"
                    )

            ai_text = request.message + "".join(text_sections)
            if image_blocks:
                ai_content = (
                    [{"type": "text", "text": ai_text or "请查看图片附件"}]
                    + image_blocks
                )
            else:
                ai_content = ai_text

            # 4.5 保存用户消息到历史（文本内容/文件元数据；图片 base64 不写盘）
            user_msg_id = str(uuid.uuid4())[:8]
            user_msg_record = {"role": "user", "content": request.message, "id": user_msg_id}
            if user_files_data:
                user_msg_record["files"] = [
                    {
                        "name": f.get("name", "?"),
                        "size": f.get("size", 0),
                        "kind": f.get("kind", "text"),
                        "mime": f.get("mime", ""),
                    }
                    for f in user_files_data if isinstance(f, dict)
                ]
                user_msg_record["files_full"] = [
                    {
                        "name": f.get("name", "?"),
                        "size": f.get("size", 0),
                        "kind": f.get("kind", "text"),
                        "mime": f.get("mime", ""),
                        "content": "" if f.get("kind") == "image" else f.get("content", ""),
                    }
                    for f in user_files_data if isinstance(f, dict)
                ]

            # 落盘用完整历史；API 用裁剪副本（附件文本只进 API，不重复写盘）
            all_before_user = list(all_messages)
            all_messages.append(user_msg_record)

            api_user_msg = dict(user_msg_record)
            if user_files_data:
                api_user_msg["content"] = ai_content
            api_messages.append(api_user_msg)
            api_user_start = len(api_messages) - 1

            # 立即落盘用户消息：即使中途断连/刷新，本轮用户消息也不丢
            _atomic_write_chat(chat_file, all_messages)

            def persist(api_snapshot):
                """把本次生成新增的 assistant/tool 消息合并进完整历史。"""
                tail = [
                    m for m in api_snapshot[api_user_start + 1:]
                    if isinstance(m, dict) and not m.get("_synthetic")
                ]
                _atomic_write_chat(
                    chat_file, all_before_user + [user_msg_record] + tail
                )

            # 5. 工具定义（前端禁用的工具只作用于请求级注册表）
            disabled = set(request.disabled_tools or [])
            if request.tools_enabled and disabled:
                for name in disabled:
                    t = tool_reg.get(name)
                    if t:
                        t.enabled = False
            tools = tool_reg.get_schemas() if (request.tools_enabled and tool_reg) else []

            def should_stop():
                return _stop_flags.get(request.chat_id, False)

            # ═══ 旧版思维链模式 ═══
            # 旧版管线是纯文本的；带图片时强制走标准多模态模式
            legacy_chain = cfg.get("legacy_chain", False) and not image_blocks
            if legacy_chain:
                from openai import OpenAI

                # chainmode 依赖 OpenAI 兼容协议：Google 走官方兼容端点
                base_url = get_base_url(platform, "openai")
                client = OpenAI(api_key=api_key, base_url=base_url)

                selected_files = []
                root_path = loaded_folder or ""
                if loaded_folder and os.path.isdir(loaded_folder):
                    # 只收集“工作区根目录”的少量文本文件，避免把整棵目录树/大文件塞进上下文。
                    # 更深层文件交给后续按 task 读取，或由标准模式用 glob/read 探索。
                    binary_exts = {
                        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
                        ".pdf", ".zip", ".7z", ".rar", ".exe", ".dll", ".so",
                        ".mp3", ".mp4", ".wav", ".avi", ".mkv", ".woff", ".woff2",
                        ".ttf", ".xlsx", ".docx", ".pptx", ".bin",
                    }
                    skip_names = {
                        "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
                        "poetry.lock", "cargo.lock", "go.sum",
                    }
                    try:
                        entries = sorted(
                            os.scandir(loaded_folder),
                            key=lambda e: (not e.is_file(), e.name.lower()),
                        )
                        for entry in entries:
                            if not entry.is_file():
                                continue
                            name = entry.name
                            if name.startswith(".") or name.lower() in skip_names:
                                continue
                            if os.path.splitext(name)[1].lower() in binary_exts:
                                continue
                            try:
                                if entry.stat().st_size > 100 * 1024:
                                    continue
                            except OSError:
                                continue
                            selected_files.append(entry.path)
                            if len(selected_files) >= 50:
                                break
                    except OSError:
                        pass

                legacy_holder = []
                async for item in _run_legacy_chain(
                    client=client,
                    model=model,
                    platform=platform,
                    user_message=request.message,
                    selected_files=selected_files,
                    root_path=root_path,
                    thinking_level=thinking_level,
                    history=api_messages[:-1],
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system_prompt=system_msg["content"],
                    conversation_folder=request.chat_id,
                    agent_mode=agent_mode or "code",
                    should_stop=should_stop,
                    output_holder=legacy_holder,
                ):
                    yield item

                legacy_output = "".join(legacy_holder).strip()
                assistant_record = {
                    "role": "assistant",
                    "content": legacy_output or "[旧版思维链模式输出，请查看聊天内容]",
                }
                all_messages.append(assistant_record)
                _atomic_write_chat(chat_file, all_messages)
                return

            # ── 标准模式：GoalExecutor 多轮工具调用 ──
            executor = GoalExecutor(
                tools_port=tools_port,
                tool_registry=tool_reg,
                tool_executor=tool_executor,
                chat_id=request.chat_id,
                chat_file="",           # 由 save_callback 负责合并完整历史
                save_callback=persist,
            )

            async for item in executor.execute(
                messages=api_messages,
                system_msg=system_msg,
                tools=tools,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                thinking_level=thinking_level,
                should_stop=should_stop,
                chat_file="",
                confirm_enabled=bool(request.tools_enabled),
            ):
                yield item

            # 最终兜底落盘（异常中断时也保留已生成内容）
            try:
                persist(api_messages)
            except Exception:
                pass

            if executor.result.get("stopped"):
                _stop_flags.pop(request.chat_id, None)
                yield "\n\n*[输出已停止]*"
                return

        except Exception as e:
            yield f"[错误] {str(e)}"
        finally:
            _active_chats.discard(request.chat_id)
            _stop_flags.pop(request.chat_id, None)
            tool_runtime.set_stop(request.chat_id)
            tool_runtime.kill_processes(request.chat_id)
            tool_runtime.cancel_confirm_by_chat(request.chat_id)

    return StreamingResponse(generate(), media_type="text/plain")
