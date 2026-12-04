"""
openai_compat_port.py - OpenAI 兼容流式 Tool Calls 的共享实现

阿里 / DeepSeek / 智谱 / Kimi 以及 Google 的 OpenAI 兼容端点都复用这一份
解析逻辑，只在子类里覆盖“本平台特有的请求参数”。这样修一个流式解析 bug
即可让所有平台同时受益。
"""
import json
import uuid
from typing import Any, Callable, Dict, List, Optional

from openai import OpenAI

from .platforms import get_label
from .vision import has_images, strip_images, is_vision_unsupported_error


_SAFETY_KEYWORDS = (
    "data_inspection", "content_filter", "inappropriate content",
    "content policy", "safety", "blocked", "moderation",
)


def friendly_error(platform: str, exc: Exception) -> str:
    """把各平台杂乱异常翻译成可执行的中文提示。"""
    text = str(exc) or exc.__class__.__name__
    low = text.lower()
    label = get_label(platform)
    if any(k in low for k in _SAFETY_KEYWORDS):
        return "输入或输出触发了 API 内容安全审查，请调整内容后重试。"
    if "401" in low or "invalid api key" in low or "incorrect api key" in low \
            or "authentication" in low or "unauthorized" in low:
        return f"{label} API Key 无效或已过期，请在「全局设置」中重新填写。"
    if "403" in low or "permission" in low or "forbidden" in low:
        return f"{label} 拒绝了本次请求（403）：可能是 Key 无该模型权限、余额不足或地区限制。"
    if "404" in low or "model not found" in low or "does not exist" in low:
        return f"{label} 找不到该模型：请检查模型名是否与平台匹配（当前平台：{label}）。"
    if "429" in low or "rate limit" in low or "quota" in low:
        return f"{label} 请求频率或额度超限（429），请稍后重试。\n原始错误：{text}"
    if "context length" in low or "maximum context" in low or "too many tokens" in low:
        return f"{label} 上下文超出模型上限：请减少附件内容、降低记忆轮数，或新建对话。"
    if "timeout" in low or "timed out" in low:
        return f"{label} 请求超时。长任务建议减小输入或稍后重试。"
    if "connection" in low or "network" in low or "proxy" in low:
        return f"无法连接 {label}：请检查网络 / 代理设置。\n原始错误：{text}"
    return text


def _json_dumps_args(args: Any) -> str:
    if isinstance(args, str):
        return args
    try:
        return json.dumps(args or {}, ensure_ascii=False)
    except Exception:
        return "{}"


class OpenAICompatPort:
    """OpenAI 兼容协议的通用流式端口。"""

    platform = ""
    default_model = ""

    def __init__(self, api_key: str, base_url: str, timeout: float = 1200.0):
        self.api_key = api_key
        self.base_url = base_url
        self.platform = self.platform or "OpenAI兼容"
        self.client = OpenAI(
            api_key=api_key or "sk-placeholder",
            base_url=base_url,
            timeout=timeout,
            max_retries=1,
        )

    # ── 子类钩子 ──────────────────────────────────────────
    def _extra_body(self, model: str, thinking_level: str) -> Optional[Dict[str, Any]]:
        return None

    def _temperature_supported(self, model: str) -> bool:
        return True

    def _max_tokens_key(self) -> str:
        return "max_tokens"

    # ── 主流程 ────────────────────────────────────────────
    def _stream_once(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        callback: Callable[[str, str], None],
        model: str,
        max_tokens: int,
        temperature: float,
        stop_check: Callable[[], bool],
        thinking_level: str,
        emitted: Dict[str, bool],
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            params["tools"] = tools
        if max_tokens:
            params[self._max_tokens_key()] = max_tokens
        if self._temperature_supported(model):
            params["temperature"] = temperature
        extra = self._extra_body(model, thinking_level)
        if extra:
            params["extra_body"] = extra

        completion = self.client.chat.completions.create(**params)

        content_parts: List[str] = []
        thinking_parts: List[str] = []
        tool_calls: Dict[int, Dict[str, Any]] = {}
        finish_reason = "stop"

        for chunk in completion:
            if stop_check and stop_check():
                finish_reason = "stopped"
                break
            choices = getattr(chunk, "choices", None)
            if not choices:
                continue
            choice = choices[0]
            delta = getattr(choice, "delta", None)
            if delta is None:
                continue
            if getattr(choice, "finish_reason", None):
                finish_reason = choice.finish_reason

            reasoning = (
                getattr(delta, "reasoning_content", None)
                or getattr(delta, "reasoning", None)
            )
            if reasoning:
                emitted["any"] = True
                thinking_parts.append(reasoning)
                callback("thinking", reasoning)

            content = getattr(delta, "content", None)
            if content:
                emitted["any"] = True
                content_parts.append(content)
                callback("content", content)

            for tc in (getattr(delta, "tool_calls", None) or []):
                emitted["any"] = True
                idx = getattr(tc, "index", 0) or 0
                slot = tool_calls.setdefault(idx, {
                    "id": "",
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                })
                if getattr(tc, "id", None):
                    slot["id"] = tc.id
                fn = getattr(tc, "function", None)
                if fn is not None:
                    if getattr(fn, "name", None):
                        slot["function"]["name"] += fn.name
                    if getattr(fn, "arguments", None):
                        slot["function"]["arguments"] += fn.arguments

        ordered = [tool_calls[i] for i in sorted(tool_calls.keys())]
        for tc in ordered:
            if not tc.get("id"):
                tc["id"] = f"call_{uuid.uuid4().hex[:12]}"
            if not isinstance(tc["function"].get("arguments"), str):
                tc["function"]["arguments"] = _json_dumps_args(
                    tc["function"].get("arguments")
                )

        if ordered:
            finish_reason = "tool_calls"

        return {
            "content": "".join(content_parts),
            "thinking": "".join(thinking_parts),
            "tool_calls": ordered,
            "finish_reason": finish_reason,
            "provider_extra": {},
        }

    def chat_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        callback: Callable[[str, str], None] = None,
        model: str = "",
        max_tokens: int = 65536,
        temperature: float = 0.7,
        stop_check: Callable[[], bool] = None,
        thinking_level: str = "high",
        **kwargs
    ) -> Dict[str, Any]:
        model = model or self.default_model
        callback = callback or (lambda _t, _d: None)
        emitted = {"any": False}
        had_images = has_images(messages)

        try:
            return self._stream_once(
                messages, tools, callback, model, max_tokens, temperature,
                stop_check, thinking_level, emitted,
            )
        except Exception as exc:  # noqa: BLE001
            # 只有在“尚未输出任何内容”且错误明确指向图片/视觉不支持时才回退
            if had_images and not emitted["any"] and is_vision_unsupported_error(str(exc)):
                try:
                    result = self._stream_once(
                        strip_images(messages), tools, callback, model,
                        max_tokens, temperature, stop_check, thinking_level,
                        emitted,
                    )
                    result["provider_extra"] = {"vision_fallback": True}
                    return result
                except Exception as retry_exc:  # noqa: BLE001
                    exc = retry_exc

            message = friendly_error(self.platform, exc)
            callback("error", message)
            return {
                "content": "",
                "thinking": "",
                "tool_calls": [],
                "finish_reason": "error",
                "provider_extra": {},
            }
