# -*- coding: utf-8 -*-
"""
工具确认链路回归测试（后端协议级，自包含，不依赖 UI / API Key / 真实模型）

目的：验证 GoalExecutor 的“工具确认”链路：
    AI 返回工具调用
      → \x03 (tool_call 广播)
      → 命中 needs_user_confirm 后 \x05 (等待用户确认)
      → 决策：允许 / 拒绝 / 超时 / 停止
      → \x04 (工具执行结果)  或  拒绝/停止文案

覆盖场景：
  A) allow    : 收到 \\x05 后回传 allow  → 断言出现 \\x04 且工具真实执行（env\\python.exe -V）
  B) reject   : 收到 \\x05 后回传 reject → 断言 \\x04 内容为“用户拒绝了工具 bash 的执行”
  C) 超时     : 不回传 → 断言短暂后自动按“确认超时”拒绝（证明不会永久卡死）
  D) 停止     : 收到 \\x05 后置停止标志、不回传 → 断言停止生效（用户停止了生成）
  E) 免确认   : bash 普通命令(dir) 不产生 \\x05，直接执行（证明“只高危才确认”生效）

运行方式（在项目根 D:\\YOder 下）：
    env\\python.exe tests\\test_confirm_flow.py
"""
import asyncio
import json
import os
import sys
import time

# 让 import func.* 可用（脚本位于 tests/ 下）
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from func.tools import runtime as tool_runtime
from func.tools.registry import ToolRegistry
from func.tools.executor import ToolExecutor
from func.tools.builtin import BashTool
from func.agent.goal_executor import GoalExecutor

NEED_CONFIRM_CMD = 'env\\python.exe -c "print(\'Python OK\')"'  # 执行代码 → 命中确认
PLAIN_CMD = "dir /b"                          # dir 不在确认分类 → 不弹


# ── 假 AI：返回脚本化结果（第1轮=工具调用, 之后=最终文本）────────────
class FakePort:
    """模拟 tools_port.chat_with_tools：第一轮返回带 tool_calls 的结果，之后返回最终文本"""
    def __init__(self, command: str, tool_name: str = "bash"):
        self.command = command
        self.tool_name = tool_name
        self.calls = 0

    def chat_with_tools(self, messages=None, tools=None, callback=None,
                        model=None, max_tokens=None, temperature=None,
                        thinking_level=None, stop_check=None):
        self.calls += 1
        if self.calls == 1:
            return {
                "content": "",
                "thinking": "",
                "reasoning_content": "",
                "finish_reason": "tool_calls",
                "tool_calls": [{
                    "id": "call_test_001",
                    "type": "function",
                    "function": {
                        "name": self.tool_name,
                        "arguments": json.dumps({"command": self.command}, ensure_ascii=False),
                    },
                }],
            }
        return {
            "content": "ok done",
            "thinking": "",
            "reasoning_content": "",
            "finish_reason": "stop",
            "tool_calls": [],
        }


def make_tools():
    reg = ToolRegistry(project_root=BASE)
    reg.register(BashTool)
    return reg, ToolExecutor(reg)


def _chat_id(tag: str) -> str:
    return f"tcf_{tag}_{int(time.time() * 1000)}"


def _new_msg():
    return {"role": "system", "content": "test"}


# ── 事件采集 ──────────────────────────────────────────────────────
def _kind_of(item: str):
    if item.startswith("\x01"):
        return "01-thinking"
    if item.startswith("\x02"):
        return "02-content"
    if item.startswith("\x03"):
        return "03-tool_call"
    if item.startswith("\x04"):
        return "04-tool_result"
    if item.startswith("\x05"):
        return "05-confirm"
    return "txt"


async def run_case(tag: str, command: str, *, on_confirm=None, stop_after_confirm=False):
    """
    on_confirm: 收到 \\x05 后的回调函数(注入 decision dict)，返回 None 则不回传
    stop_after_confirm: 收到 \\x05 后把停止标志置 True（模拟用户点停止，不回传）
    """
    chat_id = _chat_id(tag)
    stop_flag = {"v": False}

    def should_stop():
        return stop_flag["v"]

    reg, executor = make_tools()
    fake = FakePort(command)
    goal = GoalExecutor(
        tools_port=fake,
        tool_registry=reg,
        tool_executor=executor,
        chat_id=chat_id,
        chat_file="",
    )

    events = []          # 收到的协议事件 (kind, payload)
    confirm_fired = {"at": None}
    try:
        async for item in goal.execute(
            messages=[],
            system_msg=_new_msg(),
            tools=[],
            model="fake",
            max_tokens=128,
            temperature=0.0,
            thinking_level="low",
            should_stop=should_stop,
            chat_file="",
            confirm_enabled=True,
        ):
            kind = _kind_of(item)
            payload = item[1:] if kind != "txt" else item
            events.append((kind, payload))
            if kind == "05-confirm":
                confirm_fired["at"] = len(events)
                try:
                    req = json.loads(payload)
                    req_id = req.get("req_id", "")
                except Exception:
                    req_id = ""
                if stop_after_confirm:
                    stop_flag["v"] = True          # 模拟用户点停止（不 resolve）
                elif on_confirm is not None:
                    decision = on_confirm(req)
                    if decision is not None:
                        tool_runtime.resolve_confirm(req_id, decision)
                # 给 _await_decision 一点轮询时间
                await asyncio.sleep(0.05)

        result = goal.result
    finally:
        tool_runtime.cancel_confirm_by_chat(chat_id)
        tool_runtime.clear_auto_approve(chat_id)

    return {"tag": tag, "events": events, "confirm_fired": confirm_fired, "result": result}


def has(events, kind, text=None):
    for k, payload in events:
        if k == kind and (text is None or text in (payload if isinstance(payload, str) else "")):
            return True
    return False


def text_of(events, kind):
    return "\n".join(p for k, p in events if k == kind)


# ── 各场景 ────────────────────────────────────────────────────────
async def case_allow():
    r = await run_case("A_allow", NEED_CONFIRM_CMD,
                       on_confirm=lambda req: {"action": "allow", "remember": ""})
    checks = [
        ("出现工具调用 \\x03", has(r["events"], "03-tool_call")),
        ("出现确认请求 \\x05", r["confirm_fired"]["at"] is not None),
        ("确认后出现执行结果 \\x04", has(r["events"], "04-tool_result")),
        ("\\x04 内容是真实命令输出(Python)", "Python" in text_of(r["events"], "04-tool_result")),
        ("允许后未被判定停止", not r["result"].get("stopped")),
    ]
    return r, checks


async def case_reject():
    r = await run_case("B_reject", NEED_CONFIRM_CMD,
                       on_confirm=lambda req: {"action": "reject", "reason": "测试拒绝"})
    checks = [
        ("出现确认请求 \\x05", r["confirm_fired"]["at"] is not None),
        ("\\x04 带拒绝文案", has(r["events"], "04-tool_result", "用户拒绝了工具 bash 的执行")),
        ("拒绝文案带原因(测试拒绝)", has(r["events"], "04-tool_result", "测试拒绝")),
    ]
    return r, checks


async def case_timeout():
    old = tool_runtime.CONFIRM_TIMEOUT
    tool_runtime.CONFIRM_TIMEOUT = 2   # 临时缩短，验证超时兜底
    try:
        t0 = time.time()
        r = await run_case("C_timeout", NEED_CONFIRM_CMD)   # 不回传
        cost = time.time() - t0
    finally:
        tool_runtime.CONFIRM_TIMEOUT = old
    checks = [
        ("出现确认请求 \\x05", r["confirm_fired"]["at"] is not None),
        ("超时后被自动拒绝(确认超时)", has(r["events"], "04-tool_result", "确认超时")),
        ("约2秒内返回(未永久卡死)", cost < 6),
    ]
    return r, checks


async def case_stop():
    r = await run_case("D_stop", NEED_CONFIRM_CMD, stop_after_confirm=True)
    checks = [
        ("出现确认请求 \\x05", r["confirm_fired"]["at"] is not None),
        ("停止生效(stopped=True)", r["result"].get("stopped") is True),
        ("\\x04 带停止文案", has(r["events"], "04-tool_result", "用户停止了生成")),
    ]
    return r, checks


async def case_plain():
    r = await run_case("E_plain", PLAIN_CMD)   # dir 不需要确认
    checks = [
        ("普通命令未弹确认(无 \\x05)", r["confirm_fired"]["at"] is None),
        ("直接出现执行结果 \\x04", has(r["events"], "04-tool_result")),
    ]
    return r, checks


def dump_events(r):
    print(f"  [事件流] {r['tag']}:")
    for k, p in r["events"]:
        s = (p[:80] + ("…" if len(p) > 80 else "")) if isinstance(p, str) else p
        print(f"    <{k}> {s}")
    print(f"  [result] stopped={r['result'].get('stopped')} tool_calls={r['result'].get('tool_calls')} iterations={r['result'].get('iterations')}")


async def main():
    print("=" * 72)
    print("工具确认链路测试  (5 个场景)")
    print("=" * 72)

    overall_ok = True
    cases = [
        ("A 高危+允许", case_allow),
        ("B 高危+拒绝", case_reject),
        ("C 高危+不回传(超时)", case_timeout),
        ("D 高危+点停止", case_stop),
        ("E 普通命令(免确认)", case_plain),
    ]
    for title, fn in cases:
        print(f"\n▶ {title}")
        try:
            r, checks = await fn()
        except Exception as e:
            print(f"  ✗ 场景异常: {type(e).__name__}: {e}")
            overall_ok = False
            continue
        dump_events(r)
        ok = all(v for _, v in checks)
        overall_ok = overall_ok and ok
        for name, passed in checks:
            print(f"  {'✓' if passed else '✗'} {name}")

    print("\n" + "=" * 72)
    print("总体结果: " + ("全部通过 ✅" if overall_ok else "存在失败 ❌"))
    print("=" * 72)
    return 0 if overall_ok else 1


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)


def test_confirm_flow():
    """pytest 入口：所有确认场景都应通过。"""
    assert asyncio.run(main()) == 0
