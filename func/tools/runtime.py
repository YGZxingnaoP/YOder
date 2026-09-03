"""
工具运行时状态（跨请求共享但按 chat 隔离）
  - 运行中的子进程表：用户点“停止”/断连时按 chat_id 统一杀进程树
  - 用户确认等待表：bash 等危险工具执行前/执行中等待前端确认
"""
import asyncio
import subprocess
import threading

_lock = threading.Lock()

# chat_id -> set[subprocess.Popen]
_running_procs = {}

# req_id -> {"chat_id": str, "future": asyncio.Future}
_confirm_reqs = {}

# chat_id -> threading.Event（用户停止后置位，grep/glob 等长任务可感知）
_stop_events = {}

# chat_id -> set[tool_name]（本次会话内用户已“信任”的工具，不再逐次询问）
_auto_approve = {}

# 确认超时已移除：确认弹窗未回复就一直显示，直到用户决策 / 停止 / 断连才结束
# （goal_executor._await_decision 无限等待，断连/停止通过 cancel_confirm_by_chat 置 reject 释放）


# ── 停止事件 ──────────────────────────────────

def get_stop_event(chat_id: str) -> threading.Event:
    if not chat_id:
        return threading.Event()
    with _lock:
        ev = _stop_events.get(chat_id)
        if ev is None:
            ev = threading.Event()
            _stop_events[chat_id] = ev
        return ev


def reset_stop(chat_id: str):
    """新一轮生成开始时重置停止事件（新建/清空）"""
    if not chat_id:
        return
    with _lock:
        _stop_events[chat_id] = threading.Event()


def set_stop(chat_id: str):
    if not chat_id:
        return
    with _lock:
        ev = _stop_events.get(chat_id)
        _stop_events.pop(chat_id, None)
    if ev is not None:
        ev.set()


# ── 会话内工具信任 ────────────────────────────

def is_auto_approved(chat_id: str, tool_name: str) -> bool:
    if not chat_id:
        return False
    with _lock:
        return tool_name in _auto_approve.get(chat_id, ())


def set_auto_approve(chat_id: str, tool_name: str):
    if not chat_id:
        return
    with _lock:
        _auto_approve.setdefault(chat_id, set()).add(tool_name)


def clear_auto_approve(chat_id: str):
    if not chat_id:
        return
    with _lock:
        _auto_approve.pop(chat_id, None)


def register_process(chat_id: str, proc: subprocess.Popen):
    if not chat_id or not proc or proc.poll() is not None:
        return
    with _lock:
        _running_procs.setdefault(chat_id, set()).add(proc)


def unregister_process(chat_id: str, proc: subprocess.Popen):
    if not chat_id:
        return
    with _lock:
        procs = _running_procs.get(chat_id)
        if procs:
            procs.discard(proc)
            if not procs:
                _running_procs.pop(chat_id, None)


def _kill_tree(pid: int):
    """在独立线程中 taskkill 进程树，避免阻塞事件循环"""
    def _run():
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def kill_processes(chat_id: str):
    """终止某 chat 下所有运行中的命令进程树"""
    with _lock:
        procs = list(_running_procs.get(chat_id, ()))
    for proc in procs:
        if proc.poll() is None:
            try:
                _kill_tree(proc.pid)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        unregister_process(chat_id, proc)


def new_confirm_future(chat_id: str, req_id: str) -> asyncio.Future:
    """登记一次待确认请求，返回等待用户决策的 Future"""
    loop = asyncio.get_event_loop()
    fut = loop.create_future()
    with _lock:
        _confirm_reqs[req_id] = {"chat_id": chat_id, "future": fut}
    return fut


def resolve_confirm(req_id: str, decision: dict) -> bool:
    """前端回传决策 {action: allow|reject|allow_long, timeout_seconds?: int}"""
    with _lock:
        item = _confirm_reqs.pop(req_id, None)
    if not item or item["future"].done():
        return False
    item["future"].set_result(decision or {"action": "reject"})
    return True


def cancel_confirm_by_chat(chat_id: str):
    """取消某 chat 所有未决确认（断连/停止时调用），等待方将收到 reject"""
    popped = []
    with _lock:
        for rid, it in list(_confirm_reqs.items()):
            if it["chat_id"] == chat_id:
                popped.append(it["future"])
                _confirm_reqs.pop(rid, None)
    for fut in popped:
        if not fut.done():
            fut.set_result({"action": "reject", "reason": "已取消"})
    return popped
