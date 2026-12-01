"""
共享配置与全局状态
"""
import os
import sys
import json
import copy

# 添加项目根目录到路径
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
    BUNDLED_DIR = sys._MEIPASS
    # 首次运行时从打包资源复制默认文件到exe旁
    for _d in ['config', 'wallpapers', os.path.join('frontend', 'dist')]:
        _dst = os.path.join(BASE_DIR, _d)
        _src = os.path.join(BUNDLED_DIR, _d)
        if not os.path.exists(_dst) and os.path.exists(_src):
            import shutil
            if os.path.isdir(_src):
                shutil.copytree(_src, _dst)
            else:
                os.makedirs(os.path.dirname(_dst), exist_ok=True)
                shutil.copy2(_src, _dst)
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    BUNDLED_DIR = BASE_DIR

sys.path.insert(0, BASE_DIR)

# 前端构建目录
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend", "dist")

# 全局工具状态（由 startup.py 初始化）
tool_registry = None
tool_executor = None

# 配置缓存
config_cache = {}

# 停止标志：{chat_id: True}
_stop_flags = {}


def default_config_dict() -> dict:
    """完整默认配置（含所有平台 Key 槽位，避免旧配置缺字段）。"""
    from func.chatbot.platforms import platform_names
    from func.api.models import ConfigModel

    data = ConfigModel().dict()
    keys = {p: "" for p in platform_names()}
    keys.update(data.get("api_keys") or {})
    data["api_keys"] = keys
    data["wallpaper"] = {"path": "", "opacity": 0.2}
    return data


def ensure_config_defaults(cfg: dict) -> dict:
    """补齐旧 info.json 缺少的字段（尤其新增的 Google 平台）。"""
    merged = default_config_dict()
    if isinstance(cfg, dict):
        merged.update(cfg)
        # 以默认平台清单为底，再合并用户已有 Key，避免旧配置缺 Google 槽位
        keys = dict(default_config_dict().get("api_keys") or {})
        keys.update(cfg.get("api_keys") or {})
        merged["api_keys"] = keys
        # 保留用户自定义但模型类里没有的字段（例如 wallpaper 子项）
        for k, v in cfg.items():
            if k not in merged:
                merged[k] = v
        if isinstance(cfg.get("wallpaper"), dict):
            wp = {"path": "", "opacity": 0.2}
            wp.update(cfg["wallpaper"])
            merged["wallpaper"] = wp
    return merged


def get_config_dict():
    """读取全局配置（返回dict，自动补齐新字段）"""
    config_path = os.path.join(BASE_DIR, "config", "info.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return ensure_config_defaults(json.load(f))
        except Exception:
            pass
    return default_config_dict()


def save_config_dict(data: dict):
    """保存全局配置（先与磁盘现有内容合并，避免丢字段）"""
    config_path = os.path.join(BASE_DIR, "config", "info.json")
    os.makedirs(os.path.dirname(config_path), exist_ok=True)

    existing = {}
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                existing = json.load(f) or {}
        except Exception:
            existing = {}

    merged = copy.deepcopy(existing) if isinstance(existing, dict) else {}
    merged.update(data or {})

    if isinstance(existing.get("api_keys"), dict):
        keys = dict(existing["api_keys"])
        keys.update((data or {}).get("api_keys") or {})
        merged["api_keys"] = keys
    if isinstance(existing.get("wallpaper"), dict):
        wp = dict(existing["wallpaper"])
        wp.update((data or {}).get("wallpaper") or {})
        merged["wallpaper"] = wp

    # 原子写，避免写入中断导致配置损坏
    tmp = config_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    os.replace(tmp, config_path)
