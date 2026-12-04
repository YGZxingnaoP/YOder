# -*- coding: utf-8 -*-
"""
Gemini 原生端口测试（不依赖网络 / API Key）

覆盖：
  - 请求体：systemInstruction / tools.functionDeclarations / thinkingConfig
  - 流式解析：thinking、正文、thoughtSignature、functionCall
  - 函数调用历史回传：原样带签名 + functionResponse 分组
  - 长输出 continuationToken 续写
  - 错误信息翻译
"""
import json
import os
import sys
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from func.chatbot.gemini_port import (
    GeminiToolsPort,
    build_contents,
    _clean_schema,
    DUMMY_THOUGHT_SIGNATURE,
)


def sse(*chunks) -> bytes:
    lines = []
    for c in chunks:
        lines.append("data: " + json.dumps(c, ensure_ascii=False))
        lines.append("")
    return lines


class FakeResponse:
    def __init__(self, lines=None, status_code=200, text="", headers=None):
        self.lines = lines or []
        self.status_code = status_code
        self._text = text
        self.headers = headers or {}
        self.closed = False

    def iter_lines(self, chunk_size=1024):
        for line in self.lines:
            yield line.encode("utf-8")

    def close(self):
        self.closed = True

    @property
    def text(self):
        return self._text


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, headers=None, stream=True, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        if not self.responses:
            raise AssertionError("没有更多假响应")
        return self.responses.pop(0)


def make_port(responses):
    port = GeminiToolsPort(api_key="test-key")
    port.session = FakeSession(responses)
    return port


def test_text_stream_and_request_shape():
    lines = sse(
        {"candidates": [{"content": {"parts": [{"text": "思考中", "thought": True}]}}]},
        {"candidates": [{
            "content": {"parts": [{"text": "你好", "thoughtSignature": "SIG_TEXT"}]},
            "finishReason": "STOP",
            "usageMetadata": {"totalTokenCount": 10},
        }]},
    )
    port = make_port([FakeResponse(lines)])
    events = []

    result = port.chat_with_tools(
        messages=[
            {"role": "system", "content": "你是助手"},
            {"role": "user", "content": "hi"},
        ],
        tools=[{
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "weather",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                    "additionalProperties": False,
                },
            },
        }],
        callback=lambda t, d: events.append((t, d)),
        model="gemini-4-argon",
        max_tokens=65536,
        temperature=0.7,
        thinking_level="high",
    )

    assert result["content"] == "你好"
    assert result["thinking"] == "思考中"
    assert result["tool_calls"] == []
    assert result["provider_extra"]["gemini_signature"] == "SIG_TEXT"
    assert ("thinking", "思考中") in events and ("content", "你好") in events

    body = port.session.calls[0]["json"]
    assert body["systemInstruction"]["parts"][0]["text"] == "你是助手"
    assert body["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]
    gc = body["generationConfig"]
    assert gc["maxOutputTokens"] == 65536
    assert gc["thinkingConfig"] == {"thinkingLevel": "HIGH", "includeThoughts": True}
    # Gemini 4 忽略 temperature，不应发送
    assert "temperature" not in gc
    decl = body["tools"][0]["functionDeclarations"][0]
    assert decl["name"] == "get_weather"
    assert "additionalProperties" not in decl["parameters"]
    assert "api_key=test-key" not in port.session.calls[0]["url"]


def test_function_call_stream_and_replay_with_signature():
    first = FakeResponse(sse({
        "candidates": [{
            "content": {"parts": [
                {"text": "我来查一下"},
                {"functionCall": {"name": "get_weather", "args": {"city": "Paris"}},
                 "thoughtSignature": "FC_SIG"},
            ]},
            "finishReason": "STOP",
        }],
    }))
    second = FakeResponse(sse({
        "candidates": [{
            "content": {"parts": [{"text": "巴黎晴"}]},
            "finishReason": "STOP",
        }],
    }))
    port = make_port([first, second])

    r1 = port.chat_with_tools(
        messages=[{"role": "user", "content": "巴黎天气"}],
        tools=[{"type": "function", "function": {"name": "get_weather"}}],
        model="gemini-4-argon",
    )
    assert len(r1["tool_calls"]) == 1
    call_id = r1["tool_calls"][0]["id"]
    assert call_id
    assert r1["content"] == "我来查一下"
    assert r1["provider_extra"]["gemini_parts"][0]["text"] == "我来查一下"

    assistant = {
        "role": "assistant",
        "content": r1["content"],
        "tool_calls": r1["tool_calls"],
        **r1["provider_extra"],
    }
    messages = [
        {"role": "user", "content": "巴黎天气"},
        assistant,
        {"role": "tool", "tool_call_id": call_id, "name": "get_weather",
         "content": "晴，20C"},
    ]
    r2 = port.chat_with_tools(
        messages=messages,
        tools=[{"type": "function", "function": {"name": "get_weather"}}],
        model="gemini-4-argon",
    )
    assert r2["content"] == "巴黎晴"

    body = port.session.calls[1]["json"]
    contents = body["contents"]
    model_parts = contents[1]["parts"]
    assert model_parts[0]["text"] == "我来查一下"
    assert model_parts[1]["functionCall"]["name"] == "get_weather"
    assert model_parts[1]["thoughtSignature"] == "FC_SIG"
    assert contents[2]["role"] == "user"
    fr = contents[2]["parts"][0]["functionResponse"]
    assert fr["name"] == "get_weather"
    assert fr["id"] == call_id
    assert "晴" in fr["response"]["output"]


def test_foreign_tool_history_uses_dummy_signature():
    messages = [
        {"role": "user", "content": "go"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": "call_x", "type": "function",
                "function": {"name": "read", "arguments": "{\"file_path\": \"a.txt\"}"},
            }],
        },
        {"role": "tool", "tool_call_id": "call_x", "name": "read", "content": "hello"},
        {"role": "user", "content": "continue"},
    ]
    contents, _ = build_contents(messages)
    fc_part = contents[1]["parts"][0]
    assert fc_part["functionCall"]["args"] == {"file_path": "a.txt"}
    assert fc_part["thoughtSignature"] == DUMMY_THOUGHT_SIGNATURE
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "read"


def test_text_history_replays_signature():
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello", "gemini_signature": "SIG_TEXT"},
        {"role": "user", "content": "again"},
    ]
    contents, _ = build_contents(messages)
    assert contents[1]["parts"][0] == {
        "text": "hello", "thoughtSignature": "SIG_TEXT"
    }


def test_continuation_token():
    first = FakeResponse(sse({
        "candidates": [{
            "content": {"parts": [{"text": "A"}]},
            "finishReason": "CONTINUATION",
            "continuationToken": "TOK1",
        }],
    }))
    second = FakeResponse(sse({
        "candidates": [{
            "content": {"parts": [{"text": "B"}]},
            "finishReason": "STOP",
        }],
    }))
    port = make_port([first, second])
    result = port.chat_with_tools(
        messages=[{"role": "user", "content": "long"}],
        tools=[],
        model="gemini-4-argon",
        max_tokens=100000,
    )
    assert result["content"] == "AB"
    assert len(port.session.calls) == 2
    assert port.session.calls[1]["json"]["continuationToken"] == "TOK1"
    assert result["finish_reason"] == "stop"


def test_http_error_message():
    body = json.dumps({"error": {"message": "API key not valid. Please pass a valid API key."}})
    port = make_port([FakeResponse(status_code=400, text=body)])
    errors = []
    result = port.chat_with_tools(
        messages=[{"role": "user", "content": "hi"}],
        tools=[],
        model="gemini-4-argon",
        callback=lambda t, d: errors.append((t, d)) if t == "error" else None,
    )
    assert result["finish_reason"] == "error"
    assert any("Key" in d for _, d in errors)


def test_503_retries_then_succeeds():
    lines = sse({"candidates": [{
        "content": {"parts": [{"text": "ok"}]},
        "finishReason": "STOP",
    }]})
    err = '{"error": {"message": "backend unavailable"}}'
    port = make_port([
        FakeResponse(status_code=503, text=err),
        FakeResponse(status_code=503, text=err),
        FakeResponse(lines),
    ])
    with mock.patch("func.chatbot.gemini_port.time.sleep") as sleep:
        result = port.chat_with_tools(
            messages=[{"role": "user", "content": "hi"}],
            tools=[], model="gemini-4-hydrogen",
        )
    assert result["content"] == "ok"
    assert result["finish_reason"] == "stop"
    assert len(port.session.calls) == 3
    assert [c.args[0] for c in sleep.call_args_list] == [1.0, 2.0]


def test_503_retry_exhausted_reports_detail():
    err = '{"error": {"message": "backend unavailable"}}'
    port = make_port([FakeResponse(status_code=503, text=err) for _ in range(4)])
    errors = []
    with mock.patch("func.chatbot.gemini_port.time.sleep"):
        result = port.chat_with_tools(
            messages=[{"role": "user", "content": "hi"}],
            tools=[], model="gemini-4-hydrogen",
            callback=lambda t, d: errors.append(d) if t == "error" else None,
        )
    assert result["finish_reason"] == "error"
    assert len(port.session.calls) == 4
    assert "503" in errors[0]
    assert "backend unavailable" in errors[0]


def test_schema_cleaning():
    cleaned = _clean_schema({
        "type": "object",
        "additionalProperties": False,
        "$schema": "x",
        "properties": {
            "a": {"type": ["string", "null"], "default": ""},
            "b": {"type": "array", "items": {"type": "number", "examples": [1]}},
        },
        "required": ["a"],
    })
    assert "additionalProperties" not in cleaned
    assert "$schema" not in cleaned
    assert cleaned["properties"]["a"]["type"] == "string"
    assert cleaned["properties"]["a"]["nullable"] is True
    assert cleaned["properties"]["b"]["items"]["type"] == "number"
    assert "examples" not in cleaned["properties"]["b"]["items"]
