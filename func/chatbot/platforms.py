"""
platforms.py - 平台注册表（单一事实来源）

重要原则：
  - **不维护模型支持列表**。模型更新很快，任何硬编码列表都会过期；
    模型名由用户在设置里自由填写，只有留空时才使用平台默认值。
  - 平台 / 接口地址 / 默认模型（仅空值回退）集中在这里。
  - 图片/视觉能力不做模型名单判断：先按多模态发送，只有 API 明确
    返回“不支持图片/视觉”时才回退文本（见 vision.py）。

设计说明：
  - 阿里 / DeepSeek / 智谱 / Kimi 保持原有 OpenAI 兼容接口不变。
  - Google 默认走 Gemini 原生 GenerateContent API；也可通过
    google_api_mode="openai" 切回 Google 的 OpenAI 兼容端点。
"""
from typing import Any, Dict, List, Optional

# 平台顺序即 UI 顺序
PLATFORMS: Dict[str, Dict[str, Any]] = {
    "阿里": {
        "id": "阿里",
        "label": "阿里通义千问",
        "short_label": "通义",
        "api_style": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-max",
        "docs": "https://help.aliyun.com/zh/model-studio/",
        "api_key_hint": "阿里云百炼 DashScope API Key（sk-...）",
        "supports_thinking_level": True,
    },
    "DeepSeek": {
        "id": "DeepSeek",
        "label": "DeepSeek",
        "short_label": "DeepSeek",
        "api_style": "openai",
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-chat",
        "docs": "https://api-docs.deepseek.com/",
        "api_key_hint": "DeepSeek 开放平台 API Key（sk-...）",
        "supports_thinking_level": True,
    },
    "智谱": {
        "id": "智谱",
        "label": "智谱 GLM",
        "short_label": "智谱",
        "api_style": "openai",
        "base_url": "https://open.bigmodel.cn/api/paas/v4/",
        "default_model": "glm-4-plus",
        "docs": "https://open.bigmodel.cn/dev/api",
        "api_key_hint": "智谱开放平台 API Key",
        "supports_thinking_level": True,
    },
    "Kimi": {
        "id": "Kimi",
        "label": "Kimi（月之暗面）",
        "short_label": "Kimi",
        "api_style": "openai",
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "moonshot-v1-128k",
        "docs": "https://platform.moonshot.cn/docs",
        "api_key_hint": "Moonshot 开放平台 API Key（sk-...）",
        "supports_thinking_level": True,
    },
    "Google": {
        "id": "Google",
        "label": "Google Gemini",
        "short_label": "Gemini",
        "api_style": "gemini",
        # 原生 Gemini API（GenerateContent v1beta）
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        # Google 官方提供的 OpenAI 兼容端点（保留旧接入方式 / 旧版思维链降级用）
        "openai_base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "gemini-4-argon",
        "docs": "https://aistudio.google.com/docs",
        "api_key_hint": "Google AI Studio API Key（AIza...）",
        "supports_thinking_level": True,
        "thinking_levels": ["low", "medium", "high"],
    },
}

DEFAULT_PLATFORM = "阿里"
DEFAULT_GOOGLE_MODE = "native"

# 兼容旧代码：只含 OpenAI 兼容 base_url（Google 使用其 OpenAI 兼容端点）
PLATFORM_BASE_URLS: Dict[str, str] = {}
for _pid, _p in PLATFORMS.items():
    PLATFORM_BASE_URLS[_pid] = (
        _p.get("openai_base_url") or _p.get("base_url") or ""
    )

PLATFORM_DEFAULT_MODELS: Dict[str, str] = {
    pid: p["default_model"] for pid, p in PLATFORMS.items()
}

# 保留空映射以兼容旧导入；不再用关键词判断模型属于哪个平台。
PLATFORM_MODEL_KEYWORDS: Dict[str, List[str]] = {pid: [] for pid in PLATFORMS}

PLATFORM_NAMES: List[str] = list(PLATFORMS.keys())


def platform_names() -> List[str]:
    return list(PLATFORMS.keys())


def platform_ids() -> List[str]:
    return list(PLATFORMS.keys())


def get_platform(platform: str) -> Dict[str, Any]:
    """取平台配置；未知平台抛 ValueError（与旧工厂行为一致）。"""
    key = (platform or "").strip()
    if key not in PLATFORMS:
        raise ValueError(f"未知平台: {platform}")
    return PLATFORMS[key]


def get_label(platform: str) -> str:
    return PLATFORMS.get(platform, {}).get("label", platform)


def get_default_model(platform: str) -> str:
    return PLATFORMS.get(platform, {}).get("default_model", "")


def get_base_url(platform: str, google_mode: str = DEFAULT_GOOGLE_MODE) -> str:
    p = PLATFORMS.get(platform)
    if not p:
        return ""
    if platform == "Google" and google_mode == "openai":
        return p.get("openai_base_url") or p.get("base_url") or ""
    return p.get("base_url") or ""


def get_models(platform: str) -> List[str]:
    """兼容旧 API；不再返回硬编码模型列表。"""
    return []


def is_native_gemini(platform: str, google_mode: str = DEFAULT_GOOGLE_MODE) -> bool:
    return platform == "Google" and google_mode != "openai"


def resolve_model(
    platform: str,
    model: Optional[str] = None,
    google_mode: str = DEFAULT_GOOGLE_MODE,
) -> str:
    """模型名自由填写；只有空值才回退平台默认模型，不做名单/关键词校验。"""
    if not model or not str(model).strip():
        return get_default_model(platform)
    return str(model).strip()


def thinking_levels_for(platform: str, model: str = "") -> List[str]:
    """UI 可选的思考档位（目前所有平台统一三档）。"""
    return ["low", "medium", "high"]


def public_platforms() -> List[Dict[str, Any]]:
    """给前端 /api/platforms 用的公开描述（不含任何密钥）。"""
    result = []
    for pid, p in PLATFORMS.items():
        result.append({
            "id": pid,
            "label": p.get("label", pid),
            "short_label": p.get("short_label", pid),
            "api_style": p.get("api_style", "openai"),
            "default_model": p.get("default_model", ""),
            # 明确返回空列表：前端不再展示硬编码模型名单
            "models": [],
            "keywords": [],
            "docs": p.get("docs", ""),
            "api_key_hint": p.get("api_key_hint", ""),
            "supports_thinking_level": bool(p.get("supports_thinking_level", False)),
            "thinking_levels": list(p.get("thinking_levels") or ["low", "medium", "high"]),
            "openai_compatible": True,
            "native_gemini": pid == "Google",
        })
    return result
