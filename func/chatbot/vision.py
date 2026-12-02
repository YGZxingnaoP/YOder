"""
vision.py - 图片/视觉输入辅助

原则：
  - 不维护“支持视觉的模型列表”（模型名变化太快）；
  - 先按多模态格式发送图片；
  - 只有 API 明确返回“不支持图片/视觉/多模态”时，才回退为文本模式。
"""
import copy
from typing import Any, Dict, List


_IMAGE_UNSUPPORTED_MARKERS = (
    "image", "images", "vision", "multimodal", "multi-modal", "image_url",
    "inline data", "inline_data", "media type", "content type",
    "only text", "text only", "text-only", "unsupported content",
    "must be a string", "content must be", "expected a string",
    "content should be a string", "invalid type for content",
    "图片", "图像", "视觉", "多模态", "不支持图片",
)

_SAFETY_MARKERS = (
    "content_filter", "content policy", "safety", "moderation",
    "blocked", "审核", "安全策略",
)


def has_images(messages: List[Dict[str, Any]]) -> bool:
    for msg in messages or []:
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "image_url" and block.get("image_url"):
                return True
            if block.get("type") in ("image", "input_image") and (
                block.get("image_url") or block.get("source") or block.get("data")
            ):
                return True
            if block.get("inlineData") or block.get("inline_data"):
                return True
    return False


def strip_images(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把图片块替换成文本占位，保留其他内容（不修改原 list）。"""
    result: List[Dict[str, Any]] = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            result.append(msg)
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            result.append(dict(msg))
            continue
        new_blocks: List[Any] = []
        for block in content:
            if not isinstance(block, dict):
                new_blocks.append(block)
                continue
            if block.get("type") in ("image_url", "image", "input_image"):
                new_blocks.append({
                    "type": "text",
                    "text": "[图片已省略：当前模型不支持视觉输入，已回退为文本模式]",
                })
                continue
            if block.get("inlineData") or block.get("inline_data"):
                new_blocks.append({
                    "type": "text",
                    "text": "[图片已省略：当前模型不支持视觉输入，已回退为文本模式]",
                })
                continue
            new_blocks.append(copy.deepcopy(block))
        new_msg = dict(msg)
        new_msg["content"] = new_blocks
        result.append(new_msg)
    return result


def is_vision_unsupported_error(error_text: str) -> bool:
    """判断错误是否明确指向“模型/接口不支持图片输入”。"""
    text = (error_text or "").lower()
    if not text:
        return False
    if any(k in text for k in _SAFETY_MARKERS):
        return False
    return any(k in text for k in _IMAGE_UNSUPPORTED_MARKERS)


def image_block_from_file(file_info: Dict[str, Any]) -> Dict[str, Any] | None:
    """把前端附件转成 OpenAI 风格 image_url 块。"""
    if not isinstance(file_info, dict):
        return None
    data_url = file_info.get("data_url") or ""
    if file_info.get("kind") != "image" or not data_url.startswith("data:image/"):
        return None
    return {"type": "image_url", "image_url": {"url": data_url}}
