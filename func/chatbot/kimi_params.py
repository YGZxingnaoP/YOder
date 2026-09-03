"""
Kimi 模型参数约束辅助函数

依据 Kimi 官方《模型参数参考》：
- kimi-k3 / kimi-k2.7-code / kimi-k2.6 / kimi-k2.5 等 k 系列的
  temperature / top_p / n / presence_penalty / frequency_penalty 均为固定值，
  传入其他值会返回 invalid_request_error，应避免显式传入。
- moonshot-v1 系列 temperature 默认 0.0，允许修改，可正常传入。

因此：对 kimi-k 系列模型，调用方应省略 temperature 等固定参数，
让 API 使用各模型的默认值。
"""


def is_kimi_fixed_params_model(model: str) -> bool:
    """
    判断给定模型是否为 Kimi k 系列（参数固定不可修改）。

    Args:
        model: 模型名称（如 kimi-k3、kimi-k2.7-code、moonshot-v1-128k）

    Returns:
        True 表示该模型的 temperature/top_p/n/penalty 固定，不应显式传入；
        False 表示可正常传入 temperature（如 moonshot-v1 系列或其他平台模型）。
    """
    if not model:
        return False
    m = model.lower().strip()
    # kimi-k3 / kimi-k2.7-code / kimi-k2.6 / kimi-k2.5 ...
    if "kimi-k" in m:
        return True
    # 兼容用户可能的简写：k3 / k2.7 / k2.6 / k2.5 ...
    if m.startswith("k2") or m.startswith("k3"):
        return True
    return False
