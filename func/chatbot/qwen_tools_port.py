"""
Qwen Tools Port - 阿里通义千问模型 Tool Calls 适配

复用 OpenAICompatPort 的流式解析，这里只保留 DashScope 的思考开关。
"""
from typing import Any, Dict, Optional

from .openai_compat_port import OpenAICompatPort


class QwenToolsPort(OpenAICompatPort):
    """阿里 Qwen 模型 Tool Calls 专用接口"""

    platform = "阿里"
    default_model = "qwen-max"

    def __init__(self, api_key: str,
                 base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"):
        super().__init__(api_key=api_key, base_url=base_url)

    def _extra_body(self, model: str, thinking_level: str) -> Optional[Dict[str, Any]]:
        # DashScope 通过 enable_thinking 打开思考；旧模型会忽略该字段。
        return {"enable_thinking": True}
