"""
GLM Tools Port - 智谱 GLM 模型 Tool Calls 适配

GLM 仅支持 thinking.type 开关，不接受 thinking_level。
"""
from typing import Any, Dict, Optional

from .openai_compat_port import OpenAICompatPort


class GLMToolsPort(OpenAICompatPort):
    """智谱 GLM 模型 Tool Calls 专用接口"""

    platform = "智谱"
    default_model = "glm-4-plus"

    def __init__(self, api_key: str,
                 base_url: str = "https://open.bigmodel.cn/api/paas/v4/"):
        super().__init__(api_key=api_key, base_url=base_url)

    def _extra_body(self, model: str, thinking_level: str) -> Optional[Dict[str, Any]]:
        return {"thinking": {"type": "enabled"}}
