"""
DeepSeek Tools Port - DeepSeek 模型 Tool Calls 适配

DeepSeek 仅支持 thinking.type，不支持 reasoning_effort / thinking_level 参数，
因此这里不把 thinking_level 透传给 API。
"""
from typing import Any, Dict, Optional

from .openai_compat_port import OpenAICompatPort


class DeepSeekToolsPort(OpenAICompatPort):
    """DeepSeek 模型 Tool Calls 专用接口"""

    platform = "DeepSeek"
    default_model = "deepseek-chat"

    def __init__(self, api_key: str, base_url: str = "https://api.deepseek.com"):
        super().__init__(api_key=api_key, base_url=base_url)

    def _extra_body(self, model: str, thinking_level: str) -> Optional[Dict[str, Any]]:
        return {"thinking": {"type": "enabled"}}
