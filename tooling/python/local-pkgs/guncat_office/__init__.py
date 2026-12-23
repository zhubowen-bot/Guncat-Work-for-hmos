# -*- coding: utf-8 -*-
"""Guncat Office Studio v4 — 随包的高端 Office 生成工坊。

典型用法（在 run_python / shell 的 python3 里）：

    from guncat_office import Deck, Slide, Theme, get_theme
    from guncat_office import Doc
    from guncat_office import Workbook

PPT：from guncat_office import Deck；Word：from guncat_office import Doc；
Excel：from guncat_office import Workbook。各引擎的 build() 会同时输出
预览 PNG、联系表与 QA 报告。显式/隐式 AI 生成标识由应用设置「AI生成标识」统一控制,
默认关闭; 打开后产物自动写入 AIGC 隐式标识与可见 AI生成 标记。

更细的 API 与完整示例见各技能 reference/studio-api.md。
"""
from __future__ import annotations

from . import core
from .core import (
    Theme, THEMES, get_theme, list_themes,
    DESIGN_W, DESIGN_H,
    normalize_color, hex_to_rgb, rgb_to_hex, mix, lighten, darken,
    contrast_ratio, readable_on, luminance,
)

__version__ = '4.0.0'

__all__ = [
    'core', 'Theme', 'THEMES', 'get_theme', 'list_themes',
    'DESIGN_W', 'DESIGN_H',
    'normalize_color', 'hex_to_rgb', 'rgb_to_hex', 'mix', 'lighten', 'darken',
    'contrast_ratio', 'readable_on', 'luminance',
    'Deck', 'Slide', 'Doc', 'Workbook',
    'ppt_motion', 'motion', 'icons',
]


def __getattr__(name):
    if name in ('Deck', 'Slide'):
        from . import ppt
        return getattr(ppt, name)
    if name == 'Doc':
        from . import docx
        return docx.Doc
    if name == 'Workbook':
        from . import xlsx
        return xlsx.Workbook
    if name in ('ppt_motion', 'motion', 'icons'):
        import importlib
        return importlib.import_module('.' + name, __name__)
    raise AttributeError(name)
