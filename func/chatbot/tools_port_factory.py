"""
Tools Port Factory - 模型工具调用工厂类
根据配置自动选择对应的 ToolsPort。

平台元数据的唯一事实来源是 func.chatbot.platforms；本模块只负责实例化。
"""
import json
import os
from typing import Any, Dict, Optional

from .platforms import (
    DEFAULT_GOOGLE_MODE,
    PLATFORM_BASE_URLS,
    PLATFORM_DEFAULT_MODELS,
    PLATFORM_MODEL_KEYWORDS,
    PLATFORM_NAMES,
    PLATFORMS,
    get_base_url,
    get_default_model,
    get_label,
    get_models,
    public_platforms,
    resolve_model as _resolve_model,
)
from .qwen_tools_port import QwenToolsPort
from .deepseek_tools_port import DeepSeekToolsPort
from .kimi_tools_port import KimiToolsPort
from .glm_tools_port import GLMToolsPort
from .gemini_port import GeminiToolsPort, GoogleOpenAIPort

__all__ = [
    "ToolsPortFactory",
    "PLATFORMS", "PLATFORM_NAMES", "PLATFORM_BASE_URLS",
    "PLATFORM_DEFAULT_MODELS", "PLATFORM_MODEL_KEYWORDS",
]


class ToolsPortFactory:
    """工具调用端口工厂类"""

    @staticmethod
    def resolve_model(platform: str, model: Optional[str] = None,
                      google_mode: str = DEFAULT_GOOGLE_MODE) -> str:
        """校验/修正 model 与 platform 的匹配关系（详见 platforms.resolve_model）。"""
        return _resolve_model(platform, model, google_mode)

    @staticmethod
    def create(
        platform: str,
        api_key: str,
        base_url: Optional[str] = None,
        google_mode: str = DEFAULT_GOOGLE_MODE,
    ):
        """
        创建对应平台的 ToolsPort 实例。

        Args:
            platform: 平台名（阿里/DeepSeek/智谱/Kimi/Google）
            api_key: API 密钥
            base_url: 自定义 base_url（可选）
            google_mode: Google 平台接口模式 "native" | "openai"
        """
        if platform not in PLATFORMS:
            raise ValueError(f"未知平台: {platform}")

        if not base_url:
            base_url = get_base_url(platform, google_mode)

        if not base_url:
            raise ValueError(f"未知平台: {platform}")

        if platform == "Google":
            if google_mode == "openai":
                return GoogleOpenAIPort(api_key=api_key, base_url=base_url)
            return GeminiToolsPort(api_key=api_key, base_url=base_url)
        if platform == "阿里":
            return QwenToolsPort(api_key=api_key, base_url=base_url)
        if platform == "DeepSeek":
            return DeepSeekToolsPort(api_key=api_key, base_url=base_url)
        if platform == "Kimi":
            return KimiToolsPort(api_key=api_key, base_url=base_url)
        if platform == "智谱":
            return GLMToolsPort(api_key=api_key, base_url=base_url)
        raise ValueError(f"不支持的平台: {platform}")

    @staticmethod
    def create_from_config(config_path: str = None):
        """从配置文件创建 ToolsPort 实例，返回 (port, config)。"""
        if config_path is None:
            import sys
            if getattr(sys, 'frozen', False):
                base_dir = os.path.dirname(sys.executable)
            else:
                base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            config_path = os.path.join(base_dir, "config", "info.json")

        if not os.path.exists(config_path):
            raise FileNotFoundError(f"配置文件不存在: {config_path}")

        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)

        platform = config.get("platform", "阿里")
        api_keys = config.get("api_keys", {})
        api_key = api_keys.get(platform, "")

        if not api_key:
            raise ValueError(f"{platform} API Key 未配置")

        tools_port = ToolsPortFactory.create(
            platform=platform,
            api_key=api_key,
            google_mode=config.get("google_api_mode", DEFAULT_GOOGLE_MODE),
        )
        return tools_port, config
