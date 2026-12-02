# -*- coding: utf-8 -*-
"""图片/视觉输入与“模型不支持视觉时回退文本”的测试（不联网）"""
import json
import os
import sys
from types import SimpleNamespace

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from func.chatbot.vision import (
    has_images, strip_images, is_vision_unsupported_error,
)
from func.chatbot.gemini_port import GeminiToolsPort, build_contents
from func.chatbot.qwen_tools_port import QwenToolsPort


IMAGE_MSG = {
    "role": "user",
    "content": [
        {"type": "text", "text": "看看这张图"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ],
}


def test_has_and_strip_images():
    assert has_images([IMAGE_MSG])
    stripped = strip_images([IMAGE_MSG])
    assert not has_images(stripped)
    assert "图片已省略" in stripped[0]["content"][-1]["text"]
    # 原消息不被修改
    assert has_images([IMAGE_MSG])


def test_vision_error_markers():
    assert is_vision_unsupported_error("Invalid image_url: model does not support image input")
    assert is_vision_unsupported_error("This model does not support vision")
    assert is_vision_unsupported_error("多模态输入不支持")
    assert not is_vision_unsupported_error("content_filter triggered")
    assert not is_vision_unsupported_error("429 rate limit")


def test_gemini_inline_data():
    contents, _ = build_contents([IMAGE_MSG])
    parts = contents[0]["parts"]
    assert any("inlineData" in p for p in parts)
    inline = next(p["inlineData"] for p in parts if "inlineData" in p)
    assert inline["mimeType"] == "image/png"
    assert inline["data"] == "AAAA"


def test_openai_compat_vision_fallback():
    class FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **params):
            self.calls.append(params)
            if has_images(params["messages"]):
                raise Exception(
                    "Invalid image_url: this model does not support image input"
                )
            return [SimpleNamespace(
                choices=[SimpleNamespace(
                    delta=SimpleNamespace(content="文本回退 ok",
                                          reasoning_content=None,
                                          tool_calls=None),
                    finish_reason="stop",
                )]
            )]

    port = QwenToolsPort(api_key="test")
    fake = FakeCompletions()
    port.client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    events = []
    result = port.chat_with_tools(
        messages=[IMAGE_MSG],
        tools=[],
        callback=lambda t, d: events.append((t, d)),
        model="any-model",
    )
    assert result["content"] == "文本回退 ok"
    assert result["provider_extra"]["vision_fallback"] is True
    assert len(fake.calls) == 2
    # 第二次请求不再包含图片块
    assert not has_images(fake.calls[1]["messages"])
    assert any("文本回退 ok" in d for _, d in events)


class FakeResp:
    def __init__(self, lines=None, status_code=200, text=""):
        self.lines = lines or []
        self.status_code = status_code
        self._text = text

    def iter_lines(self, chunk_size=1024):
        for line in self.lines:
            yield line.encode("utf-8")

    def close(self):
        pass

    @property
    def text(self):
        return self._text


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, headers=None, stream=True, timeout=None):
        self.calls.append({"url": url, "json": json})
        return self.responses.pop(0)


def test_gemini_vision_fallback():
    error_body = json.dumps({
        "error": {"message": "Inline data is not supported for this model"}
    })
    ok_lines = [
        "data: " + json.dumps({
            "candidates": [{
                "content": {"parts": [{"text": "Gemini 文本回退"}]},
                "finishReason": "STOP",
            }]
        }),
        "",
    ]
    port = GeminiToolsPort(api_key="test")
    port.session = FakeSession([
        FakeResp(status_code=400, text=error_body),
        FakeResp(lines=ok_lines),
    ])
    result = port.chat_with_tools(
        messages=[IMAGE_MSG],
        tools=[],
        model="any-gemini-model",
    )
    assert result["content"] == "Gemini 文本回退"
    assert result["provider_extra"]["vision_fallback"] is True
    assert len(port.session.calls) == 2
    second_contents = port.session.calls[1]["json"]["contents"]
    assert "inlineData" not in json.dumps(second_contents)
