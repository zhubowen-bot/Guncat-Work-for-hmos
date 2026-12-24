#!/usr/bin/env python3
"""Scoped Matplotlib style presets for scientific figures, with CJK font auto-registration.

Presets are visual starting points, not journal-compliance profiles. Matplotlib
is imported lazily so listing and help work in a standard-library environment.

中文字体：首次应用样式时自动尝试注册 Source Han Sans SC（思源黑体）——
  1) 设备运行时 guncat_fonts 模块（matplotlib 导入时已自动注册）；
  2) 环境变量 GUNCAT_CJK_FONT 指向的字体文件；
  3) 从工作目录/脚本目录向上查找 entry/src/main/resources/rawfile/python/fonts/SourceHanSansSC-Regular.otf；
  4) 系统常见中文字体（Noto Sans CJK / 微软雅黑 / 黑体 / 苹方 / 文泉驿）。
  找不到时退回 Arial/DejaVu Sans，西文正常，中文可能显示为方块（见 --font-status）。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator

from _common import CliError, atomic_write_bytes, checked_output_file

ASSET_ROOT = Path(__file__).resolve().parents[1] / "assets"
PROFILE_PATH = ASSET_ROOT / "publisher_profiles.json"
SCHEMA_VERSION = "1.1"

CJK_FONT_FAMILY = "Source Han Sans SC"
CJK_FONT_CANDIDATES = (
    "entry/src/main/resources/rawfile/python/fonts/SourceHanSansSC-Regular.otf",
    "fonts/SourceHanSansSC-Regular.otf",
)
CJK_FONT_FILENAMES = (
    "SourceHanSansSC-Regular.otf",
    "SourceHanSansSC-Regular.ttf",
    "NotoSansCJK-Regular.ttc",
    "NotoSansSC-Regular.otf",
    "SourceHanSansCN-Regular.otf",
)
CJK_FAMILY_CANDIDATES = (
    "Source Han Sans SC",
    "Source Han Sans CN",
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
    "WenQuanYi Zen Hei",
)

BASE_STYLE: dict[str, Any] = {
    "figure.dpi": 100,
    "figure.facecolor": "white",
    "figure.autolayout": False,
    "figure.constrained_layout.use": False,
    "font.size": 8,
    "font.family": "sans-serif",
    # 中文优先：设备内置思源黑体；西文回退 Arial / DejaVu Sans。
    "font.sans-serif": [
        "Source Han Sans SC", "Noto Sans CJK SC", "Noto Sans SC", "Microsoft YaHei",
        "PingFang SC", "SimHei", "WenQuanYi Zen Hei", "Arial", "Helvetica", "DejaVu Sans",
    ],
    "axes.unicode_minus": False,
    "axes.linewidth": 0.6,
    "axes.labelsize": 8,
    "axes.titlesize": 8,
    "axes.labelweight": "normal",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.edgecolor": "black",
    "axes.labelcolor": "black",
    "axes.axisbelow": True,
    "axes.grid": False,
    "xtick.major.size": 3,
    "xtick.minor.size": 2,
    "xtick.major.width": 0.6,
    "xtick.minor.width": 0.5,
    "xtick.labelsize": 7,
    "xtick.direction": "out",
    "ytick.major.size": 3,
    "ytick.minor.size": 2,
    "ytick.major.width": 0.6,
    "ytick.minor.width": 0.5,
    "ytick.labelsize": 7,
    "ytick.direction": "out",
    "lines.linewidth": 1.4,
    "lines.markersize": 4,
    "lines.markeredgewidth": 0.6,
    "patch.linewidth": 0.6,
    "legend.fontsize": 7,
    "legend.frameon": False,
    "savefig.dpi": 300,
    "savefig.format": "pdf",
    "savefig.bbox": "standard",
    "savefig.pad_inches": 0.05,
    "savefig.transparent": False,
    "savefig.facecolor": "white",
    "savefig.edgecolor": "white",
    "image.cmap": "viridis",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
}

STYLE_OVERRIDES: dict[str, dict[str, Any]] = {
    "default": {},
    "nature": {
        "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7,
        "xtick.labelsize": 6, "ytick.labelsize": 6, "legend.fontsize": 6,
        "lines.linewidth": 1.0, "savefig.dpi": 450,
    },
    "science": {
        "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7,
        "xtick.labelsize": 6, "ytick.labelsize": 6, "legend.fontsize": 6,
        "savefig.dpi": 300,
    },
    "cell": {
        "font.size": 7, "axes.labelsize": 8, "axes.titlesize": 8,
        "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
        "savefig.dpi": 300,
    },
    "minimal": {
        "axes.linewidth": 0.8, "xtick.major.width": 0.8, "ytick.major.width": 0.8,
        "lines.linewidth": 1.8,
    },
    "presentation": {
        "font.size": 14, "axes.labelsize": 16, "axes.titlesize": 18,
        "xtick.labelsize": 12, "ytick.labelsize": 12, "legend.fontsize": 12,
        "axes.linewidth": 1.4, "lines.linewidth": 2.4, "lines.markersize": 8,
        "savefig.format": "png",
    },
}

STYLE_NOTICES = {
    "nature": "基于 2026-07-23 访问的 Nature 旗舰刊最终图件规范整理的起点样式；不构成合规声明，投稿前须核对当前官方要求。",
    "science": "基于 2026-07-23 访问的 Science 修回稿图件说明整理的起点样式；不构成合规声明。",
    "cell": "基于 2026-07-23 访问的 Cell Press 通用制图说明整理的起点样式；期刊/文章类型可能有例外。",
}

_FONT_INFO: dict[str, Any] | None = None


def _load_palette_asset() -> ModuleType:
    asset = ASSET_ROOT / "color_palettes.py"
    spec = importlib.util.spec_from_file_location("_scientific_visualization_color_palettes", asset)
    if spec is None or spec.loader is None:
        raise CliError(f"无法加载内置色板资产: {asset}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def available_palettes() -> dict[str, list[str]]:
    palettes = getattr(_load_palette_asset(), "PALETTES", None)
    if not isinstance(palettes, dict):
        raise CliError("内置色板资产未定义 PALETTES")
    return {name: list(colors) for name, colors in palettes.items()}


def _cjk_candidates() -> Iterator[Path]:
    env = os.environ.get("GUNCAT_CJK_FONT")
    if env:
        yield Path(env).expanduser()
    roots: list[Path] = []
    try:
        cwd = Path.cwd().resolve()
        roots.extend([cwd, *list(cwd.parents)[:6]])
    except OSError:
        pass
    try:
        here = Path(__file__).resolve()
        roots.extend([here.parent, *list(here.parents)[:7]])
    except OSError:
        pass
    seen: set[Path] = set()
    for root in roots:
        if root in seen:
            continue
        seen.add(root)
        for rel in CJK_FONT_CANDIDATES:
            yield root / rel
    for folder in (
        Path("/system/fonts"),
        Path("/usr/share/fonts/opentype/noto"),
        Path("/usr/share/fonts/truetype/noto"),
        Path("/usr/share/fonts/truetype/wqy"),
        Path.home() / ".fonts",
        Path("C:/Windows/Fonts"),
    ):
        try:
            if not folder.is_dir():
                continue
        except OSError:
            continue
        for name in CJK_FONT_FILENAMES:
            yield folder / name


def _available_cjk_family():
    from matplotlib import font_manager

    installed = {entry.name for entry in font_manager.fontManager.ttflist}
    for family in CJK_FAMILY_CANDIDATES:
        if family in installed:
            return family
    return None


def ensure_cjk_font(force: bool = False) -> dict[str, Any]:
    """确保中文字体已注册（幂等），返回注册状态字典。

    返回: {"registered": bool, "family": str|None, "path": str|None,
           "method": "guncat_fonts"|"addfont"|"system"|"none", "missing_glyph_risk": bool}
    """
    global _FONT_INFO
    if _FONT_INFO is not None and not force:
        return dict(_FONT_INFO)
    info: dict[str, Any] = {
        "registered": False, "family": None, "path": None,
        "method": "none", "missing_glyph_risk": True,
    }
    try:
        import guncat_fonts  # type: ignore  # 设备运行时模块
        font_path = None
        for attr in ("path", "font_path", "FONT_PATH"):
            value = getattr(guncat_fonts, attr, None)
            if callable(value):
                try:
                    value = value()
                except Exception:
                    value = None
            if value:
                font_path = str(value)
                break
        family = _available_cjk_family()
        if family:
            info.update(registered=True, family=family, path=font_path, method="guncat_fonts", missing_glyph_risk=False)
            _FONT_INFO = info
            return dict(info)
    except Exception:
        pass
    from matplotlib import font_manager

    family = _available_cjk_family()
    if family:
        info.update(registered=True, family=family, method="system", missing_glyph_risk=False)
        _FONT_INFO = info
        return dict(info)
    for candidate in _cjk_candidates():
        try:
            if not candidate.is_file():
                continue
            font_manager.fontManager.addfont(str(candidate))
            try:
                from matplotlib.font_manager import FontProperties
                family = FontProperties(fname=str(candidate)).get_name()
            except Exception:
                family = None
            if family and _available_cjk_family():
                info.update(registered=True, family=family, path=str(candidate), method="addfont", missing_glyph_risk=False)
                _FONT_INFO = info
                return dict(info)
        except Exception:
            continue
    _FONT_INFO = info
    return dict(info)


def get_style(style_name: str = "default", *, palette_name: str = "okabe_ito_on_white") -> dict[str, Any]:
    """Return a validated plain rcParams dictionary without global mutation."""
    if style_name not in STYLE_OVERRIDES:
        raise CliError(f"未知样式 {style_name!r}；可用: {', '.join(sorted(STYLE_OVERRIDES))}")
    palettes = available_palettes()
    if palette_name not in palettes:
        raise CliError(f"未知色板 {palette_name!r}；可用: {', '.join(sorted(palettes))}")
    style = dict(BASE_STYLE)
    style.update(STYLE_OVERRIDES[style_name])
    # Stored separately because a Matplotlib Cycler is not JSON serializable.
    style["_palette_colors"] = palettes[palette_name]
    return style


def _matplotlib_style(style: dict[str, Any]) -> dict[str, Any]:
    try:
        import matplotlib as mpl
    except ImportError as exc:
        raise CliError("需要 matplotlib（设备与主机 Python 均已内置）") from exc
    ensure_cjk_font()
    prepared = dict(style)
    colors = prepared.pop("_palette_colors")
    prepared["axes.prop_cycle"] = mpl.cycler(color=colors)
    validated = mpl.RcParams()
    validated.update(prepared)
    return dict(validated)


def apply_publication_style(style_name: str = "default", *, palette_name: str = "okabe_ito_on_white", reset: bool = False) -> dict[str, Any]:
    """Apply a validated style globally and return the settings used."""
    try:
        import matplotlib as mpl
    except ImportError as exc:
        raise CliError("需要 matplotlib（设备与主机 Python 均已内置）") from exc
    if reset:
        mpl.rcdefaults()
    style = _matplotlib_style(get_style(style_name, palette_name=palette_name))
    mpl.rcParams.update(style)
    font = ensure_cjk_font()
    return {
        "style": style_name,
        "palette": palette_name,
        "cjk_font": font,
        "notice": STYLE_NOTICES.get(style_name, "通用视觉预设；请按最终渲染效果复核，不构成期刊合规声明。"),
    }


@contextmanager
def style_context(style_name: str = "default", *, palette_name: str = "okabe_ito_on_white") -> Iterator[dict[str, Any]]:
    """Temporarily apply a preset without leaking global rcParams changes."""
    try:
        import matplotlib as mpl
    except ImportError as exc:
        raise CliError("需要 matplotlib（设备与主机 Python 均已内置）") from exc
    style = _matplotlib_style(get_style(style_name, palette_name=palette_name))
    with mpl.rc_context(style):
        yield {
            "style": style_name,
            "palette": palette_name,
            "cjk_font": ensure_cjk_font(),
            "notice": STYLE_NOTICES.get(style_name),
        }


def set_color_palette(palette_name: str = "okabe_ito_on_white") -> list[str]:
    """Set only the Matplotlib color cycle, preserving other rcParams."""
    try:
        import matplotlib as mpl
    except ImportError as exc:
        raise CliError("需要 matplotlib（设备与主机 Python 均已内置）") from exc
    palettes = available_palettes()
    if palette_name not in palettes:
        raise CliError(f"未知色板 {palette_name!r}；可用: {', '.join(sorted(palettes))}")
    colors = palettes[palette_name]
    mpl.rcParams["axes.prop_cycle"] = mpl.cycler(color=colors)
    return colors


def load_publisher_profiles() -> dict[str, Any]:
    """Load the bundled dated publisher snapshots."""
    try:
        document = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(f"无法加载期刊档案: {exc}") from exc
    profiles = document.get("profiles")
    if not isinstance(profiles, dict):
        raise CliError("期刊档案资产格式损坏")
    return document


def figure_size_for_profile(publisher: str, width: str, *, aspect: float = 0.75) -> tuple[float, float]:
    """Return width/height in inches from a dated profile snapshot."""
    if not (aspect > 0 and aspect < float("inf")):
        raise CliError("aspect 必须是有限正数")
    document = load_publisher_profiles()
    try:
        profile = document["profiles"][publisher]
    except KeyError as exc:
        raise CliError(f"未知出版社 {publisher!r}；可用: {', '.join(sorted(document['profiles']))}") from exc
    widths = profile.get("widths_mm") or {}
    if width not in widths:
        raise CliError(f"{publisher} 没有宽度 {width!r}；可用: {', '.join(sorted(widths))}")
    width_inches = float(widths[width]) / 25.4
    return width_inches, width_inches * aspect


def _mplstyle_value(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def create_style_template(output_file: str | Path, *, style_name: str = "default", palette_name: str = "okabe_ito_on_white", force: bool = False) -> Path:
    """Write a parseable mplstyle file, refusing implicit overwrite."""
    output = checked_output_file(output_file, force=force)
    style = get_style(style_name, palette_name=palette_name)
    colors = [color.lstrip("#") for color in style.pop("_palette_colors")]
    lines = [
        "# Scientific visualization style preset",
        f"# style: {style_name}; palette: {palette_name}",
        "# Generated by scientific-visualization style_presets.py; verify target-journal rules.",
        "",
    ]
    for key, value in style.items():
        lines.append(f"{key}: {_mplstyle_value(key, value)}")
    lines.append("axes.prop_cycle: cycler('color', " + repr(colors).replace('"', "'") + ")")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    atomic_write_bytes(output, payload, force=force)
    return output


def _serializable_style(style_name: str, palette_name: str) -> dict[str, Any]:
    style = get_style(style_name, palette_name=palette_name)
    colors = style.pop("_palette_colors")
    return {
        "schema_version": SCHEMA_VERSION,
        "style": style_name,
        "palette": palette_name,
        "palette_colors": colors,
        "rcparams": style,
        "notice": STYLE_NOTICES.get(style_name, "通用视觉预设；请复核最终渲染效果，不构成期刊合规声明。"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="查看/导出 Matplotlib 风格预设与色板；首次应用样式时自动注册中文字体（Source Han Sans SC）。",
    )
    parser.add_argument("--list", action="store_true", help="列出可用样式与色板")
    parser.add_argument("--show", metavar="STYLE", help="输出某个样式的完整 JSON（rcParams）")
    parser.add_argument("--write", nargs=2, metavar=("STYLE", "PATH"), help="把样式写入 mplstyle 文件")
    parser.add_argument("--palette", default="okabe_ito_on_white", help="色板名（默认 okabe_ito_on_white）")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的样式文件")
    parser.add_argument("--font-status", action="store_true", help="检测并报告中文字体注册状态（需要 matplotlib）")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        if args.font_status:
            try:
                import matplotlib  # noqa: F401
            except ImportError as exc:
                raise CliError("需要 matplotlib 才能检测字体注册") from exc
            print(json.dumps(ensure_cjk_font(force=True), ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.list:
            print(json.dumps({
                "schema_version": SCHEMA_VERSION,
                "styles": sorted(STYLE_OVERRIDES),
                "palettes": {name: colors for name, colors in sorted(available_palettes().items())},
            }, indent=2, sort_keys=True))
            return 0
        if args.show:
            print(json.dumps(_serializable_style(args.show, args.palette), indent=2, sort_keys=True))
            return 0
        if args.write:
            style_name, output = args.write
            written = create_style_template(output, style_name=style_name, palette_name=args.palette, force=args.force)
            print(written)
            return 0
        parser.error("choose --list, --show STYLE, --write STYLE PATH, or --font-status")
    except CliError as exc:
        parser.exit(2, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
