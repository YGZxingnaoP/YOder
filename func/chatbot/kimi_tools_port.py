"""
Kimi Tools Port - Kimi 模型 Tool Calls 适配

kimi-k 系列 temperature 固定不可改，传入其它值会直接报错。
"""
from typing import Any, Dict, Optional

from .kimi_params import is_kimi_fixed_params_model
from .openai_compat_port import OpenAICompatPort


class KimiToolsPort(OpenAICompatPort):
    """Kimi 模型 Tool Calls 专用接口"""

    platform = "Kimi"
    default_model = "moonshot-v1-128k"

    def __init__(self, api_key: str, base_url: str = "https://api.moonshot.cn/v1"):
        super().__init__(api_key=api_key, base_url=base_url)

    def _temperature_supported(self, model: str) -> bool:
        return not is_kimi_fixed_params_model(model)

    def _extra_body(self, model: str, thinking_level: str) -> Optional[Dict[str, Any]]:
        return None
