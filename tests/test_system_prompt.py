# -*- coding: utf-8 -*-
"""验证系统提示词确实被送到模型端口（不是只构建了没用）"""
import json
import os
import shutil
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi.testclient import TestClient

from func.api import chat_routes
from func.api.main import app


class CapturePort:
    def __init__(self):
        self.messages = None

    def chat_with_tools(self, messages, tools, callback=None, **kwargs):
        self.messages = messages
        if callback:
            callback("content", "ok")
        return {
            "content": "ok",
            "thinking": "",
            "tool_calls": [],
            "finish_reason": "stop",
            "provider_extra": {},
        }


def test_system_prompt_is_sent_to_model(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="yoder_sysprompt_test_")
    chat_id = "test_sysprompt"
    chat_dir = os.path.join(tmp, "records", chat_id)
    os.makedirs(chat_dir, exist_ok=True)
    with open(os.path.join(chat_dir, "chat.json"), "w", encoding="utf-8") as f:
        json.dump([], f)
    with open(os.path.join(chat_dir, "model.json"), "w", encoding="utf-8") as f:
        json.dump({"system_prompt": "CUSTOM_SYSTEM_RULE_123"}, f)
    # 让工作区根部至少有一个可展示条目（records 会被根目录清单跳过）
    with open(os.path.join(tmp, "app.py"), "w", encoding="utf-8") as f:
        f.write("print('x')\n")

    monkeypatch.setattr(chat_routes, "BASE_DIR", tmp, raising=False)
    monkeypatch.setattr(chat_routes, "get_config_dict", lambda: {
        "platform": "DeepSeek",
        "model": "any-model",
        "api_keys": {"DeepSeek": "test-key"},
        "max_tokens": 1024,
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
                "message": "hello",
                "tools_enabled": True,
                "disabled_tools": [],
                "loaded_folder": "",
                "files": [],
            })
            assert resp.status_code == 200

        assert port.messages, "模型端口没有收到任何 messages"
        systems = [m for m in port.messages if m.get("role") == "system"]
        assert len(systems) == 1, "系统提示词必须且只能有一条"
        content = systems[0]["content"]
        assert content.startswith("[对话自定义指令 · 最高优先级]")
        assert content.find("CUSTOM_SYSTEM_RULE_123") < content.find("你是 YOder")
        assert content.count("CUSTOM_SYSTEM_RULE_123") == 1
        assert "你是 YOder" in content
        assert "[工作区根目录（仅顶层）]" in content
        assert "[PowerShell 环境]" in content
        assert port.messages[0]["role"] == "system", "系统提示词必须位于最前面"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
