"""
port.py - 旧版 ChatClient（无工具对话）与记忆概括入口

保留该类是为了兼容 func/ui 与旧调用方；新代码请直接用
func.chatbot.tools_port_factory.ToolsPortFactory 或 GoalExecutor。
"""
import json
import os
import sys
from typing import Any, Callable, Dict

from .platforms import (
    DEFAULT_GOOGLE_MODE,
    PLATFORM_BASE_URLS,
    get_default_model,
    platform_names,
)
from .tools_port_factory import ToolsPortFactory

# 兼容旧导入
PLATFORMS = platform_names()


def _get_base_dir():
    """兼容 PyInstaller 打包环境，返回 exe 所在真实目录"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


BASE_DIR = _get_base_dir()
CONFIG_PATH = os.path.join(BASE_DIR, "config", "info.json")


def _default_config() -> Dict[str, Any]:
    keys = {p: "" for p in PLATFORMS}
    return {
        "api_keys": keys,
        "platform": "阿里",
        "model": "qwen-max",
        "google_api_mode": DEFAULT_GOOGLE_MODE,
        "memory_rounds": 50,
        "thinking_level": "high",
        "max_tokens": 65536,
        "temperature": 0.7,
        "wallpaper": {"path": "", "opacity": 0.2},
    }


def summarize_chat(messages: list, config: dict) -> str:
    """
    非流式 chat 调用, 用于后台记忆概括。
    config 需包含: api_keys, platform, model, max_tokens, temperature
    """
    keys = config.get("api_keys", {})
    platform = config.get("platform", "阿里")
    model = config.get("model") or get_default_model(platform)
    max_tokens = config.get("max_tokens", 65536)
    temperature = config.get("temperature", 0.7)
    key = keys.get(platform, "")
    if not key:
        raise ValueError(f"{platform} API Key 未配置")

    port = ToolsPortFactory.create(
        platform=platform,
        api_key=key,
        google_mode=config.get("google_api_mode", DEFAULT_GOOGLE_MODE),
    )
    result = port.chat_with_tools(
        messages=messages,
        tools=[],
        callback=lambda _t, _d: None,
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        thinking_level=config.get("thinking_level", "high"),
    )
    return (result or {}).get("content", "")


class ChatClient:
    """旧版无工具对话客户端（内部转调统一的 ToolsPort）。"""

    def __init__(self, config_path: str = CONFIG_PATH):
        self.config = self._load_config(config_path)
        self.platform = self.config.get("platform", "阿里")
        self.model = self.config.get("model") or get_default_model(self.platform)
        self.max_tokens = self.config.get("max_tokens", 65536)
        self.temperature = self.config.get("temperature", 0.7)
        self.thinking_level = self.config.get("thinking_level", "high")
        self.google_mode = self.config.get("google_api_mode", DEFAULT_GOOGLE_MODE)
        self._ports: Dict[str, Any] = {}
        self._init_clients()

    def _load_config(self, path: str) -> Dict[str, Any]:
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            default_config = _default_config()
            with open(path, "w", encoding="utf-8") as f:
                json.dump(default_config, f, ensure_ascii=False, indent=2)
            return default_config
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _init_clients(self):
        keys = self.config.get("api_keys", {}) or {}
        self._ports = {}
        for platform in PLATFORMS:
            key = keys.get(platform, "")
            if not key:
                continue
            try:
                self._ports[platform] = ToolsPortFactory.create(
                    platform=platform, api_key=key,
                    google_mode=self.config.get("google_api_mode", DEFAULT_GOOGLE_MODE),
                )
            except Exception:
                continue

    def reload_config(self):
        self.config = self._load_config(CONFIG_PATH)
        self.platform = self.config.get("platform", "阿里")
        self.model = self.config.get("model") or get_default_model(self.platform)
        self.max_tokens = self.config.get("max_tokens", 65536)
        self.temperature = self.config.get("temperature", 0.7)
        self.thinking_level = self.config.get("thinking_level", "high")
        self.google_mode = self.config.get("google_api_mode", DEFAULT_GOOGLE_MODE)
        self._init_clients()

    def chat(self, messages, callback, stream=True, temperature=None,
             max_tokens=None, stop_check=None):
        self._chat_with(self.platform, self.model, messages, callback,
                        temperature, max_tokens, stop_check)

    def chat_with_model(self, messages, callback, platform=None, model=None,
                        stream=True, temperature=None, max_tokens=None,
                        stop_check=None):
        """使用指定的平台和模型进行 chat 调用"""
        self._chat_with(platform or self.platform, model or self.model, messages,
                        callback, temperature, max_tokens, stop_check)

    def _chat_with(self, platform, model, messages, callback, temperature,
                   max_tokens, stop_check):
        port = self._ports.get(platform)
        if not port:
            callback("error", f"{platform} API Key 未配置")
            return
        result = port.chat_with_tools(
            messages=messages,
            tools=[],
            callback=callback,
            model=model,
            max_tokens=max_tokens or self.max_tokens,
            temperature=temperature if temperature is not None else self.temperature,
            thinking_level=self.thinking_level,
            stop_check=stop_check,
        )
        return result
