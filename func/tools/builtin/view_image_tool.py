"""
view_image 工具 - 让 Agent 主动查看工作区图片

工具本身返回一段文本说明；图片数据通过工具实例的 last_image 交给
GoalExecutor，在工具结果之后以一条隐藏的 user 多模态消息加入上下文。
不依赖任何“支持视觉的模型名单”：模型不支持时由端口自动回退。
"""
import base64
import os
from typing import Any, Dict, Optional

from ..base import BaseTool


_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
}


class ViewImageTool(BaseTool):
    """读取工作区图片并加入视觉上下文"""

    name = "view_image"
    description = (
        "查看工作区中的图片文件（png/jpg/jpeg/gif/webp/bmp/ico），把图片加入上下文后可直接分析。"
        "用于查看截图、设计稿、图表、报错截图等；图片不能通过 read 工具读取。"
    )
    permission = "safe"

    parameters = {
        "type": "object",
        "properties": {
            "file_path": {
                "type": "string",
                "description": "图片路径（绝对路径或相对于项目根目录）",
            }
        },
        "required": ["file_path"],
    }

    MAX_BYTES = 8 * 1024 * 1024

    def __init__(self, project_root: str = ""):
        super().__init__(project_root)
        self.last_image: Optional[Dict[str, str]] = None

    def execute(self, arguments: Dict[str, Any]) -> str:
        self.last_image = None
        file_path = (arguments or {}).get("file_path", "")
        if not file_path:
            return "错误: 必须提供 file_path"

        if not os.path.isabs(file_path):
            file_path = os.path.join(self.project_root, file_path)
        abs_path = os.path.abspath(file_path)

        if not self.is_path_allowed(abs_path):
            return "错误: 禁止访问项目目录外的图片"
        if not os.path.isfile(abs_path):
            return f"错误: 图片不存在 - {abs_path}"

        ext = os.path.splitext(abs_path)[1].lower()
        mime = _MIME_BY_EXT.get(ext)
        if not mime:
            return f"错误: 不支持的图片格式 {ext}"

        try:
            size = os.path.getsize(abs_path)
        except OSError as e:
            return f"读取失败: {e}"
        if size > self.MAX_BYTES:
            return f"错误: 图片过大（{size // 1024}KB），上限 {self.MAX_BYTES // 1024}KB"

        try:
            with open(abs_path, "rb") as f:
                data = f.read()
        except OSError as e:
            return f"读取失败: {e}"

        b64 = base64.b64encode(data).decode("ascii")
        data_url = f"data:{mime};base64,{b64}"
        rel = os.path.relpath(abs_path, self.project_root).replace("\\", "/")
        self.last_image = {
            "name": os.path.basename(abs_path),
            "path": abs_path,
            "rel_path": rel,
            "mime": mime,
            "data_url": data_url,
        }
        return (
            f"图片已加载: {rel}\n"
            f"格式: {mime}\n大小: {size // 1024}KB\n"
            "图片已加入上下文，可直接分析内容。"
        )
