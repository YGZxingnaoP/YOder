# -*- coding: utf-8 -*-
"""系统提示词根目录清单测试：只给顶层，不递归。"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from func.agent.prompts import build_system_prompt, list_workspace_root


def test_root_listing_is_top_level_only(tmp_path):
    (tmp_path / "func").mkdir()
    (tmp_path / "func" / "deep.py").write_text("x", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "a.py").write_text("x", encoding="utf-8")
    (tmp_path / "b.txt").write_text("x", encoding="utf-8")

    text = list_workspace_root(str(tmp_path), max_entries=10)
    assert "- func/" in text
    assert "- a.py" in text
    assert "- b.txt" in text
    assert "node_modules" not in text
    assert "deep.py" not in text  # 不递归


def test_root_listing_cap_and_note(tmp_path):
    for i in range(12):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")
    text = list_workspace_root(str(tmp_path), max_entries=5)
    assert len([line for line in text.splitlines() if line.startswith("- ")]) == 5
    assert "共 12 项" in text
    assert "glob/read/grep" in text


def test_system_prompt_only_contains_root_section(tmp_path):
    (tmp_path / "func").mkdir()
    (tmp_path / "func" / "secret.py").write_text("x", encoding="utf-8")
    text = build_system_prompt(
        os_info="Windows 11",
        project_root=str(tmp_path),
        root_listing=list_workspace_root(str(tmp_path)),
    )
    assert "[工作区根目录（仅顶层）]" in text
    assert "secret.py" not in text
    assert "完整目录树" in text
