# -*- coding: utf-8 -*-
"""
/api/chat 端到端持久化测试（假模型，不联网）

重点验证：
  - 上下文按轮裁剪只影响发给模型的副本；
  - chat.json 仍保存完整历史（旧轮次不会被裁剪写回覆盖）；
  - 工具调用/结果按 id 成对写入；
  - 工具轮之后模型继续输出。
"""
import json
import os
import shutil
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi.testclient import TestClient

from func.api import config as api_config
from func.api import chat_routes
from func.api.main import app
from func.tools.registry import ToolRegistry
from func.tools.builtin import TodoListTool


class FakePort:
    def __init__(self):
        self.calls = 0

    def chat_with_tools(self, messages, tools, callback=None, model="",
                        max_tokens=0, temperature=0, thinking_level="high",
                        stop_check=None, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return {
                "content": "",
                "thinking": "先列任务",
                "tool_calls": [{
                    "id": "call_fake_1",
                    "type": "function",
                    "function": {"name": "todolist",
                                 "arguments": json.dumps({"action": "list"})},
                }],
                "finish_reason": "tool_calls",
                "provider_extra": {},
            }
        if callback is not None:
            callback("content", "全部完成")
        return {
            "content": "全部完成",
            "thinking": "",
            "tool_calls": [],
            "finish_reason": "stop",
            "provider_extra": {},
        }


def test_chat_keeps_trimmed_history_on_disk(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="yoder_chat_test_")
    chat_id = "test_ctx_persist"
    chat_dir = os.path.join(tmp, "records", chat_id)
    os.makedirs(chat_dir, exist_ok=True)
    old_messages = []
    for i in range(2):
        old_messages.append({"role": "user", "content": f"旧问题{i}"})
        old_messages.append({"role": "assistant", "content": f"旧回答{i}"})
    with open(os.path.join(chat_dir, "chat.json"), "w", encoding="utf-8") as f:
        json.dump(old_messages, f, ensure_ascii=False)

    monkeypatch.setattr(chat_routes, "BASE_DIR", tmp, raising=False)
    monkeypatch.setattr(chat_routes, "get_config_dict", lambda: {
        "platform": "DeepSeek",
        "model": "deepseek-chat",
        "api_keys": {"DeepSeek": "test-key"},
        "max_tokens": 4096,
        "temperature": 0.7,
        "thinking_level": "high",
        "memory_rounds": 1,
        "legacy_chain": False,
        "tools_enabled": True,
        "google_api_mode": "native",
    })
    monkeypatch.setattr(
        chat_routes.ToolsPortFactory, "create",
        staticmethod(lambda **kwargs: FakePort()),
    )

    reg = ToolRegistry(project_root=tmp)
    reg.register(TodoListTool)
    monkeypatch.setattr(api_config, "tool_registry", reg)

    try:
        with TestClient(app) as client:
            resp = client.post("/api/chat", json={
                "chat_id": chat_id,
                "message": "新问题",
                "tools_enabled": True,
                "disabled_tools": [],
                "loaded_folder": "",
                "files": [],
            })
            assert resp.status_code == 200
            body = resp.text
            assert "全部完成" in body
            assert "\x04" in body or "任务列表" in body
            assert "\x07" in body  # TODOLIST 进度事件

        with open(os.path.join(chat_dir, "chat.json"), "r", encoding="utf-8") as f:
            saved = json.load(f)

        users = [m for m in saved if m.get("role") == "user"]
        # 旧的两轮 + 新问题都还在（没有被裁剪写回覆盖）
        assert [m["content"] for m in users] == ["旧问题0", "旧问题1", "新问题"]

        assistant_tools = [m for m in saved if m.get("role") == "assistant" and m.get("tool_calls")]
        assert assistant_tools and assistant_tools[0]["tool_calls"][0]["id"] == "call_fake_1"
        tool_msgs = [m for m in saved if m.get("role") == "tool"]
        assert tool_msgs and tool_msgs[0]["tool_call_id"] == "call_fake_1"
        assert saved[-1]["role"] == "assistant" and saved[-1]["content"] == "全部完成"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class CapturePort:
    def __init__(self):
        self.messages = None

    def chat_with_tools(self, messages, tools, callback=None, **kwargs):
        self.messages = messages
        if callback:
            callback("content", "看到了")
        return {
            "content": "看到了",
            "thinking": "",
            "tool_calls": [],
            "finish_reason": "stop",
            "provider_extra": {},
        }


def test_chat_sends_image_as_multimodal_block(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="yoder_vision_chat_test_")
    chat_id = "test_vision_chat"
    os.makedirs(os.path.join(tmp, "records", chat_id), exist_ok=True)
    with open(os.path.join(tmp, "records", chat_id, "chat.json"), "w",
              encoding="utf-8") as f:
        json.dump([], f)

    monkeypatch.setattr(chat_routes, "BASE_DIR", tmp, raising=False)
    monkeypatch.setattr(chat_routes, "get_config_dict", lambda: {
        "platform": "DeepSeek",
        "model": "any-vision-model",
        "api_keys": {"DeepSeek": "test-key"},
        "max_tokens": 4096,
        "temperature": 0.7,
        "thinking_level": "high",
        "memory_rounds": 50,
        "legacy_chain": False,
        "tools_enabled": True,
        "google_api_mode": "native",
    })
    port = CapturePort()
    monkeypatch.setattr(
        chat_routes.ToolsPortFactory, "create",
        staticmethod(lambda **kwargs: port),
    )

    try:
        with TestClient(app) as client:
            resp = client.post("/api/chat", json={
                "chat_id": chat_id,
                "message": "看这张图",
                "tools_enabled": True,
                "disabled_tools": [],
                "loaded_folder": "",
                "files": [{
                    "name": "shot.png",
                    "size": 4,
                    "kind": "image",
                    "mime": "image/png",
                    "content": "",
                    "data_url": "data:image/png;base64,AAAA",
                }],
            })
            assert resp.status_code == 200
            assert "看到了" in resp.text

        # 发给模型的 user content 必须是多模态块
        last_user = [m for m in port.messages if m.get("role") == "user"][-1]
        assert isinstance(last_user["content"], list)
        assert any(b.get("type") == "image_url" for b in last_user["content"])

        # 历史落盘不保存 base64，只保留图片元数据
        with open(os.path.join(tmp, "records", chat_id, "chat.json"),
                  "r", encoding="utf-8") as f:
            saved = json.load(f)
        user = [m for m in saved if m.get("role") == "user"][-1]
        assert user["files_full"][0]["kind"] == "image"
        assert "data_url" not in user["files_full"][0]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
