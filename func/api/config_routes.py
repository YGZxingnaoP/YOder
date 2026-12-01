"""
全局配置路由（/api/config、/api/platforms）
"""
from fastapi import APIRouter, HTTPException

from func.api.config import get_config_dict, save_config_dict
from func.api.models import ConfigModel
from func.chatbot.platforms import (
    DEFAULT_GOOGLE_MODE,
    PLATFORMS,
    platform_names,
    public_platforms,
    resolve_model,
)

router = APIRouter()


@router.get("/api/config")
async def get_config():
    """获取配置"""
    return get_config_dict()


@router.post("/api/config")
async def save_config(config: ConfigModel):
    """保存配置（与磁盘现有配置合并，避免丢 wallpaper / 未提交的 Key）"""
    data = config.dict()
    platform = data.get("platform") or ""

    if platform and platform not in PLATFORMS:
        raise HTTPException(status_code=400, detail=f"未知平台: {platform}")

    mode = data.get("google_api_mode") or DEFAULT_GOOGLE_MODE
    if mode not in ("native", "openai"):
        data["google_api_mode"] = DEFAULT_GOOGLE_MODE

    # 平台 / 模型错配时自动纠正为该平台默认模型，避免保存后才在对话时失败
    if platform:
        data["model"] = resolve_model(
            platform, data.get("model"), data.get("google_api_mode", DEFAULT_GOOGLE_MODE)
        )

    # 只更新本次提交的 Key；未提交的平台保留磁盘上的原值
    existing_keys = (get_config_dict().get("api_keys") or {})
    merged_keys = {p: str(existing_keys.get(p, "") or "") for p in platform_names()}
    if "api_keys" in getattr(config, "model_fields_set", set()):
        incoming = config.api_keys or {}
        for p in platform_names():
            if p in incoming:
                merged_keys[p] = str(incoming.get(p) or "")
    data["api_keys"] = merged_keys

    save_config_dict(data)
    return {"status": "success"}


@router.get("/api/platforms")
async def list_platforms():
    """平台能力清单（供前端渲染下拉框 / 模型建议）"""
    return {
        "platforms": public_platforms(),
        "default_google_mode": DEFAULT_GOOGLE_MODE,
    }
