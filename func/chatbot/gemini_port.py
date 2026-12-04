"""
gemini_port.py - Google Gemini 原生接口适配（GenerateContent v1beta）

为什么用原生接口而不是只走 OpenAI 兼容层：
  - Gemini 4 / Gemini 3 的函数调用强制要求回传 thoughtSignature，OpenAI
    兼容层无法完整保留该字段；
  - 原生接口支持 thinkingLevel（low/medium/high）、thought 摘要流式输出、
    64K 以上长输出的 continuationToken；
  - 官方文档把 generateContent 定义为“legacy 但仍受支持”，本项目的历史
    消息是客户端自管的 stateless 列表，用 GenerateContent 映射最直接，
    同时保留 Google 的 OpenAI 兼容端点作为可选模式。

实现要点（对应 https://aistudio.google.com/docs）：
  - POST /v1beta/models/{model}:streamGenerateContent?alt=sse
  - 消息 -> contents：system 提为 systemInstruction，assistant -> model，
    tool 结果按连续分组写成一个 user 的 functionResponse 数组；
  - 函数调用：functionCall -> OpenAI 风格 tool_calls，并保存原始 parts
    （含 thoughtSignature）供下一轮回传；
  - 流式解析：data: {...}，text / thought / functionCall / thoughtSignature，
    finishReason + continuationToken 支持长输出续写。
"""
import json
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

from .openai_compat_port import OpenAICompatPort, friendly_error
from .vision import has_images, strip_images, is_vision_unsupported_error


GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# 官方文档给出的“跳过签名校验”占位签名，用于把其它模型/旧历史里的
# functionCall 注入给 Gemini（见 thought-signatures 文档 FAQ）。
DUMMY_THOUGHT_SIGNATURE = "skip_thought_signature_validator"

# 长输出续写上限：Gemini 4 单跳约 64K，1M 上下文最多约 16 跳
MAX_CONTINUATION_HOPS = 16

# Gemini 4 / 3.6+ 会忽略采样参数并返回 deprecation 警告，直接不发
_NO_SAMPLING_PREFIXES = (
    "gemini-4",
    "gemini-3.6", "gemini-3.7", "gemini-3.8",
)

# GenerateContent 的 Schema 只接受 OpenAPI 子集，这些字段会导致 400
_UNSUPPORTED_SCHEMA_KEYS = {
    "additionalProperties", "additional_items", "$schema", "default",
    "examples", "const", "$defs", "definitions", "patternProperties",
    "unevaluatedProperties", "dependentRequired", "dependentSchemas",
    "if", "then", "else", "not", "oneOf", "discriminator", "readOnly",
    "writeOnly", "deprecated", "$id", "$ref",
}


class GeminiAPIError(Exception):
    """带用户提示的 Gemini 接口错误。"""


def _supports_sampling(model: str) -> bool:
    m = (model or "").lower()
    return not any(m.startswith(p) for p in _NO_SAMPLING_PREFIXES)


def _supports_thinking_level(model: str) -> bool:
    m = (model or "").lower()
    return m.startswith("gemini-4") or m.startswith("gemini-3")


def _normalize_thinking_level(model: str, level: str) -> str:
    """把 UI 的 low/medium/high 转成 Gemini 枚举；不支持的档位降级。"""
    lv = (level or "high").strip().lower()
    m = (model or "").lower()
    if lv == "xhigh":
        # 仅 4 Neon / 4 Hydrogen 支持 XHIGH，其余降为 HIGH
        if "gemini-4-neon" in m or "gemini-4-hydrogen" in m:
            return "XHIGH"
        return "HIGH"
    if lv == "minimal":
        # Gemini 4 不支持 minimal；3.6+ 支持
        if m.startswith("gemini-4"):
            return "LOW"
        return "MINIMAL"
    if lv == "low":
        return "LOW"
    if lv == "medium":
        # 部分 Gemini 3 模型只支持 low/high（medium 会 400）
        if any(k in m for k in ("gemini-3.1-pro", "gemini-3-pro", "gemini-3.1-flash-lite")):
            return "HIGH"
        return "MEDIUM"
    return "HIGH"


def _content_to_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for block in content:
            if isinstance(block, str):
                out.append(block)
            elif isinstance(block, dict):
                if block.get("type") == "text" or "text" in block:
                    out.append(str(block.get("text") or ""))
                elif block.get("type") == "image_url":
                    out.append("[图片已省略：Gemini 原生适配暂只处理文本附件]")
        return "\n".join(out)
    return str(content)


def _parse_data_url(url: str) -> Optional[Dict[str, str]]:
    """data:image/png;base64,xxx -> inlineData（保留多模态扩展点）。"""
    if not isinstance(url, str) or not url.startswith("data:"):
        return None
    try:
        header, data = url.split(",", 1)
        mime = header[5:].split(";", 1)[0] or "image/png"
        if ";base64" not in header:
            return None
        return {"mimeType": mime, "data": data}
    except Exception:
        return None


def _clean_schema(schema: Any) -> Any:
    """清洗 JSON Schema，去掉 Gemini 不接受的字段。"""
    if isinstance(schema, list):
        return [_clean_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema

    out: Dict[str, Any] = {}
    for key, value in schema.items():
        if key in _UNSUPPORTED_SCHEMA_KEYS:
            if key == "oneOf" and isinstance(value, list):
                # Gemini 支持 anyOf；oneOf 降级为 anyOf 比整段丢弃更安全
                out["anyOf"] = [_clean_schema(x) for x in value]
            continue
        if key == "type" and isinstance(value, list):
            non_null = [t for t in value if t != "null"]
            out["type"] = non_null[0] if non_null else "string"
            if "null" in value:
                out["nullable"] = True
            continue
        if key in ("properties",) and isinstance(value, dict):
            out[key] = {k: _clean_schema(v) for k, v in value.items()}
            continue
        if key in ("items", "anyOf", "allOf"):
            out[key] = _clean_schema(value)
        else:
            out[key] = value
    if out.get("type") == "object" and "properties" not in out:
        out["properties"] = {}
    return out


def _convert_tools(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    declarations = []
    for tool in tools or []:
        fn = tool.get("function", tool) if isinstance(tool, dict) else {}
        name = fn.get("name")
        if not name:
            continue
        decl: Dict[str, Any] = {
            "name": name,
            "description": (fn.get("description") or "")[:2000],
            "parameters": _clean_schema(
                fn.get("parameters") or {"type": "object", "properties": {}}
            ),
        }
        declarations.append(decl)
    return [{"functionDeclarations": declarations}] if declarations else []


def _assistant_parts(message: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把一条 assistant 历史消息转成 Gemini 的 model parts。"""
    stored = message.get("gemini_parts")
    if isinstance(stored, list) and stored:
        # 原样回传（含 thoughtSignature / functionCall）。
        # thought 摘要只用于展示，回传时去掉，避免部分模型把 thought part
        # 当作非法输入；签名仍保留在 functionCall / 最后一个 text part 上。
        clean: List[Dict[str, Any]] = []
        for p in stored:
            if not isinstance(p, dict):
                continue
            if p.get("thought"):
                continue
            if (p.get("text") == "" and not p.get("functionCall")
                    and not p.get("thoughtSignature")):
                continue
            clean.append(dict(p))
        if clean:
            return clean

    parts: List[Dict[str, Any]] = []
    text = _content_to_text(message.get("content"))
    tool_calls = message.get("tool_calls") or []

    if text:
        text_part: Dict[str, Any] = {"text": text}
        # 纯文本回复的签名可能挂在最后一个 part 上；回传可提升多轮推理连续性
        if message.get("gemini_signature") and not tool_calls:
            text_part["thoughtSignature"] = message["gemini_signature"]
        parts.append(text_part)

    for i, tc in enumerate(tool_calls):
        fn = tc.get("function") or {}
        name = fn.get("name") or ""
        raw_args = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        except Exception:
            args = {"_raw": str(raw_args)}
        if not isinstance(args, dict):
            args = {"value": args}
        fc: Dict[str, Any] = {"name": name, "args": args}
        if tc.get("id"):
            fc["id"] = tc["id"]
        part: Dict[str, Any] = {"functionCall": fc}
        if i == 0:
            # 历史里没有签名（例如从别的平台切过来）时用官方占位签名跳过校验
            part["thoughtSignature"] = message.get("gemini_signature") or DUMMY_THOUGHT_SIGNATURE
        parts.append(part)

    if not parts:
        parts.append({"text": ""})
    return parts


def _tool_response_part(message: Dict[str, Any]) -> Dict[str, Any]:
    name = message.get("name") or "tool"
    output = _content_to_text(message.get("content"))
    if len(output) > 30000:
        output = output[:30000] + "\n...[工具结果过长，已截断]"
    response = {"output": output}
    if output.startswith("错误:") or output.startswith("执行失败"):
        response = {"error": output}
    fr: Dict[str, Any] = {"name": name, "response": response}
    if message.get("tool_call_id"):
        fr["id"] = message["tool_call_id"]
    return {"functionResponse": fr}


def build_contents(messages: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    把 OpenAI 风格消息列表转换成 Gemini contents + systemInstruction。
    返回 (contents, system_texts)
    """
    contents: List[Dict[str, Any]] = []
    system_texts: List[str] = []
    i = 0
    n = len(messages)

    while i < n:
        msg = messages[i] or {}
        role = msg.get("role")

        if role in ("system", "developer"):
            text = _content_to_text(msg.get("content"))
            if text.strip():
                system_texts.append(text)
            i += 1
            continue

        if role == "user":
            content = msg.get("content")
            parts: List[Dict[str, Any]] = []
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "image_url":
                        inline = _parse_data_url(
                            (block.get("image_url") or {}).get("url", "")
                        )
                        if inline:
                            parts.append({"inlineData": inline})
                            continue
                    if isinstance(block, dict) and "text" in block:
                        parts.append({"text": str(block.get("text") or "")})
                    elif isinstance(block, str):
                        parts.append({"text": block})
            else:
                parts = [{"text": _content_to_text(content)}]
            if not parts:
                parts = [{"text": ""}]
            contents.append({"role": "user", "parts": parts})
            i += 1
            continue

        if role == "assistant":
            contents.append({"role": "model", "parts": _assistant_parts(msg)})
            i += 1
            continue

        if role == "tool":
            # 连续 tool 消息（并行调用）合并为同一个 user turn。
            # 顺序必须是 model(functionCall...) -> user(functionResponse...)。
            parts = []
            while i < n and (messages[i] or {}).get("role") == "tool":
                parts.append(_tool_response_part(messages[i]))
                i += 1
            contents.append({"role": "user", "parts": parts})
            continue

        # 其它未知角色按 user 文本处理
        contents.append({"role": "user", "parts": [{"text": _content_to_text(msg.get("content"))}]})
        i += 1

    # 合并相邻同角色 content（Gemini 更稳，也避免历史裁剪后出现空 turn）
    merged: List[Dict[str, Any]] = []
    for c in contents:
        if merged and merged[-1]["role"] == c["role"]:
            merged[-1]["parts"].extend(c["parts"])
        else:
            merged.append(c)

    # 去掉完全空的 parts
    for c in merged:
        if not c["parts"]:
            c["parts"] = [{"text": ""}]
    return merged, system_texts


class GeminiToolsPort:
    """Google Gemini 原生 API 工具调用端口。"""

    platform = "Google"
    default_model = "gemini-4-argon"

    def __init__(self, api_key: str, base_url: str = GEMINI_BASE_URL,
                 timeout: float = 1200.0):
        self.api_key = api_key or ""
        self.base_url = (base_url or GEMINI_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    # ── 请求构造 ──────────────────────────────────────────
    def _generation_config(self, model: str, max_tokens: int,
                           temperature: float, thinking_level: str) -> Dict[str, Any]:
        cfg: Dict[str, Any] = {
            # 思考 token + 输出 token 共享该上限，Gemini 4 建议 >= 32768
            "maxOutputTokens": int(max_tokens or 65536),
        }
        if _supports_sampling(model):
            cfg["temperature"] = float(temperature if temperature is not None else 0.7)
        if _supports_thinking_level(model):
            cfg["thinkingConfig"] = {
                "thinkingLevel": _normalize_thinking_level(model, thinking_level),
                # 让前端“思考过程”有内容可展示（仅返回摘要）
                "includeThoughts": True,
            }
        return cfg

    def _build_payload(self, messages, tools, model, max_tokens,
                       temperature, thinking_level) -> Dict[str, Any]:
        contents, system_texts = build_contents(messages)
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": self._generation_config(
                model, max_tokens, temperature, thinking_level
            ),
        }
        if system_texts:
            payload["systemInstruction"] = {
                "parts": [{"text": "\n\n".join(system_texts)}]
            }
        gemini_tools = _convert_tools(tools)
        if gemini_tools:
            payload["tools"] = gemini_tools
            payload["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        return payload

    # ── HTTP ─────────────────────────────────────────────
    # 5xx 是网关/后端瞬时故障，退避重试有意义；429 不在此列（额度问题重试无用）
    _RETRYABLE_STATUS = frozenset({500, 502, 503, 504})
    _MAX_OPEN_RETRIES = 3

    def _open_stream(self, model: str, payload: Dict[str, Any]):
        model_id = (model or self.default_model).strip()
        if model_id.startswith("models/"):
            model_id = model_id[len("models/"):]
        url = (
            f"{self.base_url}/models/{quote(model_id, safe='')}"
            ":streamGenerateContent?alt=sse"
        )
        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        for attempt in range(self._MAX_OPEN_RETRIES + 1):
            resp = self.session.post(
                url, json=payload, headers=headers, stream=True,
                timeout=(15, self.timeout),
            )
            if resp.status_code == 200:
                return resp
            body = ""
            try:
                body = resp.text
            except Exception:
                pass
            if (resp.status_code not in self._RETRYABLE_STATUS
                    or attempt >= self._MAX_OPEN_RETRIES):
                raise GeminiAPIError(
                    self._explain_http_error(resp.status_code, body)
                )
            delay = float(2 ** attempt)
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    delay = min(max(delay, float(retry_after)), 30.0)
                except ValueError:
                    pass
            try:
                resp.close()
            except Exception:
                pass
            time.sleep(delay)
        raise GeminiAPIError("Gemini 服务暂时不可用，请稍后重试。")

    @staticmethod
    def _explain_http_error(status: int, body: str) -> str:
        detail = body or ""
        try:
            parsed = json.loads(body)
            detail = (parsed.get("error") or {}).get("message") or detail
        except Exception:
            pass
        low = detail.lower()
        if "thought_signature" in low or "thought signature" in low:
            return ("Gemini 校验函数调用签名失败：当前对话可能混入了别的模型产生的工具调用。"
                    "请新开一个对话，或重试本次请求（程序已自动回传签名）。\n"
                    f"原始错误：{detail}")
        if status == 400 and ("api key" in low or "api_key" in low):
            return "Gemini API Key 无效，请在「全局设置」中重新填写 Google API Key。"
        if status == 403:
            return ("Gemini 拒绝访问（403）：请确认 API Key 有效、已开通 Gemini API，"
                    f"且所在地区可用。\n原始错误：{detail}")
        if status == 404:
            return ("Gemini 找不到该模型：请检查模型名（例如 gemini-4-argon）"
                    f"是否为当前 API 版本可用。\n原始错误：{detail}")
        if status == 429:
            # 免费层调用「付费专属模型」同样返回 429，必须把原始错误带出来才能区分
            hint = ""
            if any(k in low for k in ("free tier", "paid", "billing", "upgrade")):
                hint = (
                    "\n提示：当前项目可能处于免费层，该模型仅对付费层开放。"
                    "免费层可改用 gemini-4-hydrogen 或 gemini-3.8-flash。"
                )
            return f"Gemini 请求频率或额度超限（429）{hint}\n原始错误：{detail}"
        if status >= 500:
            brief = (detail or "").strip().replace("\n", " ")
            if len(brief) > 300:
                brief = brief[:300] + "…"
            msg = (f"Gemini 服务暂时不可用（HTTP {status}）："
                   "通常是网关或后端瞬时故障，程序已自动重试，仍失败请稍后重试。")
            return f"{msg}\n原始错误：{brief}" if brief else msg
        return f"Gemini 接口错误（HTTP {status}）：{detail}"

    # ── 流式解析 ──────────────────────────────────────────
    def _stream_once(self, model: str, payload: Dict[str, Any],
                     callback: Callable[[str, str], None],
                     stop_check: Optional[Callable[[], bool]],
                     state: Dict[str, Any]) -> None:
        resp = self._open_stream(model, payload)
        try:
            buffer: List[str] = []
            for raw_line in resp.iter_lines(chunk_size=1024):
                if stop_check and stop_check():
                    state["finish_reason"] = "stopped"
                    break
                if raw_line is None:
                    continue
                line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, bytes) else raw_line
                if line == "":
                    if buffer:
                        self._handle_sse_data("\n".join(buffer), callback, state)
                        buffer = []
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    buffer.append(line[5:].lstrip())
                    continue
                # 有些代理会把 event: 行也塞进来；忽略
            if buffer:
                self._handle_sse_data("\n".join(buffer), callback, state)
        finally:
            try:
                resp.close()
            except Exception:
                pass

    def _handle_sse_data(self, data: str, callback: Callable[[str, str], None],
                         state: Dict[str, Any]) -> None:
        data = (data or "").strip()
        if not data or data == "[DONE]":
            return
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError:
            return

        feedback = chunk.get("promptFeedback") or {}
        if feedback.get("blockReason"):
            raise GeminiAPIError(
                f"Gemini 因安全策略拒绝了本次请求（{feedback.get('blockReason')}）。"
                "请调整输入内容后重试。"
            )

        for cand in chunk.get("candidates") or []:
            # finishReason 可能出现在没有 content 的 chunk 里
            fr = cand.get("finishReason")
            if fr:
                state["finish_reason"] = fr
            token = cand.get("continuationToken")
            if token:
                state["continuation_token"] = token

            content = cand.get("content") or {}
            for part in content.get("parts") or []:
                if not isinstance(part, dict):
                    continue
                text = part.get("text")
                fc = part.get("functionCall")

                if fc:
                    name = fc.get("name") or ""
                    call_id = fc.get("id") or f"gemini_{uuid.uuid4().hex[:12]}"
                    # 写回 id：后续 functionResponse 需要匹配
                    fc["id"] = call_id
                    key = call_id
                    if key not in state["seen_calls"]:
                        state["seen_calls"].add(key)
                        state["emitted"] = True
                        args = fc.get("args") or {}
                        state["tool_calls"].append({
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(args, ensure_ascii=False),
                            },
                        })
                        state["parts"].append(part)
                    continue

                # 保留 text / thought / 仅签名 part：
                # 函数调用轮需要把这一段完整回传（含前导文本与 thoughtSignature）
                state["parts"].append(part)

                if text is not None and text != "":
                    state["emitted"] = True
                    if part.get("thought"):
                        state["thinking_parts"].append(text)
                        callback("thinking", text)
                    else:
                        state["content_parts"].append(text)
                        callback("content", text)

    # ── 对外接口 ──────────────────────────────────────────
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
        payload = self._build_payload(
            messages, tools, model, max_tokens, temperature, thinking_level
        )
        had_images = has_images(messages)

        state: Dict[str, Any] = {
            "content_parts": [],
            "thinking_parts": [],
            "tool_calls": [],
            "parts": [],
            "seen_calls": set(),
            "finish_reason": "STOP",
            "continuation_token": None,
            "usage": {},
            "emitted": False,
        }

        try:
            hops = 0
            while True:
                self._stream_once(model, payload, callback, stop_check, state)
                hops += 1
                if state["finish_reason"] == "stopped":
                    break
                if state["finish_reason"] != "CONTINUATION":
                    break
                if not state.get("continuation_token"):
                    break
                if hops >= MAX_CONTINUATION_HOPS:
                    break
                # 长输出续写：同一请求 + 最新 continuationToken，
                # 不把半截输出塞回 contents（官方 long-decode 规则）。
                payload = dict(payload)
                payload["continuationToken"] = state["continuation_token"]

            fr = state["finish_reason"]
            if fr in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"):
                raise GeminiAPIError(
                    f"Gemini 因内容安全策略中止了输出（{fr}），请调整输入后重试。"
                )
            if fr == "MALFORMED_FUNCTION_CALL":
                raise GeminiAPIError("Gemini 生成的函数调用格式错误，请重试或简化工具参数。")

            tool_calls = state["tool_calls"]
            if tool_calls:
                finish_reason = "tool_calls"
            elif fr == "MAX_TOKENS":
                finish_reason = "max_tokens"
            elif fr == "stopped":
                finish_reason = "stopped"
            else:
                finish_reason = "stop"

            content = "".join(state["content_parts"])
            thinking = "".join(state["thinking_parts"])

            provider_extra: Dict[str, Any] = {"gemini_model": model}
            if tool_calls:
                # 函数调用轮必须完整回传 parts（含签名）
                provider_extra["gemini_parts"] = state["parts"]
            else:
                # 纯文本：只存最后一个签名，避免 chat.json 文本翻倍
                sig = None
                for p in reversed(state["parts"]):
                    if p.get("thoughtSignature"):
                        sig = p["thoughtSignature"]
                        break
                if sig:
                    provider_extra["gemini_signature"] = sig

            if finish_reason == "max_tokens" and not content and not tool_calls:
                callback(
                    "error",
                    "Gemini 的思考过程耗尽了 maxOutputTokens，未产生正文。"
                    "请在全局设置中提高 Max Tokens，或把思考深度调低。",
                )
                return {
                    "content": "",
                    "thinking": thinking,
                    "tool_calls": [],
                    "finish_reason": "error",
                    "provider_extra": provider_extra,
                }

            return {
                "content": content,
                "thinking": thinking,
                "tool_calls": tool_calls,
                "finish_reason": finish_reason,
                "provider_extra": provider_extra,
            }

        except GeminiAPIError as exc:
            # 只有错误明确指向“不支持图片/视觉”且尚未输出内容时才回退
            if (had_images and not state.get("emitted")
                    and is_vision_unsupported_error(str(exc))):
                fallback = self.chat_with_tools(
                    strip_images(messages), tools, callback, model,
                    max_tokens, temperature, stop_check, thinking_level,
                )
                if isinstance(fallback, dict) and fallback.get("finish_reason") != "error":
                    extra = fallback.get("provider_extra") or {}
                    extra["vision_fallback"] = True
                    fallback["provider_extra"] = extra
                return fallback
            callback("error", str(exc))
            return {
                "content": "",
                "thinking": "".join(state["thinking_parts"]),
                "tool_calls": [],
                "finish_reason": "error",
                "provider_extra": {},
            }
        except requests.exceptions.Timeout:
            callback("error", "Gemini 请求超时：长任务可在设置中提高 Max Tokens 后重试，或稍后再试。")
            return {"content": "", "thinking": "", "tool_calls": [],
                    "finish_reason": "error", "provider_extra": {}}
        except requests.exceptions.RequestException as exc:
            callback("error", f"无法连接 Gemini：请检查网络 / 代理。\n原始错误：{exc}")
            return {"content": "", "thinking": "", "tool_calls": [],
                    "finish_reason": "error", "provider_extra": {}}
        except Exception as exc:  # noqa: BLE001
            callback("error", friendly_error(self.platform, exc))
            return {"content": "", "thinking": "", "tool_calls": [],
                    "finish_reason": "error", "provider_extra": {}}


class GoogleOpenAIPort(OpenAICompatPort):
    """Google Gemini 的 OpenAI 兼容端点（保留旧接入方式）。"""

    platform = "Google"
    default_model = "gemini-4-argon"

    def __init__(self, api_key: str, base_url: str = GEMINI_OPENAI_BASE_URL):
        super().__init__(api_key=api_key, base_url=base_url)

    def _temperature_supported(self, model: str) -> bool:
        return _supports_sampling(model)
