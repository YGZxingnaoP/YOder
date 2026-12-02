# -*- coding: utf-8 -*-
"""view_image 工具与 Agent 主动查看图片的测试"""
import asyncio
import json
import os
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from func.tools.builtin import ViewImageTool
from func.tools.registry import ToolRegistry
from func.tools.executor import ToolExecutor
from func.agent.goal_executor import GoalExecutor


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def test_view_image_tool_loads_data_url():
    with tempfile.TemporaryDirectory() as tmp:
        img = os.path.join(tmp, "shot.png")
        with open(img, "wb") as f:
            f.write(PNG_BYTES)
        tool = ViewImageTool(project_root=tmp)
        result = tool.execute({"file_path": "shot.png"})
        assert "图片已加载" in result
        assert tool.last_image["mime"] == "image/png"
        assert tool.last_image["data_url"].startswith("data:image/png;base64,")

        bad = tool.execute({"file_path": "nope.txt"})
        assert "不存在" in bad

        txt = os.path.join(tmp, "note.txt")
        with open(txt, "w", encoding="utf-8") as f:
            f.write("hello")
        bad = tool.execute({"file_path": "note.txt"})
        assert "不支持" in bad


class FakePort:
    def __init__(self, image_path):
        self.image_path = image_path
        self.calls = 0
        self.second_messages = None

    def chat_with_tools(self, messages, tools, callback=None, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return {
                "content": "",
                "thinking": "",
                "tool_calls": [{
                    "id": "call_img_1",
                    "type": "function",
                    "function": {
                        "name": "view_image",
                        "arguments": json.dumps({"file_path": self.image_path}),
                    },
                }],
                "finish_reason": "tool_calls",
                "provider_extra": {},
            }
        self.second_messages = messages
        if callback:
            callback("content", "图片看完了")
        return {
            "content": "图片看完了",
            "thinking": "",
            "tool_calls": [],
            "finish_reason": "stop",
            "provider_extra": {},
        }


def test_agent_can_proactively_view_image():
    with tempfile.TemporaryDirectory() as tmp:
        img = os.path.join(tmp, "shot.png")
        with open(img, "wb") as f:
            f.write(PNG_BYTES)

        reg = ToolRegistry(project_root=tmp)
        reg.register(ViewImageTool)
        port = FakePort("shot.png")
        executor = GoalExecutor(
            tools_port=port,
            tool_registry=reg,
            tool_executor=ToolExecutor(reg),
            chat_id="img_chat",
        )

        async def run():
            items = []
            async for item in executor.execute(
                messages=[{"role": "user", "content": "看看 shot.png"}],
                system_msg={"role": "system", "content": "test"},
                tools=reg.get_schemas(),
                model="any-vision-model",
                max_tokens=1024,
                temperature=0.1,
            ):
                items.append(item)
            return items

        items = asyncio.run(run())
        assert any("图片看完了" in i for i in items)
        assert port.calls == 2
        # 第二次请求里应有隐藏的 user 图片消息
        image_msgs = [
            m for m in port.second_messages
            if m.get("_synthetic") and isinstance(m.get("content"), list)
        ]
        assert image_msgs
        assert any(b.get("type") == "image_url" for b in image_msgs[0]["content"])
