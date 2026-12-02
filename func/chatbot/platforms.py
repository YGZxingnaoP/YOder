"""
platforms.py - 平台注册表（单一事实来源）

所有“平台 / 默认模型 / 接口地址 / 模型关键词”集中在这里，供以下模块复用：
  - func.chatbot.tools_port_factory   （创建端口）
  - func.chatbot.port                 （旧 ChatClient / 记忆概括）
  - func.api.chat_routes              （系统提示词、旧版思维链）
  - func.api.config_routes            （/api/platforms）

设计说明：
  - 阿里 / DeepSeek / 智谱 / Kimi 保持原有 OpenAI 兼容接口不变。
  - Google 默认走 Gemini 原生 GenerateContent API（对 Gemini 4 做了
    thinkingLevel / thoughtSignature / continuationToken 适配）；
    也可通过 google_api_mode="openai" 切回 Google 的 OpenAI 兼容端点。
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
        "models": [
            "qwen4-max", "qwen4-plus",
            "qwen-max", "qwen-plus", "qwen-turbo", "qwen3-max",
            "qwen3-coder-plus", "qwen3-coder-flash",
        ],
        "keywords": ["qwen", "通义"],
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
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "keywords": ["deepseek"],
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
        "models": ["glm-4-plus", "glm-4-air", "glm-4-flash", "glm-z1-plus"],
        "keywords": ["glm", "chatglm"],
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
        "models": [
            "moonshot-v1-128k", "moonshot-v1-32k", "moonshot-v1-8k",
            "kimi-k2.7-code", "kimi-k2.7",
        ],
        "keywords": ["moonshot", "kimi"],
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
        "models": [
            "gemini-4-argon",
            "gemini-4-carbon",
            "gemini-4-hydrogen",
            "gemini-4-neon",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-2.5-pro",
            "gemini-2.5-flash",
        ],
        "keywords": ["gemini", "gemma"],
        "docs": "https://aistudio.google.com/docs",
        "api_key_hint": "Google AI Studio API Key（AIza...）",
        "supports_thinking_level": True,
        # Gemini 原生 thinkingLevel 只接受 low/medium/high（4 系另支持 xhigh）
        "thinking_levels": ["low", "medium", "high"],
        "native_thinking_levels": ["low", "medium", "high"],
        "xhigh_models": ["gemini-4-neon", "gemini-4-hydrogen"],
    },
}

DEFAULT_PLATFORM = "阿里"
DEFAULT_GOOGLE_MODE = "native"

# 用户常用的简写 -> 官方模型 ID
MODEL_ALIASES = {
    "gemini-4": "gemini-4-argon",
    "gemini-4-pro": "gemini-4-carbon",
    "gemini-4-flash": "gemini-4-hydrogen",
    "gemini4": "gemini-4-argon",
    "gemini-3": "gemini-3.8-flash",
}

# 兼容旧代码：只含 OpenAI 兼容 base_url（Google 使用其 OpenAI 兼容端点）
PLATFORM_BASE_URLS: Dict[str, str] = {}
for _pid, _p in PLATFORMS.items():
    PLATFORM_BASE_URLS[_pid] = (
        _p.get("openai_base_url") or _p.get("base_url") or ""
    )

PLATFORM_DEFAULT_MODELS: Dict[str, str] = {
    pid: p["default_model"] for pid, p in PLATFORMS.items()
}

PLATFORM_MODEL_KEYWORDS: Dict[str, List[str]] = {
    pid: list(p.get("keywords") or []) for pid, p in PLATFORMS.items()
}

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
    return list(PLATFORMS.get(platform, {}).get("models") or [])


def is_native_gemini(platform: str, google_mode: str = DEFAULT_GOOGLE_MODE) -> bool:
    return platform == "Google" and google_mode != "openai"


def resolve_model(
    platform: str,
    model: Optional[str] = None,
    google_mode: str = DEFAULT_GOOGLE_MODE,
) -> str:
    """
    校验/修正 model 与 platform 的匹配关系。
    - 空 → 平台默认模型
    - 明显属于其它平台 → 平台默认模型
    - 本平台关键词 / 无已知关键词（自定义模型名）→ 原样保留
    """
    default_model = get_default_model(platform)
    if not model or not str(model).strip():
        return default_model
    model = str(model).strip()
    model_lower = model.lower()

    if platform == "Google" and model_lower in MODEL_ALIASES:
        return MODEL_ALIASES[model_lower]

    own_keywords = PLATFORM_MODEL_KEYWORDS.get(platform, [])
    if any(k in model_lower for k in own_keywords):
        return model

    for other_platform, keywords in PLATFORM_MODEL_KEYWORDS.items():
        if other_platform == platform:
            continue
        if any(k in model_lower for k in keywords):
            return default_model
    return model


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
            "models": list(p.get("models") or []),
            "keywords": list(p.get("keywords") or []),
            "docs": p.get("docs", ""),
            "api_key_hint": p.get("api_key_hint", ""),
            "supports_thinking_level": bool(p.get("supports_thinking_level", False)),
            "thinking_levels": list(p.get("thinking_levels") or ["low", "medium", "high"]),
            "openai_compatible": True,
            "native_gemini": pid == "Google",
        })
    return result
