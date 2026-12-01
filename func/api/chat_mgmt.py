"""
对话管理路由（CRUD、历史、文件列表、对话级配置）
"""
import json
import os
import re
import shutil
import time
import uuid

from fastapi import APIRouter, HTTPException

from func.api.config import BASE_DIR
from func.api.models import (
    CreateChatRequest, RenameChatRequest, ChatConfigModel, SaveFilesRequest
)
from func.chatbot.memory_manager import load_memory_config, save_memory_config
from func.files_reader.locate import get_file_tree

router = APIRouter()

_CHAT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def _validate_chat_id(chat_id: str) -> str:
    """防止 ../ 之类的路径穿越，也避免把记录写到 records 之外。"""
    if (not chat_id or not _CHAT_ID_RE.fullmatch(chat_id)
            or ".." in chat_id or chat_id in (".", "..")):
        raise HTTPException(status_code=400, detail="非法的对话 ID")
    return chat_id


def _chat_dir(chat_id: str) -> str:
    return os.path.join(BASE_DIR, "records", _validate_chat_id(chat_id))


def _atomic_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ──────────────────────────────────────────────
# 对话 CRUD
# ──────────────────────────────────────────────

@router.post("/api/chats")
async def create_chat(request: CreateChatRequest):
    """创建新对话（uuid 后缀，避免同一秒内创建多个对话时互相覆盖）"""
    chat_id = f"chat_{int(time.time())}_{uuid.uuid4().hex[:6]}"

    chat_dir = _chat_dir(chat_id)
    os.makedirs(chat_dir, exist_ok=True)

    _atomic_json(os.path.join(chat_dir, "chat.json"), [])
    _atomic_json(os.path.join(chat_dir, "meta.json"), {"name": request.name})

    return {"chat_id": chat_id, "name": request.name}


@router.get("/api/chats")
async def list_chats():
    """获取对话列表（按最近修改排序）"""
    records_dir = os.path.join(BASE_DIR, "records")
    if not os.path.exists(records_dir):
        return []

    chats = []
    for item in os.listdir(records_dir):
        item_path = os.path.join(records_dir, item)
        if not os.path.isdir(item_path) or not _CHAT_ID_RE.fullmatch(item):
            continue
        chat_file = os.path.join(item_path, "chat.json")
        if not os.path.exists(chat_file):
            continue
        name = item
        meta_file = os.path.join(item_path, "meta.json")
        if os.path.exists(meta_file):
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                name = meta.get("name", item)
            except Exception:
                pass
        chats.append({
            "id": item,
            "name": name,
            "mtime": os.path.getmtime(chat_file),
        })

    chats.sort(key=lambda c: c["mtime"], reverse=True)
    for c in chats:
        c.pop("mtime", None)
    return chats


@router.patch("/api/chats/{chat_id}")
async def rename_chat(chat_id: str, request: RenameChatRequest):
    """重命名对话"""
    chat_dir = _chat_dir(chat_id)
    if not os.path.isdir(chat_dir):
        raise HTTPException(status_code=404, detail="对话不存在")

    meta_file = os.path.join(chat_dir, "meta.json")
    meta = {}
    if os.path.exists(meta_file):
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            meta = {}
    meta["name"] = request.name
    _atomic_json(meta_file, meta)

    return {"status": "success", "name": request.name}


@router.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: str):
    """删除对话"""
    chat_dir = _chat_dir(chat_id)
    if not os.path.isdir(chat_dir):
        raise HTTPException(status_code=404, detail="对话不存在")

    shutil.rmtree(chat_dir)
    from func.tools import runtime as tool_runtime
    from func.tools.builtin.todolist_tool import clear_chat_tasks
    tool_runtime.clear_auto_approve(chat_id)
    clear_chat_tasks(chat_id)
    return {"status": "success"}


# ──────────────────────────────────────────────
# 轮次删除
# ──────────────────────────────────────────────

@router.delete("/api/chats/{chat_id}/round/{round_index}")
async def delete_round(chat_id: str, round_index: int):
    """删除指定轮次的对话（一轮 = 一个user消息及其所有关联的assistant/tool消息）"""
    chat_file = os.path.join(_chat_dir(chat_id), "chat.json")
    if not os.path.exists(chat_file):
        raise HTTPException(status_code=404, detail="对话不存在")

    try:
        with open(chat_file, "r", encoding="utf-8") as f:
            messages = json.load(f)
        if not isinstance(messages, list):
            raise ValueError("chat.json 格式错误")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读取对话失败: {e}")

    # 防御：对话正在生成时不允许删轮，避免与落盘竞争
    from func.api.chat_routes import _active_chats
    if chat_id in _active_chats:
        raise HTTPException(status_code=409, detail="该对话正在生成中，请先停止再删除")

    user_indices = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    if round_index < 0 or round_index >= len(user_indices):
        raise HTTPException(status_code=400, detail=f"无效的轮次索引: {round_index}，共{len(user_indices)}轮")

    start = user_indices[round_index]
    end = user_indices[round_index + 1] if round_index + 1 < len(user_indices) else len(messages)
    del messages[start:end]

    # 调整记忆标记与概括范围
    mem_cfg = load_memory_config(chat_id)
    marker = mem_cfg.get("marker", 0)
    if round_index < marker:
        mem_cfg["marker"] = max(0, marker - 1)
    for s in mem_cfg.get("summaries", []):
        if s.get("round_start", 0) > round_index:
            s["round_start"] = max(0, s["round_start"] - 1)
        if s.get("round_end", 0) > round_index:
            s["round_end"] = max(0, s["round_end"] - 1)
    mem_cfg["summaries"] = [
        s for s in mem_cfg.get("summaries", [])
        if s.get("round_start", 0) < s.get("round_end", 0)
    ]
    save_memory_config(chat_id, mem_cfg)

    _atomic_json(chat_file, messages)
    return {"status": "success", "deleted_round": round_index}


# ──────────────────────────────────────────────
# 对话历史
# ──────────────────────────────────────────────

@router.get("/api/chats/{chat_id}/history")
async def get_chat_history(chat_id: str):
    """获取对话历史"""
    chat_file = os.path.join(_chat_dir(chat_id), "chat.json")
    if os.path.exists(chat_file):
        with open(chat_file, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


# ──────────────────────────────────────────────
# 对话级配置
# ──────────────────────────────────────────────

@router.get("/api/chats/{chat_id}/config")
async def get_chat_config(chat_id: str):
    """获取对话级配置覆盖"""
    config_path = os.path.join(_chat_dir(chat_id), "model.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


@router.post("/api/chats/{chat_id}/config")
async def save_chat_config(chat_id: str, cfg: ChatConfigModel):
    """保存对话级配置覆盖（与现有配置合并，避免只改提示词时丢掉模型绑定）"""
    chat_dir = _chat_dir(chat_id)
    os.makedirs(chat_dir, exist_ok=True)

    config_path = os.path.join(chat_dir, "model.json")
    existing = {}
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                existing = json.load(f) or {}
        except Exception:
            existing = {}

    incoming = {k: v for k, v in cfg.dict().items() if v is not None}
    # system_prompt 允许清空（空字符串表示删除自定义提示词）
    if "system_prompt" in incoming and not incoming["system_prompt"]:
        existing.pop("system_prompt", None)
        incoming.pop("system_prompt", None)

    existing.update(incoming)
    _atomic_json(config_path, existing)

    return {"status": "success"}


@router.get("/api/chats/{chat_id}/todos")
async def get_chat_todos(chat_id: str):
    """获取该对话的 TODOLIST 任务（用于切换对话后恢复任务面板）"""
    _validate_chat_id(chat_id)
    from func.tools.builtin.todolist_tool import get_chat_tasks
    return {"tasks": get_chat_tasks(chat_id)}


# ──────────────────────────────────────────────
# 文件列表持久化
# ──────────────────────────────────────────────

@router.post("/api/chats/{chat_id}/files")
async def save_files(chat_id: str, request: SaveFilesRequest):
    """保存文件列表路径到对话记录（仅保存根目录路径）"""
    chat_dir = _chat_dir(chat_id)
    os.makedirs(chat_dir, exist_ok=True)
    _atomic_json(os.path.join(chat_dir, "files.json"), {"path": request.path})
    return {"status": "success"}


@router.get("/api/chats/{chat_id}/files")
async def get_files(chat_id: str):
    """获取已保存的文件列表"""
    files_path = os.path.join(_chat_dir(chat_id), "files.json")
    if os.path.exists(files_path):
        with open(files_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"path": "", "tree": []}


@router.delete("/api/chats/{chat_id}/files")
async def clear_files(chat_id: str):
    """清除已保存的文件列表"""
    files_path = os.path.join(_chat_dir(chat_id), "files.json")
    if os.path.exists(files_path):
        os.remove(files_path)
    return {"status": "success"}


# ──────────────────────────────────────────────
# 文件夹树加载
# ──────────────────────────────────────────────

@router.get("/api/files")
async def load_files(path: str):
    """加载文件夹树"""
    try:
        tree = get_file_tree(path)
        return {"status": "success", "tree": tree}
    except NotADirectoryError:
        raise HTTPException(status_code=400, detail=f"{path} 不是有效目录")
    except PermissionError:
        raise HTTPException(status_code=403, detail="无权限访问该目录")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
