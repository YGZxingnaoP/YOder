# -*- coding: utf-8 -*-
"""上下文修复 / 裁剪测试（避免 API 400）"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from func.agent.context import prepare_messages, repair_tool_pairs


def test_repairs_missing_tool_result():
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "", "tool_calls": [{
            "id": "", "type": "function",
            "function": {"name": "read", "arguments": "{}"},
        }]},
        {"role": "user", "content": "again"},
    ]
    out = repair_tool_pairs(messages)
    assistant = next(m for m in out if m.get("role") == "assistant")
    assert assistant["tool_calls"][0]["id"], "空 id 必须被补上"
    tool = next(m for m in out if m.get("role") == "tool")
    assert tool["tool_call_id"] == assistant["tool_calls"][0]["id"]
    assert "缺少" in tool["content"]


def test_drops_orphan_tool_and_empty_assistant():
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "tool", "tool_call_id": "orphan", "content": "x"},
        {"role": "assistant", "content": "   "},
        {"role": "assistant", "content": "ok"},
    ]
    out = repair_tool_pairs(messages)
    assert all(m.get("role") != "tool" for m in out)
    assert [m["content"] for m in out if m.get("role") == "assistant"] == ["ok"]


def test_trim_keeps_full_round_and_tool_pairs():
    messages = []
    for i in range(5):
        messages.append({"role": "user", "content": f"u{i}"})
        messages.append({"role": "assistant", "content": "", "tool_calls": [{
            "id": f"c{i}", "type": "function",
            "function": {"name": "bash", "arguments": "{}"},
        }]})
        messages.append({"role": "tool", "tool_call_id": f"c{i}", "name": "bash",
                         "content": "ok"})
        messages.append({"role": "assistant", "content": f"a{i}"})
    out = prepare_messages(messages, memory_rounds=2)
    assert out[0]["role"] == "user"
    assert out[0]["content"] == "u3"
    assert len([m for m in out if m.get("role") == "user"]) == 2
    # 最后一条 assistant 之前必须有完整 tool 结果
    tool_msgs = [m for m in out if m.get("role") == "tool"]
    assert len(tool_msgs) == 2


def test_keep_gemini_parts_metadata():
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "x", "gemini_parts": [{"text": "x"}]},
    ]
    out = prepare_messages(messages, memory_rounds=10)
    assert out[-1]["gemini_parts"] == [{"text": "x"}]


def test_todolist_persists_per_chat():
    from func.tools.builtin.todolist_tool import (
        TodoListTool, get_chat_tasks, clear_chat_tasks,
    )

    chat = "todo_scope_test"
    clear_chat_tasks(chat)
    try:
        t1 = TodoListTool()
        r = t1.execute({"action": "create", "title": "第一步", "_chat_id": chat})
        assert "任务已创建" in r
        # 新实例（模拟下一轮请求克隆出的工具）仍能读到同一对话的任务
        t2 = TodoListTool()
        assert [t["title"] for t in t2.get_tasks(chat)] == ["第一步"]
        r = t2.execute({"action": "update", "task_id": "task_1",
                        "status": "completed", "_chat_id": chat})
        assert "已更新" in r
        assert get_chat_tasks(chat)[0]["status"] == "completed"
        # 不同对话互不影响
        assert get_chat_tasks("another_chat") == []
    finally:
        clear_chat_tasks(chat)
