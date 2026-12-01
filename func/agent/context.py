"""
context.py - 对话上下文整理与裁剪

修复几类会让 API 直接 400 的历史问题：
  - assistant.tool_calls 没有对应的 tool 结果（生成中断/历史被删）；
  - 孤立 tool 消息（没有匹配的 assistant.tool_calls）；
  - 按“用户轮数”裁剪时从 assistant/tool 中间截断；
  - tool_call_id 为空导致 assistant 与 tool 对不上。
"""
from typing import Any, Dict, List, Optional

_REPAIR_TOOL_CONTENT = (
    "错误: 历史中缺少该工具调用的结果（上次生成可能被中断）。"
    "如需继续，请重新调用该工具。"
)


def _normalize_tool_call_ids(assistant: Dict[str, Any], seq: int) -> List[Dict[str, str]]:
    calls = assistant.get("tool_calls") or []
    result = []
    for i, tc in enumerate(calls):
        tcid = tc.get("id") or f"call_repair_{seq}_{i}"
        tc["id"] = tcid
        fn = tc.get("function") or {}
        result.append({"id": tcid, "name": fn.get("name") or "tool"})
    return result


def repair_tool_pairs(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """保证每个 assistant.tool_calls 都有配对的 tool 结果，孤立 tool 被丢弃。"""
    msgs = [m for m in messages if isinstance(m, dict)]
    out: List[Dict[str, Any]] = []
    i = 0
    while i < len(msgs):
        msg = msgs[i]
        role = msg.get("role")

        if role == "assistant":
            calls = msg.get("tool_calls") or []
            if not calls and not (msg.get("content") or "").strip() \
                    and not (msg.get("thinking") or "").strip():
                # 空 assistant 气泡（模型无内容/历史损坏）直接丢弃
                i += 1
                continue
            out.append(msg)
            if not calls:
                i += 1
                continue

            expected = _normalize_tool_call_ids(msg, i)
            expected_ids = {c["id"] for c in expected}

            # 收集紧随其后的 tool 消息（并行调用时是连续多条）
            found: Dict[str, Dict[str, Any]] = {}
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                tm = msgs[j]
                tid = tm.get("tool_call_id") or ""
                if tid in expected_ids and tid not in found:
                    found[tid] = tm
                j += 1

            for c in expected:
                if c["id"] in found:
                    out.append(found[c["id"]])
                else:
                    out.append({
                        "role": "tool",
                        "tool_call_id": c["id"],
                        "name": c["name"],
                        "content": _REPAIR_TOOL_CONTENT,
                    })
            i = j
            continue

        if role == "tool":
            # 没有前置 assistant.tool_calls 的孤立结果
            i += 1
            continue

        out.append(msg)
        i += 1
    return out


def prepare_messages(messages: List[Dict[str, Any]],
                     memory_rounds: int = 50) -> List[Dict[str, Any]]:
    """整理历史消息：修工具配对、去空消息、按轮次从 user 边界裁剪。"""
    msgs = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        if m.get("role") == "system":
            # 系统提示词由调用方单独构建，历史里不重复保留
            continue
        if m.get("role") == "assistant":
            has_tools = bool(m.get("tool_calls"))
            has_text = bool((m.get("content") or "").strip())
            has_think = bool((m.get("thinking") or "").strip())
            if not (has_tools or has_text or has_think):
                continue
        msgs.append(dict(m))

    msgs = repair_tool_pairs(msgs)

    # 按“用户轮数”裁剪：必须从 user 消息开始，避免出现孤立 assistant/tool
    if isinstance(memory_rounds, int) and memory_rounds > 0:
        user_indices = [i for i, m in enumerate(msgs) if m.get("role") == "user"]
        if len(user_indices) > memory_rounds:
            msgs = msgs[user_indices[-memory_rounds]:]

    while msgs and msgs[0].get("role") != "user":
        msgs.pop(0)

    return msgs


def context_size_hint(messages: List[Dict[str, Any]]) -> int:
    """粗略字符数，用于日志/调试（不是 token 数）。"""
    total = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, list):
            total += sum(len(str(b)) for b in content)
        total += len(str(m.get("tool_calls") or ""))
    return total
