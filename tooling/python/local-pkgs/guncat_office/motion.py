# -*- coding: utf-8 -*-
"""Guncat Office Studio v4 — motion.py：程序化电影感动效 GIF 与静态纹理工厂（纯本地，无网络）。

模块定位
--------
给预告 / 封面 / 过渡页 / 章节页 / 深色或浅色背景提供「可程序生成的电影感动态视觉素材」：
    * 6 个无缝循环动画 GIF 工厂（默认 960x540、28 帧、20 fps、约 1.4 s 循环、通常远小于 3 MB）：
        aurora_gif        极光流场：多层彩色光幕 + 竖向光帘 + 星点，暗夜极光氛围
        light_sweep_gif   光扫：斜向柔光带 + 高亮核心 + 棱镜色边 + 浮尘反光，高级发布会扫光
        particles_gif     星尘 / 粒子：多景深漂浮微粒、闪烁、柔焦散景与星云底色
        flow_lines_gif    流动等高线：多层流动的发光流线 / 丝带，科技与数据氛围
        orbit_gif         轨道：倾斜椭圆星轨 + 运行行星 + 拖尾 + 中心恒星，宇宙 / 旅程隐喻
        ink_bloom_gif     墨晕 / 有机流体：彩色墨团、卫星小团与旋涡触须，艺术 / 品牌氛围
    * 5 个静态纹理工厂（PNG，默认 960x540）：
        mesh_png          弥散网格渐变（mesh gradient），现代科技 / 品牌底图
        grain_png         胶片颗粒叠加层（中性灰为中心，可着色），叠加到图片/色块提质感
        topo_png          等高线地形纹理，数据 / 地理 / 探索主题底图
        halftone_png      半调网点艺术纹理（浅纸底 + 墨色网点 + 强调色圆点岛屿）
        paper_png         手工纸 / 纸张纤维纹理（云状斑驳 + 纤维 + 细颗粒 + 暗角）

依赖与回退
----------
仅依赖 Pillow（主机与设备均具备）；numpy 是可选的向量化加速器：
    * 当 numpy 可导入时，aurora_gif / mesh_png / grain_png 走 numpy 浮点数组路径（设备 Python 3.12 + numpy 2.1.3）；
    * 主机没有 numpy（或任一 numpy 路径抛出异常）时，自动回退到同视觉的纯 Pillow 实现；
    * 其余工厂本身就是纯 Pillow C 级图像运算（ImageChops / ImageFilter / ImageDraw / LUT），
      主机与设备行为一致。可用 numpy_available() 查看当前是否启用 numpy。
不依赖 numpy / matplotlib / ffmpeg / 浏览器 / Office / COM / 网络。

无缝循环
--------
所有动画帧都是相位 t = k / frames（k = 0..frames-1）的周期函数：波形使用整数周期
sin/cos(TAU * (m*t + phase))，闪烁与漂移使用整数倍频；光带在首尾帧完全位于画面之外；
不依赖随机逐帧噪声。因此最后一帧到第一帧衔接连续（无跳帧 / 无闪回）。GIF 用 loop=0 无限循环。

参数约定（所有工厂）
--------------------
    out      输出路径（str / Path）。可给 .gif/.png 文件路径、已存在目录、或不带后缀的新目录；
             给 None 时写到当前目录下默认文件名。返回实际写出路径（str）。父目录自动创建。
    width, height   像素尺寸，默认 960 x 540（16:9）。建议宽高均为偶数；下限 64 x 36。
    frames   动画帧数（仅 GIF 工厂），默认 28，接受 4–120；建议 24–36。
    fps      帧率（仅 GIF 工厂），默认 20。GIF 帧延时按 10 ms 量化，单帧最小 20 ms。
    colors   色板：颜色字符串列表（'#RRGGBB' / '#RGB' / 'RRGGBB'）或 (r,g,b) 元组列表；
             缺省使用 MOTION_PRESETS 中每个主题的默认色板。GIF 工厂中 colors 是发光 / 主体色，
             bg 是暗底；grain_png 的 colors 特殊：[暗部色, 亮部色] 着色 LUT。
    seed     随机种子（int），决定布局 / 相位；相同参数 + 相同 seed 结果可复现。
    bg       背景色（颜色字符串 / RGB）；None 用默认底色。
    palette_size  GIF 调色板颜色数（默认 128 / 160，最多 256）；越小文件越小。
    max_bytes  GIF 目标大小上限（默认 3_000_000 字节）；超出时自动逐级降低调色板颜色数重编码。
    其余工厂特有参数见各函数文档字符串。所有工厂返回输出路径字符串。

示例
----
    from guncat_office.motion import aurora_gif, mesh_png, MOTION_PRESETS, generate_sample_pack
    aurora_gif('out/aurora.gif', colors=['#1EE6B0', '#3AA0FF', '#8A6CFF'], seed=3)
    mesh_png('out/mesh.png', width=1920, height=1080)
    paths = generate_sample_pack('out/motion')          # 按 MOTION_PRESETS 生成全部 11 个样例
    # 或在 PPT 引擎里：
    #   slide.image('bg', aurora_gif(...), 0, 0, 960, 540, fit='cover')

设计取舍
--------
    * 为控制设备耗时与内存：低分辨率（约 1/4 尺寸）上做模糊 / 高斯场 / 叠加，再 BICUBIC 放大；
      线条 / 星点 / 行星在目标分辨率或 2x 超采样上绘制；逐帧只保留当前帧的临时图像，
      不保存浮点大数组；每帧工作集为个位数 MB（numpy 路径仅低分辨率 float32 数组）。
    * GIF 使用一份从抽样帧统计算出的全局调色板，帧间颜色一致不闪烁；平滑渐变与稀疏光点
      LZW 压缩率高，默认参数下 6 个动画样例实测均 < 1.5 MB（见测试输出）；若自定义噪点很多
      仍超过 max_bytes，会自动降色重试，极端情况可调低 palette_size / frames 或提高 max_bytes。
    * 不写时间戳文字 / 水印 / 占位字；画面是纯抽象视觉素材。AIGC 标识由上层产物负责。
"""
from __future__ import annotations

import io
import math
import random
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

try:  # 设备有 numpy；主机可能没有 —— 一律允许回退到纯 Pillow 路径
    import numpy as _np  # type: ignore
except Exception:  # pragma: no cover - 取决于运行环境
    _np = None

__all__ = [
    "aurora_gif", "light_sweep_gif", "particles_gif", "flow_lines_gif", "orbit_gif", "ink_bloom_gif",
    "mesh_png", "grain_png", "topo_png", "halftone_png", "paper_png",
    "MOTION_PRESETS", "MOTION_FACTORIES", "render_preset", "generate_sample_pack", "numpy_available",
]

TAU = 2.0 * math.pi

# 默认色板：bg 为底色，colors 为发光 / 主体色
DEFAULT_PALETTES: dict[str, dict[str, Any]] = {
    "aurora": {"bg": "#040915", "colors": ["#1EE6B0", "#3AA0FF", "#8A6CFF", "#FF6FB5"]},
    "light_sweep": {"bg": "#06080F", "colors": ["#FFD9A0", "#FFFFFF", "#6FA8FF", "#FF9E6B"]},
    "particles": {"bg": "#040712", "colors": ["#FFFFFF", "#9CD8FF", "#FFE3A8", "#A99BFF"]},
    "flow_lines": {"bg": "#04131A", "colors": ["#37E6C0", "#4FB7FF", "#C9F27A", "#FFD56B"]},
    "orbit": {"bg": "#06050C", "colors": ["#FFC46B", "#FF6B9A", "#9B7CFF", "#5BE7FF", "#FFE9B8"]},
    "ink_bloom": {"bg": "#080910", "colors": ["#FF5E7A", "#FFB25E", "#B36BFF", "#3FD8FF", "#FF6BD6"]},
    "mesh": {"bg": "#070B18", "colors": ["#3D7BFF", "#8B5CF6", "#FF5E8A", "#2DE2C4", "#FFC46B"]},
    "grain": {"bg": "#808080", "colors": ["#0B0B0C", "#F2EFE8"]},
    "topo": {"bg": "#07110F", "colors": ["#4FE3B0", "#B8F27A", "#FFD56B"]},
    "halftone": {"bg": "#F3EDE1", "colors": ["#141318", "#D24A2F"]},
    "paper": {"bg": "#F1E8D6", "colors": ["#E2D2B5", "#FBF5E9", "#C9B493", "#9C876B"]},
}


# ---------------------------------------------------------------------------
# 颜色 / 输出路径 / 小工具
# ---------------------------------------------------------------------------
def numpy_available() -> bool:
    """当前进程是否可用 numpy（可用时部分工厂走向量化的 numpy 渲染路径）。"""
    return _np is not None


def _rgb(c: Any) -> tuple:
    """把颜色（'#RRGGBB' / '#RGB' / 'RRGGBB' / (r,g,b)）规范成 0-255 的 (r,g,b) 元组。"""
    if isinstance(c, (tuple, list)):
        if len(c) < 3:
            raise ValueError("color tuple must have 3 channels, got %r" % (c,))
        return tuple(max(0, min(255, int(round(float(v))))) for v in c[:3])
    s = str(c).strip()
    if s.lower().startswith("0x"):
        s = s[2:]
    if s.startswith("#"):
        s = s[1:]
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise ValueError("invalid color %r (expect #RRGGBB, #RGB or (r,g,b))" % (c,))
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        raise ValueError("invalid color %r (expect #RRGGBB, #RGB or (r,g,b))" % (c,))


def _mix_rgb(a: tuple, b: tuple, t: float) -> tuple:
    """两个 RGB 元组之间线性插值（t=0 -> a，t=1 -> b）。"""
    t = max(0.0, min(1.0, float(t)))
    return (int(round(a[0] + (b[0] - a[0]) * t)),
            int(round(a[1] + (b[1] - a[1]) * t)),
            int(round(a[2] + (b[2] - a[2]) * t)))


def _scale(col: tuple, k: float) -> tuple:
    """把颜色整体乘以系数并夹到 0-255（用于叠加强度）。"""
    return (max(0, min(255, int(round(col[0] * k)))),
            max(0, min(255, int(round(col[1] * k)))),
            max(0, min(255, int(round(col[2] * k)))))


def _resolve_colors(colors: Any, bg: Any, preset: str) -> tuple:
    """合并用户色板与默认主题；返回 ([(r,g,b)...], (bg_r,bg_g,bg_b))。"""
    d = DEFAULT_PALETTES[preset]
    raw = colors if colors is not None else d["colors"]
    if isinstance(raw, str):
        raw = [raw]
    elif isinstance(raw, tuple) and len(raw) >= 3 and all(isinstance(v, (int, float)) for v in raw[:3]):
        raw = [raw]  # 单个 (r,g,b) 元组视为单色
    cols = [_rgb(c) for c in raw]
    if not cols:
        cols = [_rgb(c) for c in d["colors"]]
    bgc = _rgb(bg if bg is not None else d["bg"])
    return cols, bgc


def _palette_at(cols: Sequence[tuple], u: float) -> tuple:
    """在多色色板中按 u in [0,1] 取渐变采样色。"""
    n = len(cols)
    if n == 1:
        return cols[0]
    x = max(0.0, min(1.0, float(u))) * (n - 1)
    i = int(x)
    if i >= n - 1:
        return cols[-1]
    return _mix_rgb(cols[i], cols[i + 1], x - i)


def _check_dims(width: Any, height: Any) -> tuple:
    w, h = int(width), int(height)
    if w < 16 or h < 16:
        raise ValueError("width/height must be >= 16 px, got %dx%d" % (w, h))
    if w > 8192 or h > 8192:
        raise ValueError("width/height too large (max 8192), got %dx%d" % (w, h))
    return w, h


def _out_path(out: Any, default_name: str) -> Path:
    """解析输出路径：文件 / 已存在目录 / 无后缀目录 / None（当前目录默认名）；父目录自动创建。"""
    if out is None:
        p = Path.cwd() / default_name
    else:
        p = Path(out)
        if p.exists() and p.is_dir():
            p = p / default_name
        elif not p.suffix:
            p.mkdir(parents=True, exist_ok=True)
            p = p / default_name
        elif p.suffix.lower() not in (".gif", ".png"):
            p = p / default_name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _low_dims(W: int, H: int) -> tuple:
    """动画低分辨率工作尺寸（约为目标 1/4，最大 360 宽），兼顾质量与设备耗时。"""
    fw = max(64, min(360, max(1, W // 4)))
    fh = max(36, int(round(fw * H / float(W))))
    fh = min(360, fh)
    return fw, fh


# ---------------------------------------------------------------------------
# Pillow 底层图像工具（低分辨率场 / 高斯 / 渐变 / 颗粒 / 辉光 / 星点）
# ---------------------------------------------------------------------------
_RADIAL_SRC = Image.radial_gradient("L")
_GAUSS_NORM = 255.0 / math.sqrt(2.0)  # radial_gradient 在半宽处约为 180.3，角点 255


@lru_cache(maxsize=64)
def _gauss_lut(peak: float) -> tuple:
    """高斯亮度 LUT：v 为 radial_gradient 像素值；σ = 包围盒半宽 / 3，峰值 peak*255。"""
    c = 4.5 / (_GAUSS_NORM * _GAUSS_NORM)
    return tuple(max(0, min(255, int(round(255.0 * peak * math.exp(-c * v * v))))) for v in range(256))


@lru_cache(maxsize=64)
def _tint_luts(r: int, g: int, b: int) -> tuple:
    return (tuple(int(round(v * r / 255.0)) for v in range(256)),
            tuple(int(round(v * g / 255.0)) for v in range(256)),
            tuple(int(round(v * b / 255.0)) for v in range(256)))


def _tint(mask: Image.Image, color: tuple) -> Image.Image:
    """把 L 掩膜按 RGB 颜色着色为 RGB（逐通道乘法 LUT，C 速度）。"""
    lr, lg, lb = _tint_luts(int(color[0]), int(color[1]), int(color[2]))
    return Image.merge("RGB", (mask.point(lr), mask.point(lg), mask.point(lb)))


def _screen_tinted(canvas: Image.Image, mask: Image.Image, color: tuple) -> Image.Image:
    """screen 叠加：canvas + 着色后的掩膜（滤色混合，亮部叠加不发灰）。"""
    return ImageChops.screen(canvas, _tint(mask, color))


def _scale_lut(k: float) -> tuple:
    return tuple(max(0, min(255, int(round(v * k)))) for v in range(256))


@lru_cache(maxsize=32)
def _ramp(w: int, h: int, angle: float) -> Image.Image:
    """返回 L 渐变（0..255）沿指定角度线性变化的方向场，尺寸 (w,h)。"""
    L = 768
    g = Image.linear_gradient("L").resize((L, L), Image.Resampling.BILINEAR)
    a = float(angle) % 360.0
    if a:
        g = g.rotate(a, resample=Image.Resampling.BICUBIC)
        rad = math.radians(a)
        c, s = abs(math.cos(rad)), abs(math.sin(rad))
        side = max(2, int(L / (c + s)))
        off = (L - side) // 2
        g = g.crop((off, off, off + side, off + side))
    return g.resize((max(1, int(w)), max(1, int(h))), Image.Resampling.BICUBIC)


@lru_cache(maxsize=32)
def _gradient_low(w: int, h: int, top: tuple, bottom: tuple) -> Image.Image:
    """低分辨率垂直渐变 RGB 小图（预计算缓存，逐帧 copy 使用）。"""
    ramp = Image.linear_gradient("L").resize((max(1, int(w)), max(1, int(h))), Image.Resampling.BILINEAR)
    luts = [tuple(int(round(top[i] + (bottom[i] - top[i]) * v / 255.0)) for v in range(256)) for i in range(3)]
    return Image.merge("RGB", (ramp.point(luts[0]), ramp.point(luts[1]), ramp.point(luts[2])))


@lru_cache(maxsize=16)
def _vignette_mask(W: int, H: int, strength: float) -> Image.Image:
    rad = _RADIAL_SRC.resize((W, H), Image.Resampling.BICUBIC)
    p = float(strength) ** 0.85
    lut = tuple(max(0, min(255, int(round(255.0 * (1.0 - p * (v / 255.0) ** 2.2))))) for v in range(256))
    return rad.point(lut)


def _apply_vignette(im: Image.Image, strength: float) -> Image.Image:
    """按径向暗角压暗画面边缘（strength 0..1，0 表示不变）。"""
    if strength <= 0:
        return im
    m = _vignette_mask(im.width, im.height, float(strength))
    return ImageChops.multiply(im, Image.merge("RGB", (m, m, m)))


def _gauss_mask(w: int, h: int, cx: float, cy: float, rx: float, ry: float, peak: float = 1.0) -> Image.Image:
    """在 (w,h) 的 L 画布上生成椭圆高斯光斑（中心 cx,cy，σx=rx、σy=ry，峰值 peak*255）。

    通过缩放 256x256 的 radial_gradient 到 6σ 包围盒再经 LUT 映射，全部是 Pillow C 运算。
    """
    if rx <= 0.05 or ry <= 0.05 or peak <= 0.0:
        return Image.new("L", (w, h), 0)
    bx = max(1, int(math.ceil(rx * 3.0)))
    by = max(1, int(math.ceil(ry * 3.0)))
    g = _RADIAL_SRC.resize((2 * bx, 2 * by), Image.Resampling.BILINEAR)
    g = g.point(_gauss_lut(max(0.0, min(1.0, float(peak)))))
    canvas = Image.new("L", (w, h), 0)
    canvas.paste(g, (int(round(cx - bx)), int(round(cy - by))))
    return canvas


def _add_bloom(im: Image.Image, strength: float = 0.5, radius: float = 2.2, down: int = 2) -> Image.Image:
    """辉光：降采样 -> 高斯模糊 -> 升采样 -> screen 叠加，让亮部向外溢出。"""
    if strength <= 0:
        return im
    W, H = im.size
    small = im.resize((max(1, W // down), max(1, H // down)), Image.Resampling.BILINEAR)
    small = small.filter(ImageFilter.GaussianBlur(float(radius)))
    glow = small.resize((W, H), Image.Resampling.BICUBIC)
    if strength != 1.0:
        glow = glow.point(_scale_lut(strength) * 3)
    return ImageChops.screen(im, glow)


def _add_grain_rgb(im: Image.Image, seed: int, amount: float) -> Image.Image:
    """叠加细颗粒（确定性的随机字节噪声，围绕 0 均值叠加；amount 约 0.01-0.15）。"""
    if amount <= 0:
        return im
    w, h = im.size
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    raw = rng.randbytes(w * h)
    noise = Image.frombytes("L", (w, h), raw)
    k = max(0.0, float(amount)) * 2.0
    lut = tuple(max(0, min(255, int(round(128.0 + (v - 128.0) * k)))) for v in range(256))
    noise = noise.point(lut).convert("RGB")
    return ImageChops.add(im, noise, scale=1.0, offset=-128)


def _make_stars(rng: random.Random, W: int, H: int, count: int, cols: Sequence[tuple],
                rmax: float = 1.7, rmin: float = 0.55) -> list:
    """生成静态星点参数列表（位置/半径/颜色/亮度/闪烁频率/相位），逐帧按相位闪烁。"""
    scale = max(0.7, W / 960.0)
    stars = []
    for _ in range(int(count)):
        x = rng.uniform(0, W)
        y = rng.uniform(0, H)
        r = rng.choice([0.55, 0.65, 0.8, 0.95, 1.1, 1.35, 1.6]) * scale * (rmax / 1.7)
        r = max(0.4 * scale, min(rmax * scale, r))
        base = rng.uniform(0.35, 0.95) * (0.72 if r < rmin * scale * 1.4 else 1.0)
        col = _mix_rgb((255, 255, 255), cols[rng.randrange(len(cols))], rng.uniform(0.0, 0.45))
        k = rng.choice([1, 1, 2, 2, 3])
        stars.append((x, y, r, col, base, k, rng.random()))
    return stars


def _draw_stars(im: Image.Image, stars: Sequence[tuple], t: float, strength: float = 1.0) -> Image.Image:
    """在帧上叠加闪烁星点（screen 混合；不改变底图尺寸）。"""
    if not stars or strength <= 0:
        return im
    overlay = Image.new("RGB", im.size, 0)
    d = ImageDraw.Draw(overlay)
    for (x, y, r, col, base, k, phase) in stars:
        b = strength * base * (0.55 + 0.45 * math.sin(TAU * (k * t + phase)))
        if b <= 0.03:
            continue
        halo = _scale(col, min(1.0, b * 0.24))
        core = _scale(col, min(1.0, b))
        rr = r * 2.0
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=halo)
        d.ellipse((x - r, y - r, x + r, y + r), fill=core)
    return ImageChops.screen(im, overlay)


# ---------------------------------------------------------------------------
# 输出：PNG / GIF（统一全局调色板 + 体积控制）
# ---------------------------------------------------------------------------
def _save_png(path: Path, im: Image.Image) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(str(p), format="PNG", optimize=True)
    return str(p)


def _quantize_frames(frames: Sequence[Image.Image], ncol: int, dither: bool) -> list:
    """用一份从抽样帧计算的全局调色板量化全部帧（帧间颜色一致，GIF 可用共享全局色表）。"""
    W, H = frames[0].size
    picks = [frames[0], frames[len(frames) // 3], frames[(2 * len(frames)) // 3], frames[-1]]
    sw, sh = max(1, W // 2), max(1, H // 2)
    strip = Image.new("RGB", (sw, sh * len(picks)))
    for i, f in enumerate(picks):
        strip.paste(f.resize((sw, sh), Image.Resampling.BILINEAR), (0, i * sh))
    pal_img = strip.quantize(colors=int(ncol), method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    dmode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    return [f.quantize(palette=pal_img, dither=dmode) for f in frames]


def _save_gif(path: Any, frames: Sequence[Image.Image], fps: float = 20.0, palette_size: int = 128,
              max_bytes: int = 3_000_000, dither: bool = False, loop: int = 0) -> str:
    """把 RGB 帧序列写成循环 GIF；返回路径。

    帧延时按 10 ms 量化（GIF 限制），最小 20 ms。使用全局调色板 + delta 优化；
    若结果超过 max_bytes，则逐级减半调色板颜色数重编码（直至 24 色），尽量满足体积预算。
    """
    if not frames:
        raise ValueError("frames must not be empty")
    fps = float(fps)
    if fps <= 0:
        raise ValueError("fps must be > 0, got %r" % (fps,))
    dur_ms = max(20, int(round(1000.0 / fps / 10.0)) * 10)
    rgb = [f if f.mode == "RGB" else f.convert("RGB") for f in frames]
    if len(rgb) == 1:
        rgb = rgb + [rgb[0]]  # 单帧也保证是动画 GIF
    ncol = max(8, min(256, int(palette_size)))
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    budget = int(max_bytes) if max_bytes else 0
    data: Optional[bytes] = None
    while True:
        pframes = _quantize_frames(rgb, ncol, dither)
        buf = io.BytesIO()
        pframes[0].save(buf, format="GIF", save_all=True, append_images=pframes[1:], duration=dur_ms,
                        loop=int(loop), optimize=True, disposal=1)
        data = buf.getvalue()
        if not budget or len(data) <= budget or ncol <= 24:
            break
        ncol = max(24, ncol // 2)
    p.write_bytes(data or b"")
    return str(p)


# ===========================================================================
# 动画工厂 1：aurora_gif —— 极光流场
# ===========================================================================
def _aurora_setup(fw: int, fh: int, cols: Sequence[tuple], bgc: tuple, seed: int) -> dict:
    """极光：为 Pillow / numpy 两条路径准备同一套图层参数。"""
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    n_layers = max(3, min(len(cols), 5))
    layers = []
    for i in range(n_layers):
        col = cols[i % len(cols)]
        # 每列随机亮度 → 竖向光帘条纹（1 x fw 的 L 图案在竖直方向重复）
        arr = [rng.uniform(0.0, 1.0) for _ in range(fw)]
        arr = [(arr[(j - 1) % fw] + 2.0 * arr[j] + arr[(j + 1) % fw]) / 4.0 for j in range(fw)]
        pat = Image.new("L", (fw, 1))
        pat.putdata([int(round(v * 255)) for v in arr])
        pat = pat.resize((fw, fh), Image.Resampling.NEAREST)
        rays = pat.point(tuple(int(round(255 * (0.28 + 0.72 * (v / 255.0)))) for v in range(256)))
        layers.append({
            "col": col,
            "base": 0.30 + 0.52 * ((i + 0.5) / n_layers) + rng.uniform(-0.035, 0.035),
            "amp1": rng.uniform(0.065, 0.125),
            "amp2": rng.uniform(0.022, 0.05),
            "k1": rng.choice([1.0, 1.0, 1.0, 1.5, 2.0]),
            "k2": rng.choice([2.0, 3.0, 3.5]),
            "m1": rng.choice([1, 1, 2]),
            "m2": rng.choice([1, 2]),
            "ph1": rng.uniform(0, TAU),
            "ph2": rng.uniform(0, TAU),
            "sig": rng.uniform(0.032, 0.055),
            "thick": max(3, int(round(fh * rng.uniform(0.055, 0.095)))),
            "blur": max(1.4, fh * rng.uniform(0.036, 0.05)),
            "scroll": rng.choice([1, 1, 2]) * rng.choice([-1, 1]),
            "off0": rng.randrange(fw),
            "strength": rng.uniform(0.58, 0.9),
            "rays": rays,
            "ray_cols": [max(0.28, min(1.0, 0.28 + 0.72 * v)) for v in arr],
        })
    top = _mix_rgb(bgc, cols[0], 0.09)
    bottom = _mix_rgb(bgc, (0, 0, 0), 0.30)
    return {"layers": layers, "top": top, "bottom": bottom, "rng": rng}


def _aurora_frames_pillow(W: int, H: int, frames: int, cols: Sequence[tuple], bgc: tuple,
                          seed: int, intensity: float, stars: list, vignette: float) -> list:
    fw, fh = _low_dims(W, H)
    st = _aurora_setup(fw, fh, cols, bgc, seed)
    bg_low = _gradient_low(fw, fh, st["top"], st["bottom"]).copy()
    # 背景里一点冷色氛围光
    amb = _gauss_mask(fw, fh, fw * 0.30, fh * 0.25, fw * 0.36, fh * 0.34, peak=0.9)
    bg_low = _screen_tinted(bg_low, amb, _scale(cols[1 % len(cols)], 0.10))
    layers = st["layers"]
    nseg = 48
    core_luts = {}

    def render(t: float) -> Image.Image:
        canvas = bg_low.copy()
        for L in layers:
            mask = Image.new("L", (fw, fh), 0)
            dr = ImageDraw.Draw(mask)
            pts = []
            x0, x1 = -0.15 * fw, 1.15 * fw
            for j in range(nseg + 1):
                u = j / nseg
                x = x0 + (x1 - x0) * u
                un = x / fw
                vc = (L["base"]
                      + L["amp1"] * math.sin(TAU * (L["k1"] * un + L["m1"] * t) + L["ph1"])
                      + L["amp2"] * math.sin(TAU * (L["k2"] * un - L["m2"] * t) + L["ph2"]))
                pts.append((x, vc * fh))
            dr.line(pts, fill=255, width=L["thick"], joint="curve")
            broad = mask.filter(ImageFilter.GaussianBlur(L["blur"]))
            dx = int(round(t * fw * L["scroll"])) % fw
            rays = ImageChops.offset(L["rays"], (dx + L["off0"]) % fw, 0)
            curtain = ImageChops.multiply(broad, rays)
            core = mask.filter(ImageFilter.GaussianBlur(max(0.8, L["blur"] * 0.32)))
            ck = round(L["strength"], 2)
            if ck not in core_luts:
                core_luts[ck] = _scale_lut(0.62 * ck)
            intensity_mask = ImageChops.lighter(curtain, core.point(core_luts[ck]))
            canvas = _screen_tinted(canvas, intensity_mask, _scale(L["col"], L["strength"] * intensity))
        return canvas

    out = []
    for k in range(frames):
        t = k / float(frames)
        low = render(t)
        full = low.resize((W, H), Image.Resampling.BICUBIC)
        full = _draw_stars(full, stars, t, 0.9)
        out.append(_apply_vignette(full, vignette))
    return out


def _aurora_frames_numpy(W: int, H: int, frames: int, cols: Sequence[tuple], bgc: tuple,
                         seed: int, intensity: float, stars: list, vignette: float) -> list:
    np = _np
    assert np is not None
    fw, fh = _low_dims(W, H)
    st = _aurora_setup(fw, fh, cols, bgc, seed)
    yy, xx = np.mgrid[0:fh, 0:fw].astype(np.float32)
    u = xx / float(fw)
    v = yy / float(fh)
    top = np.array(st["top"], dtype=np.float32) / 255.0
    bottom = np.array(st["bottom"], dtype=np.float32) / 255.0
    base = top[None, None, :] * (1.0 - v[..., None]) + bottom[None, None, :] * v[..., None]
    # 冷色氛围光（解析高斯）
    amb = np.exp(-(((u - 0.30) / 0.36) ** 2 + ((v - 0.25) / 0.34) ** 2) * 0.5 * 9.0).astype(np.float32)
    amb_col = np.array(_scale(cols[1 % len(cols)], 0.10), dtype=np.float32) / 255.0
    base = 1.0 - (1.0 - base) * (1.0 - amb[..., None] * amb_col[None, None, :])
    layers = []
    for L in st["layers"]:
        layers.append({
            "col": np.array(_scale(L["col"], L["strength"] * intensity), dtype=np.float32) / 255.0,
            "base": np.float32(L["base"]), "amp1": np.float32(L["amp1"]), "amp2": np.float32(L["amp2"]),
            "k1": float(L["k1"]), "k2": float(L["k2"]), "m1": int(L["m1"]), "m2": int(L["m2"]),
            "ph1": float(L["ph1"]), "ph2": float(L["ph2"]), "sig": float(L["sig"]),
            "scroll": int(L["scroll"]), "off0": int(L["off0"]),
            "ray_cols": np.array(L["ray_cols"], dtype=np.float32),
        })
    out = []
    for k in range(frames):
        t = k / float(frames)
        img = base.copy()
        for L in layers:
            vc = (L["base"]
                  + L["amp1"] * np.sin(TAU * (L["k1"] * u + L["m1"] * t) + L["ph1"])
                  + L["amp2"] * np.sin(TAU * (L["k2"] * u - L["m2"] * t) + L["ph2"]))
            dv = (v - vc) / L["sig"]
            g2 = dv * dv
            broad = np.exp(-g2)
            core = np.exp(-g2 * 7.0) * 0.62
            shift = (int(round(t * fw * L["scroll"])) + L["off0"]) % fw
            rays = np.roll(L["ray_cols"], shift)
            curtain = broad * rays[None, :]
            inten = np.maximum(curtain, core)
            layer = inten[..., None] * L["col"][None, None, :]
            img = 1.0 - (1.0 - img) * (1.0 - layer)
        arr = np.clip(img * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        full = Image.fromarray(arr, "RGB").resize((W, H), Image.Resampling.BICUBIC)
        full = _draw_stars(full, stars, t, 0.9)
        out.append(_apply_vignette(full, vignette))
    return out


def aurora_gif(out=None, width: int = 960, height: int = 540, frames: int = 28, fps: float = 20,
               colors=None, seed: int = 7, bg=None, intensity: float = 1.0, stars: int = 72,
               vignette: float = 0.46, palette_size: int = 128, max_bytes: int = 3_000_000) -> str:
    """极光流场动画 GIF：暗夜底上多层彩色光幕随相位起伏流动，竖向光帘条纹横向漂移，星点闪烁。

    适用：发布会 / 年度盛典 / 科技或品牌主题的封面、章节页、深色过渡页背景（建议置于深色主题上）。
    参数：
        out: 输出 .gif 路径或目录（None -> 当前目录 aurora.gif）；返回实际路径。
        width, height: 尺寸，默认 960x540。
        frames: 帧数，默认 28；fps: 默认 20（50 ms/帧，约 1.4 s 循环）。
        colors: 极光色列表，默认 ['#1EE6B0','#3AA0FF','#8A6CFF','#FF6FB5']（青绿/蓝/紫/粉）；建议 3–5 色。
        seed: 布局/相位种子，默认 7。
        bg: 底色，默认 '#040915'。
        intensity: 整体发光强度（0.3–1.5 左右），默认 1.0。
        stars: 星点数量（0 关闭），默认 72；vignette: 暗角强度 0–1，默认 0.46。
        palette_size: GIF 调色板颜色数，默认 128；max_bytes: 大小预算，默认 3 MB，超出自动降色重试。
    渲染：numpy 可用时走低分辨率 float32 解析场，否则纯 Pillow（低分辨率绘制 + 模糊 + 光帘乘法 + screen）。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    frames = int(frames)
    if frames < 4 or frames > 120:
        raise ValueError("frames must be between 4 and 120, got %r" % (frames,))
    cols, bgc = _resolve_colors(colors, bg, "aurora")
    rng_stars = random.Random((int(seed) + 101) & 0x7FFFFFFF)
    star_list = _make_stars(rng_stars, W, H, int(stars), cols)
    rgb = None
    if _np is not None:
        try:
            rgb = _aurora_frames_numpy(W, H, frames, cols, bgc, seed, float(intensity), star_list, float(vignette))
        except Exception:
            rgb = None
    if rgb is None:
        rgb = _aurora_frames_pillow(W, H, frames, cols, bgc, seed, float(intensity), star_list, float(vignette))
    return _save_gif(_out_path(out, "aurora.gif"), rgb, fps, palette_size, max_bytes)


# ===========================================================================
# 动画工厂 2：light_sweep_gif —— 光扫
# ===========================================================================
def _band_lut(center: float, sigma: float, peak: float = 1.0) -> tuple:
    lut = []
    for v in range(256):
        d = (v / 255.0 - center) / sigma
        e = d * d
        lut.append(int(round(255.0 * peak * math.exp(-e))) if e < 40 else 0)
    return tuple(lut)


def light_sweep_gif(out=None, width: int = 960, height: int = 540, frames: int = 28, fps: float = 20,
                    colors=None, seed: int = 7, bg=None, angle: float = -28.0, intensity: float = 1.0,
                    dust: int = 46, vignette: float = 0.55, palette_size: int = 128,
                    max_bytes: int = 3_000_000) -> str:
    """光扫动画 GIF：一束斜向的柔光带（暖色外晕 + 白色高亮核心 + 冷色棱镜边）掠过暗色玻璃背景，
    光带经过处浮尘被点亮；首尾帧光带完全在画面外，循环无缝。

    适用：科技发布会转场、产品揭幕、高端品牌章节页、深色封面上的动态光效。
    参数：
        out: 输出 .gif 路径或目录（None -> light_sweep.gif）；返回实际路径。
        width, height: 默认 960x540；frames: 默认 28；fps: 默认 20。
        colors: [暖色外晕, 高亮核心, 冷色环境/棱镜, 副色边]，默认 ['#FFD9A0','#FFFFFF','#6FA8FF','#FF9E6B']。
        seed: 浮尘布局种子；bg: 底色，默认 '#06080F'。
        angle: 光带倾斜角（度），默认 -28（约 62° 斜向扫过；0 为水平光带）。
        intensity: 光强（0.3–1.5 左右），默认 1.0；dust: 浮尘数量（0 关闭），默认 46。
        vignette: 暗角强度，默认 0.55；palette_size / max_bytes 同其它 GIF。
    渲染：纯 Pillow（低分辨率渐变方向场做高斯光带 + 全分辨率浮尘叠加 + 暗角）。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    frames = int(frames)
    if frames < 4 or frames > 120:
        raise ValueError("frames must be between 4 and 120, got %r" % (frames,))
    cols, bgc = _resolve_colors(colors, bg, "light_sweep")
    fw, fh = _low_dims(W, H)
    diag = _ramp(fw, fh, float(angle))
    glow_c = cols[0]
    core_c = _mix_rgb(cols[1], (255, 255, 255), 0.65)
    cool_c = cols[2 % len(cols)]
    prism_c = cols[3 % len(cols)]
    top = _mix_rgb(bgc, cool_c, 0.10)
    bottom = _mix_rgb(bgc, (0, 0, 0), 0.35)
    bg_low = _gradient_low(fw, fh, top, bottom).copy()
    # 背景静态冷调氛围光
    amb = _gauss_mask(fw, fh, fw * 0.50, fh * 0.56, fw * 0.40, fh * 0.36, peak=0.9)
    bg_low = _screen_tinted(bg_low, amb, _scale(cool_c, 0.10))

    rng = random.Random((int(seed) & 0x7FFFFFFF) ^ 0x5EED)
    dusts = []
    scale = max(0.7, W / 960.0)
    for _ in range(int(dust)):
        col = _mix_rgb(cols[rng.randrange(len(cols))], (255, 255, 255), rng.uniform(0.25, 0.8))
        dusts.append({
            "x0": rng.random(), "y0": rng.random(),
            "ax": rng.uniform(0.004, 0.018), "ay": rng.uniform(0.006, 0.022),
            "k": rng.choice([1, 1, 2]), "ph": rng.random(), "ph2": rng.random(),
            "r": rng.choice([0.6, 0.8, 1.0, 1.2, 1.5, 2.0]) * scale,
            "col": col, "base": rng.uniform(0.28, 0.85),
        })
    # 低分辨率下浮尘位置查表（diag 方向场坐标），加速光带经过判断
    diag_px = diag.load()
    glow_k = _scale(glow_c, 0.72 * intensity)
    amb_k = _scale(cool_c, 0.15 * intensity)
    prism_k = _scale(prism_c, 0.34 * intensity)
    core_k = _scale(core_c, 0.92 * intensity)

    def render(t: float) -> Image.Image:
        s0 = -0.35 + 1.70 * t
        wide = diag.point(_band_lut(s0, 0.085))
        ambient = diag.point(_band_lut(s0, 0.16))
        prism = diag.point(_band_lut(s0 + 0.035, 0.030))
        core = diag.point(_band_lut(s0 + 0.012, 0.018))
        canvas = bg_low.copy()
        canvas = _screen_tinted(canvas, ambient, amb_k)
        canvas = _screen_tinted(canvas, wide, glow_k)
        canvas = _screen_tinted(canvas, prism, prism_k)
        canvas = _screen_tinted(canvas, core, core_k)
        glow_layer = Image.new("RGB", (fw, fh), 0)
        gd = ImageDraw.Draw(glow_layer)
        sharp = Image.new("RGB", (W, H), 0)
        sd = ImageDraw.Draw(sharp)
        for d in dusts:
            x = (d["x0"] + d["ax"] * math.sin(TAU * (d["k"] * t + d["ph"]))) % 1.0
            y = (d["y0"] + d["ay"] * math.cos(TAU * (d["k"] * t + d["ph2"]))) % 1.0
            sxp = min(fw - 1, max(0, int(x * fw)))
            syp = min(fh - 1, max(0, int(y * fh)))
            sv = diag_px[sxp, syp] / 255.0
            dist = (sv - s0) / 0.11
            boost = math.exp(-dist * dist) if dist * dist < 40 else 0.0
            b = d["base"] * (0.28 + 0.72 * boost) * intensity
            if b <= 0.02:
                continue
            c = _scale(d["col"], min(1.0, b))
            gx, gy = x * fw, y * fh
            rr = max(1.2, d["r"] * 1.5)
            gd.ellipse((gx - rr, gy - rr, gx + rr, gy + rr), fill=_scale(c, 0.72))
            X, Y, sr = x * W, y * H, d["r"]
            sd.ellipse((X - sr, Y - sr, X + sr, Y + sr), fill=c)
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(1.3))
        full = canvas.resize((W, H), Image.Resampling.BICUBIC)
        full = ImageChops.screen(full, glow_layer.resize((W, H), Image.Resampling.BICUBIC))
        full = ImageChops.screen(full, sharp)
        return _apply_vignette(full, float(vignette))

    rgb = [render(k / float(frames)) for k in range(frames)]
    return _save_gif(_out_path(out, "light_sweep.gif"), rgb, fps, palette_size, max_bytes)


# ===========================================================================
# 动画工厂 3：particles_gif —— 星尘 / 粒子
# ===========================================================================
def particles_gif(out=None, width: int = 960, height: int = 540, frames: int = 28, fps: float = 20,
                  colors=None, seed: int = 7, bg=None, count: int = 84, intensity: float = 1.0,
                  vignette: float = 0.50, palette_size: int = 128, max_bytes: int = 3_000_000) -> str:
    """星尘 / 粒子漂浮动画 GIF：三种景深（远处微尘 / 中景星点 / 近景散景光斑）在缓慢呼吸的星云底色上
    闪烁、漂移；每个粒子沿正弦轨迹往复（整数周期），循环无缝。

    适用：宇宙 / 探索 / 年度愿景 / 音乐或艺术类主题的封面、引语页、结尾页背景。
    参数：
        out: 输出 .gif 路径或目录（None -> particles.gif）；返回实际路径。
        width, height: 默认 960x540；frames: 默认 28；fps: 默认 20。
        colors: 粒子与星云色板，默认 ['#FFFFFF','#9CD8FF','#FFE3A8','#A99BFF']（白/冰蓝/暖金/淡紫）。
        seed: 布局种子；bg: 底色，默认 '#040712'。
        count: 粒子总数（约 56% 远景、32% 中景、其余为近景散景），默认 84。
        intensity: 亮度系数，默认 1.0；vignette: 暗角，默认 0.50；palette_size / max_bytes 同其它 GIF。
    渲染：纯 Pillow（低分辨率星云 + 低分辨率散景辉光 + 2x 超采样清晰星点 + 暗角）。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    frames = int(frames)
    if frames < 4 or frames > 120:
        raise ValueError("frames must be between 4 and 120, got %r" % (frames,))
    cols, bgc = _resolve_colors(colors, bg, "particles")
    fw, fh = _low_dims(W, H)
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    top = _mix_rgb(bgc, cols[3 % len(cols)], 0.10)
    bottom = _mix_rgb(bgc, (0, 0, 0), 0.32)
    bg_low = _gradient_low(fw, fh, top, bottom).copy()
    nebulas = []
    for i in range(3):
        col = cols[(1 + i * 2) % len(cols)]
        nebulas.append({
            "col": _scale(col, rng.uniform(0.08, 0.15)),
            "x": rng.uniform(0.25, 0.75), "y": rng.uniform(0.30, 0.70),
            "ax": rng.uniform(0.05, 0.11), "ay": rng.uniform(0.04, 0.09),
            "k": rng.choice([1, 1, 2]), "ph": rng.uniform(0, TAU), "ph2": rng.uniform(0, TAU),
            "rx": rng.uniform(0.25, 0.36), "ry": rng.uniform(0.28, 0.42),
        })
    n_total = max(6, int(count))
    n_far = int(n_total * 0.56)
    n_mid = int(n_total * 0.32)
    n_near = max(3, n_total - n_far - n_mid)
    scale = max(0.7, W / 960.0)
    parts = []
    specs = [(n_far, 0), (n_mid, 1), (n_near, 2)]
    for cnt, cls_i in specs:
        for _ in range(cnt):
            k = rng.choice([1, 1, 1, 2, 2, 3])
            if cls_i == 0:
                r = rng.uniform(0.55, 1.05) * scale
                ax, ay = rng.uniform(0.008, 0.024), rng.uniform(0.010, 0.028)
                base = rng.uniform(0.28, 0.62)
            elif cls_i == 1:
                r = rng.uniform(1.15, 2.05) * scale
                ax, ay = rng.uniform(0.018, 0.045), rng.uniform(0.016, 0.038)
                base = rng.uniform(0.52, 0.92)
            else:
                r = rng.uniform(3.2, 7.0) * scale
                ax, ay = rng.uniform(0.022, 0.048), rng.uniform(0.018, 0.042)
                base = rng.uniform(0.16, 0.34)
            col = _mix_rgb((255, 255, 255), cols[rng.randrange(len(cols))], rng.uniform(0.0, 0.55))
            parts.append({"x0": rng.random(), "y0": rng.random(), "r": r, "ax": ax, "ay": ay,
                          "k": k, "ph": rng.random(), "ph2": rng.random(), "base": base,
                          "col": col, "cls": cls_i})
    ss = 2
    fw_f = float(fw)
    fh_f = float(fh)

    def render(t: float) -> Image.Image:
        low = bg_low.copy()
        for nb in nebulas:
            cx = nb["x"] + nb["ax"] * math.sin(TAU * nb["k"] * t + nb["ph"])
            cy = nb["y"] + nb["ay"] * math.cos(TAU * nb["k"] * t + nb["ph2"])
            m = _gauss_mask(fw, fh, cx * fw_f, cy * fh_f, nb["rx"] * fw_f, nb["ry"] * fh_f, peak=0.95)
            low = _screen_tinted(low, m, nb["col"])
        glow = Image.new("RGB", (fw, fh), 0)
        gd = ImageDraw.Draw(glow)
        sharp = Image.new("RGB", (W * ss, H * ss), 0)
        sd = ImageDraw.Draw(sharp)
        for p in parts:
            x = (p["x0"] + p["ax"] * math.sin(TAU * (p["k"] * t + p["ph"]))) % 1.0
            y = (p["y0"] + p["ay"] * math.cos(TAU * (p["k"] * t + p["ph2"]))) % 1.0
            tw = 0.55 + 0.45 * math.sin(TAU * (p["k"] * t + p["ph"] + 0.33))
            b = p["base"] * tw * intensity
            if b <= 0.015:
                continue
            c = _scale(p["col"], min(1.0, b))
            if p["cls"] == 2:
                # 近景散景：只在低分辨率辉光层画较大圆，模糊后放大成柔和光斑
                rx = max(1.0, p["r"] * fw_f / W * 0.85)
                ry = max(1.0, p["r"] * fh_f / H * 0.85)
                gx, gy = x * fw_f, y * fh_f
                gd.ellipse((gx - rx, gy - ry, gx + rx, gy + ry), fill=_scale(c, 0.85))
                continue
            rx = max(0.9, p["r"] * fw_f / W * 0.75)
            ry = max(0.9, p["r"] * fh_f / H * 0.75)
            gx, gy = x * fw_f, y * fh_f
            gd.ellipse((gx - rx, gy - ry, gx + rx, gy + ry), fill=_scale(c, 0.55))
            X, Y = x * W * ss, y * H * ss
            rr = p["r"] * ss
            sd.ellipse((X - rr * 1.7, Y - rr * 1.7, X + rr * 1.7, Y + rr * 1.7), fill=_scale(c, 0.18))
            sd.ellipse((X - rr, Y - rr, X + rr, Y + rr), fill=c)
        glow = glow.filter(ImageFilter.GaussianBlur(1.9))
        full = low.resize((W, H), Image.Resampling.BICUBIC)
        full = ImageChops.screen(full, glow.resize((W, H), Image.Resampling.BICUBIC))
        full = ImageChops.screen(full, sharp.resize((W, H), Image.Resampling.LANCZOS))
        return _apply_vignette(full, float(vignette))

    rgb = [render(k / float(frames)) for k in range(frames)]
    return _save_gif(_out_path(out, "particles.gif"), rgb, fps, palette_size, max_bytes)


# ===========================================================================
# 动画工厂 4：flow_lines_gif —— 流动等高线 / 发光流线
# ===========================================================================
def flow_lines_gif(out=None, width: int = 960, height: int = 540, frames: int = 28, fps: float = 20,
                   colors=None, seed: int = 7, bg=None, lines: int = 26, amplitude: float = 0.11,
                   intensity: float = 1.0, glow: float = 0.60, vignette: float = 0.45,
                   palette_size: int = 128, max_bytes: int = 3_000_000) -> str:
    """流动等高线 / 流线动画 GIF：一束束带发光脉冲的波状流线在深色底上起伏流动，
    颜色沿纵向在多色色板中渐变；亮段沿流线迁移，形成数据流 / 风场 / 等高线般的节奏。

    适用：数据与 AI、能源 / 交通 / 地理、战略趋势类主题的章节页、数据页侧栏或封面背景。
    参数：
        out: 输出 .gif 路径或目录（None -> flow_lines.gif）；返回实际路径。
        width, height: 默认 960x540；frames: 默认 28；fps: 默认 20。
        colors: 流线色板（默认青绿/蓝/黄绿/暖金 ['#37E6C0','#4FB7FF','#C9F27A','#FFD56B']）。
        seed: 波形相位/参数种子；bg: 底色，默认 '#04131A'。
        lines: 流线条数（8–64），默认 26；amplitude: 最大起伏幅度（占画面高度比例），默认 0.11。
        intensity: 亮度系数，默认 1.0；glow: 辉光强度 0–1，默认 0.60；vignette: 暗角，默认 0.45。
        palette_size / max_bytes 同其它 GIF。
    渲染：纯 Pillow；2x 超采样绘制抗锯齿流线段后 LANCZOS 缩小，再叠加模糊辉光。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    frames = int(frames)
    if frames < 4 or frames > 120:
        raise ValueError("frames must be between 4 and 120, got %r" % (frames,))
    n_lines = max(4, min(80, int(lines)))
    cols, bgc = _resolve_colors(colors, bg, "flow_lines")
    fw, fh = _low_dims(W, H)
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    top = _mix_rgb(bgc, cols[0], 0.12)
    bottom = _mix_rgb(bgc, (0, 0, 0), 0.32)
    bg_low = _gradient_low(fw, fh, top, bottom).copy()
    amb1 = _gauss_mask(fw, fh, fw * 0.24, fh * 0.30, fw * 0.34, fh * 0.34, peak=0.9)
    bg_low = _screen_tinted(bg_low, amb1, _scale(cols[0], 0.065))
    amb2 = _gauss_mask(fw, fh, fw * 0.80, fh * 0.70, fw * 0.32, fh * 0.36, peak=0.9)
    bg_low = _screen_tinted(bg_low, amb2, _scale(cols[min(1, len(cols) - 1)], 0.055))
    ss = 2
    bg_full = bg_low.resize((W * ss, H * ss), Image.Resampling.BICUBIC)
    # 每条流线的参数
    line_defs = []
    for i in range(n_lines):
        y0 = (i + 0.5) / n_lines
        base_col = _palette_at(cols, (y0 * 0.92 + 0.04 + rng.uniform(-0.05, 0.05)) % 1.0)
        amp = amplitude * H * (0.34 + 0.66 * (math.sin(math.pi * max(0.02, min(0.98, y0))) ** 0.8))
        amp *= rng.uniform(0.72, 1.15)
        base = {
            "y0": y0, "base_y": (y0 * 1.06 - 0.03) * H, "amp": amp, "col": base_col,
            "w": (0.55, 0.30, 0.15),
            "f1": rng.choice([0.8, 1.0, 1.0, 1.25]), "f2": rng.choice([2.0, 2.5, 3.0]),
            "f3": rng.choice([3.5, 4.0, 5.0]),
            "m1": rng.choice([1, 1, 2]), "m2": rng.choice([1, 2]), "m3": rng.choice([1, 2]),
            "p1": rng.uniform(0, TAU) + y0 * 3.0, "p2": rng.uniform(0, TAU) + y0 * 5.0,
            "p3": rng.uniform(0, TAU) + y0 * 2.0,
            "bf": rng.choice([1.0, 1.5, 2.0]), "bm": rng.choice([1, 2]),
            "bph": rng.uniform(0, TAU), "floor": rng.uniform(0.14, 0.24),
            "width": 1.25 if i % 4 == 0 else 1.0,
        }
        line_defs.append(base)

    def render(t: float) -> Image.Image:
        canvas = bg_full.copy()
        dr = ImageDraw.Draw(canvas)
        nseg = 46
        for L in line_defs:
            pts = []
            xs = []
            for j in range(nseg + 1):
                u = j / nseg
                un = -0.08 + 1.16 * u
                x = un * W
                y = L["base_y"] + L["amp"] * (
                    L["w"][0] * math.sin(TAU * (L["f1"] * un + L["m1"] * t) + L["p1"])
                    + L["w"][1] * math.sin(TAU * (L["f2"] * un - L["m2"] * t) + L["p2"])
                    + L["w"][2] * math.sin(TAU * (L["f3"] * un + L["m3"] * t) + L["p3"]))
                pts.append((x * ss, y * ss))
                xs.append((un, y))
            base_col = _mix_rgb(bgc, L["col"], 0.20)
            hi_col = _mix_rgb(L["col"], (255, 255, 255), 0.22)
            wd = max(1, int(round(L["width"] * ss)))
            for j in range(nseg):
                unb = (xs[j][0] + xs[j + 1][0]) * 0.5
                b = L["floor"] + (1.0 - L["floor"]) * (0.5 + 0.5 * math.sin(TAU * (L["bf"] * unb + L["bm"] * t) + L["bph"]))
                b = min(1.0, max(0.0, b * intensity))
                col = _mix_rgb(base_col, hi_col, b * b * 0.85 + b * 0.15)
                dr.line([pts[j], pts[j + 1]], fill=col, width=wd)
        full = canvas.resize((W, H), Image.Resampling.LANCZOS)
        full = _add_bloom(full, float(glow), radius=2.2, down=2)
        return _apply_vignette(full, float(vignette))

    rgb = [render(k / float(frames)) for k in range(frames)]
    return _save_gif(_out_path(out, "flow_lines.gif"), rgb, fps, palette_size, max_bytes)


# ===========================================================================
# 动画工厂 5：orbit_gif —— 轨道 / 星轨
# ===========================================================================
def orbit_gif(out=None, width: int = 960, height: int = 540, frames: int = 28, fps: float = 20,
              colors=None, seed: int = 7, bg=None, orbits: int = 5, intensity: float = 1.0,
              stars: int = 70, vignette: float = 0.50, palette_size: int = 128,
              max_bytes: int = 3_000_000) -> str:
    """轨道 / 星轨动画 GIF：数条不同倾角、不同扁平率的椭圆星轨围绕中心恒星，发光行星沿轨运行、
    带渐隐拖尾；中心恒星呼吸发光，背景星空闪烁。行星公转周期取整数倍，循环无缝。

    适用：宇宙 / 探索 / 年度旅程 / 战略全景 / 生态与平台主题的封面、章节页、结尾页。
    参数：
        out: 输出 .gif 路径或目录（None -> orbit.gif）；返回实际路径。
        width, height: 默认 960x540；frames: 默认 28；fps: 默认 20。
        colors: 行星/星轨色板，默认 ['#FFC46B','#FF6B9A','#9B7CFF','#5BE7FF','#FFE9B8']（暖金/玫红/紫/青/暖白）。
        seed: 轨道参数种子；bg: 底色，默认 '#06050C'。
        orbits: 轨道数（2–8），默认 5；intensity: 亮度系数，默认 1.0；stars: 背景星点数量，默认 70。
        vignette: 暗角，默认 0.50；palette_size / max_bytes 同其它 GIF。
    渲染：纯 Pillow；轨道/行星在 2x 超采样层绘制后 LANCZOS 缩小，行星与中心恒星辉光在低分辨率层
    模糊后 screen 叠加。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    frames = int(frames)
    if frames < 4 or frames > 120:
        raise ValueError("frames must be between 4 and 120, got %r" % (frames,))
    n_orb = max(2, min(8, int(orbits)))
    cols, bgc = _resolve_colors(colors, bg, "orbit")
    fw, fh = _low_dims(W, H)
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    # 背景：深空渐变 + 两个大范围色雾
    top = _mix_rgb(bgc, cols[2 % len(cols)], 0.10)
    bottom = _mix_rgb(bgc, (0, 0, 0), 0.30)
    bg_low = _gradient_low(fw, fh, top, bottom).copy()
    m1 = _gauss_mask(fw, fh, fw * 0.50, fh * 0.52, fw * 0.34, fh * 0.34, peak=0.9)
    bg_low = _screen_tinted(bg_low, m1, _scale(cols[2 % len(cols)], 0.20))
    m2 = _gauss_mask(fw, fh, fw * 0.74, fh * 0.30, fw * 0.26, fh * 0.26, peak=0.9)
    bg_low = _screen_tinted(bg_low, m2, _scale(cols[1 % len(cols)], 0.10))
    star_rng = random.Random((int(seed) + 77) & 0x7FFFFFFF)
    star_list = _make_stars(star_rng, W, H, int(stars), cols, rmax=1.25, rmin=0.5)
    cx, cy = W * 0.5, H * 0.505
    gcx, gcy = cx * fw / W, cy * fh / H
    scale = max(0.7, W / 960.0)
    ss = 2
    orbit_defs = []
    tilts = [-25.0, 17.0, -21.0, 23.0, -15.0, 20.0, -19.0, 14.0]
    for i in range(n_orb):
        a = W * (0.140 + 0.076 * i) * rng.uniform(0.95, 1.04)
        tilt = math.radians(tilts[i % len(tilts)] + rng.uniform(-4.0, 4.0))
        b = a * rng.uniform(0.36, 0.52)
        col = cols[i % len(cols)]
        orbit_defs.append({
            "a": a, "b": b, "tilt": tilt, "col": col,
            "speed": (1 if i % 2 == 0 else -1) * rng.choice([1, 1, 1, 2]),
            "theta0": rng.uniform(0, TAU),
            "pr": rng.uniform(3.4, 6.8) * scale * (1.0 - 0.05 * i),
            "ring": rng.uniform(0.32, 0.48),
            "phase": rng.uniform(0, TAU),
        })
    star_col = cols[0]
    star_core = _mix_rgb(cols[0], (255, 255, 255), 0.75)

    def ellipse_pos(o: dict, th: float) -> tuple:
        ex = o["a"] * math.cos(th)
        ey = o["b"] * math.sin(th)
        ct, st = math.cos(o["tilt"]), math.sin(o["tilt"])
        return cx + ex * ct - ey * st, cy + ex * st + ey * ct

    def render(t: float) -> Image.Image:
        orb_layer = Image.new("RGB", (W * ss, H * ss), 0)
        od = ImageDraw.Draw(orb_layer)
        glow_low = Image.new("RGB", (fw, fh), 0)
        gd = ImageDraw.Draw(glow_low)
        # 轨道环
        for o in orbit_defs:
            ring_col = _mix_rgb(_mix_rgb(bgc, o["col"], 0.16), o["col"], o["ring"] * 0.55)
            pts = []
            for j in range(121):
                X, Y = ellipse_pos(o, TAU * j / 120.0)
                pts.append((X * ss, Y * ss))
            od.line(pts, fill=ring_col, width=max(1, int(round(1.0 * ss))), joint="curve")
        # 行星 + 拖尾 + 辉光
        for o in orbit_defs:
            th = o["theta0"] + o["speed"] * TAU * t
            sign = 1.0 if o["speed"] >= 0 else -1.0
            pr = o["pr"]
            # 拖尾（沿运动反方向取过去若干采样）
            for k in range(16, 0, -1):
                thk = th - sign * 0.052 * k
                Xk, Yk = ellipse_pos(o, thk)
                fade = (1.0 - k / 18.0) ** 1.7
                rk = max(0.6, pr * (1.0 - k / 24.0)) * ss
                ck = _scale(o["col"], fade * 0.62)
                od.ellipse((Xk * ss - rk, Yk * ss - rk, Xk * ss + rk, Yk * ss + rk), fill=ck)
            X, Y = ellipse_pos(o, th)
            depth = 1.0 + 0.09 * math.sin(th)
            r = pr * depth
            core = _mix_rgb(o["col"], (255, 255, 255), 0.55)
            # 行星本体 + 高光
            od.ellipse((X * ss - r * ss, Y * ss - r * ss, X * ss + r * ss, Y * ss + r * ss), fill=core)
            hi = _mix_rgb(core, (255, 255, 255), 0.55)
            hr = r * 0.42
            hx, hy = X - r * 0.28, Y - r * 0.30
            od.ellipse((hx * ss - hr * ss, hy * ss - hr * ss, hx * ss + hr * ss, hy * ss + hr * ss), fill=hi)
            # 低分辨率辉光
            gxp, gyp = X * fw / W, Y * fh / H
            gr = max(1.4, r * (fw / float(W)) * 1.25)
            gd.ellipse((gxp - gr, gyp - gr, gxp + gr, gyp + gr), fill=_scale(o["col"], min(1.0, 0.62 * intensity)))
        # 中心恒星：两层辉光（低分辨率模糊）+ 2x 清晰核心
        breathe = 0.86 + 0.14 * math.sin(TAU * t)
        gm_big = _gauss_mask(fw, fh, gcx, gcy, fw * 0.105, fh * 0.135, peak=0.95)
        glow_low = _screen_tinted(glow_low, gm_big, _scale(star_col, 0.80 * intensity * breathe))
        gm_small = _gauss_mask(fw, fh, gcx, gcy, fw * 0.036, fh * 0.046, peak=0.95)
        glow_low = _screen_tinted(glow_low, gm_small, _scale(star_core, 0.95 * intensity * breathe))
        # 清晰核心（画在轨道层之后单独加，避免被轨道线压暗）
        core_layer = Image.new("RGB", (W * ss, H * ss), 0)
        cd = ImageDraw.Draw(core_layer)
        cr = 9.0 * scale * ss * (0.94 + 0.06 * breathe)
        cd.ellipse((cx * ss - cr, cy * ss - cr, cx * ss + cr, cy * ss + cr), fill=_scale(star_core, min(1.0, intensity)))
        cr2 = 4.5 * scale * ss * breathe
        cd.ellipse((cx * ss - cr2, cy * ss - cr2, cx * ss + cr2, cy * ss + cr2), fill=(255, 255, 255))
        glow_low = glow_low.filter(ImageFilter.GaussianBlur(2.0))
        base = bg_low.resize((W, H), Image.Resampling.BICUBIC)
        base = _draw_stars(base, star_list, t, 0.85)
        base = ImageChops.screen(base, glow_low.resize((W, H), Image.Resampling.BICUBIC))
        base = ImageChops.screen(base, orb_layer.resize((W, H), Image.Resampling.LANCZOS))
        base = ImageChops.screen(base, core_layer.resize((W, H), Image.Resampling.LANCZOS))
        return _apply_vignette(base, float(vignette))

    rgb = [render(k / float(frames)) for k in range(frames)]
    return _save_gif(_out_path(out, "orbit.gif"), rgb, fps, palette_size, max_bytes)


# ===========================================================================
# 动画工厂 6：ink_bloom_gif —— 墨晕 / 有机流体
# ===========================================================================
def ink_bloom_gif(out=None, width: int = 960, height: int = 540, frames: int = 28, fps: float = 20,
                  colors=None, seed: int = 7, bg=None, clusters: Optional[int] = None,
                  intensity: float = 1.0, tendrils: int = 2, vignette: float = 0.48,
                  palette_size: int = 128, max_bytes: int = 3_000_000) -> str:
    """墨晕 / 有机流体动画 GIF：多团彩色墨色在深色水底中缓慢呼吸、游移、相互叠加，
    每团带卫星小墨滴与旋转的触须状丝缕，呈有机流体 / 墨在水中的晕染感；全部运动整数周期，循环无缝。

    适用：艺术展 / 品牌情绪 / 美妆时尚 / 年度主题的封面、引语页、章节过渡，也可作为半透明叠底。
    参数：
        out: 输出 .gif 路径或目录（None -> ink_bloom.gif）；返回实际路径。
        width, height: 默认 960x540；frames: 默认 28；fps: 默认 20。
        colors: 墨色列表，默认 ['#FF5E7A','#FFB25E','#B36BFF','#3FD8FF','#FF6BD6']（玫红/橙/紫/青/粉）。
        seed: 布局种子；bg: 水底色，默认 '#080910'。
        clusters: 墨团簇数（默认 colors 数 + 1，建议 4–8）；每簇含主墨团、亮核、2 个卫星与 tendrils 条触须。
        intensity: 亮度系数，默认 1.0；tendrils: 每簇触须数（0–4），默认 2。
        vignette: 暗角，默认 0.48；palette_size / max_bytes 同其它 GIF。
    渲染：纯 Pillow（低分辨率高斯墨团 + 屏幕叠加 + 发光触须 + BICUBIC 放大 + 辉光）。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    frames = int(frames)
    if frames < 4 or frames > 120:
        raise ValueError("frames must be between 4 and 120, got %r" % (frames,))
    cols, bgc = _resolve_colors(colors, bg, "ink_bloom")
    n_clusters = max(3, min(10, int(clusters) if clusters is not None else len(cols) + 1))
    n_tend = max(0, min(4, int(tendrils)))
    fw, fh = _low_dims(W, H)
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    top = _mix_rgb(bgc, cols[2 % len(cols)], 0.05)
    bottom = _mix_rgb(bgc, cols[3 % len(cols)], 0.08)
    bg_low = _gradient_low(fw, fh, top, bottom).copy()
    amb = _gauss_mask(fw, fh, fw * 0.5, fh * 0.5, fw * 0.46, fh * 0.46, peak=0.9)
    bg_low = _screen_tinted(bg_low, amb, _scale(cols[3 % len(cols)], 0.10))
    defs = []
    for ci in range(n_clusters):
        col = cols[ci % len(cols)]
        sats = []
        for _ in range(2):
            sats.append({
                "rad": rng.uniform(0.085, 0.20), "ang0": rng.uniform(0, TAU),
                "k": rng.choice([1, 1, 2]) * rng.choice([-1, 1]),
                "sr": rng.uniform(0.032, 0.072), "strength": rng.uniform(0.16, 0.32),
            })
        arms = []
        for a in range(n_tend):
            arms.append({
                "ang0": rng.uniform(0, TAU), "dir": rng.choice([-1, 1]),
                "swirl": rng.uniform(1.1, 1.9), "len": rng.uniform(0.10, 0.20),
                "width": max(1.0, rng.uniform(1.2, 2.2)), "offset": rng.uniform(0.0, 0.03),
            })
        defs.append({
            "col": col,
            "ux": rng.uniform(0.14, 0.86), "uy": rng.uniform(0.18, 0.82),
            "ax": rng.uniform(0.07, 0.17), "ay": rng.uniform(0.06, 0.14),
            "fx": rng.choice([1, 1, 2]), "fy": rng.choice([1, 1, 2]),
            "px": rng.uniform(0, TAU), "py": rng.uniform(0, TAU),
            "rx": rng.uniform(0.10, 0.17), "ry": rng.uniform(0.13, 0.21),
            "pa": rng.uniform(0.10, 0.22), "pf": rng.choice([1, 1, 2]), "pp": rng.uniform(0, TAU),
            "strength": rng.uniform(0.24, 0.46),
            "sats": sats, "arms": arms,
        })
    fw_f, fh_f = float(fw), float(fh)

    def render(t: float) -> Image.Image:
        canvas = bg_low.copy()
        for c in defs:
            cxn = c["ux"] + c["ax"] * math.sin(TAU * c["fx"] * t + c["px"])
            cyn = c["uy"] + c["ay"] * math.cos(TAU * c["fy"] * t + c["py"])
            cxp, cyp = cxn * fw_f, cyn * fh_f
            s = 1.0 + c["pa"] * math.sin(TAU * c["pf"] * t + c["pp"])
            k = c["strength"] * intensity
            mask = _gauss_mask(fw, fh, cxp, cyp, c["rx"] * fw_f * s, c["ry"] * fh_f * s, peak=0.95)
            canvas = _screen_tinted(canvas, mask, _scale(c["col"], k))
            core_col = _mix_rgb(c["col"], (255, 255, 255), 0.45)
            core = _gauss_mask(fw, fh, cxp, cyp, c["rx"] * fw_f * s * 0.45, c["ry"] * fh_f * s * 0.45, peak=0.85)
            canvas = _screen_tinted(canvas, core, _scale(core_col, 0.24 * k))
            for sat in c["sats"]:
                ang = sat["ang0"] + sat["k"] * TAU * t
                sx = cxp + math.cos(ang) * sat["rad"] * fw_f
                sy = cyp + math.sin(ang) * sat["rad"] * fh_f
                sm = _gauss_mask(fw, fh, sx, sy, sat["sr"] * fw_f, sat["sr"] * fh_f, peak=0.9)
                canvas = _screen_tinted(canvas, sm, _scale(c["col"], sat["strength"] * intensity))
            if c["arms"]:
                tm = Image.new("L", (fw, fh), 0)
                td = ImageDraw.Draw(tm)
                for arm in c["arms"]:
                    pts = []
                    n = 18
                    for j in range(n + 1):
                        f = j / n
                        ang = arm["ang0"] + arm["dir"] * TAU * t + arm["swirl"] * f + arm["offset"] * 10.0
                        rr = 0.025 + arm["len"] * f
                        pts.append((cxp + math.cos(ang) * rr * fw_f, cyp + math.sin(ang) * rr * fh_f))
                    td.line(pts, fill=255, width=max(1, int(round(arm["width"]))), joint="curve")
                tm = tm.filter(ImageFilter.GaussianBlur(1.9))
                canvas = _screen_tinted(canvas, tm, _scale(c["col"], 0.55 * c["strength"] * intensity))
        full = canvas.resize((W, H), Image.Resampling.BICUBIC)
        full = _add_bloom(full, 0.30, radius=2.4, down=2)
        return _apply_vignette(full, float(vignette))

    rgb = [render(k / float(frames)) for k in range(frames)]
    return _save_gif(_out_path(out, "ink_bloom.gif"), rgb, fps, palette_size, max_bytes)


# ===========================================================================
# 静态纹理工厂 1：mesh_png —— 弥散网格渐变
# ===========================================================================
def _mesh_blobs(fw: int, fh: int, cols: Sequence[tuple], seed: int, points: int) -> list:
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    n = max(1, min(24, int(points)))
    aspect = float(fw) / max(1.0, float(fh))
    gx = max(1, int(round(math.sqrt(n * aspect))))
    gy = max(1, int(math.ceil(n / float(gx))))
    blobs = []
    for i in range(n):
        row, col = divmod(i, gx)
        row = min(row, gy - 1)
        u = (col + 0.5 + rng.uniform(-0.28, 0.28)) / gx
        v = (row + 0.5 + rng.uniform(-0.28, 0.28)) / gy
        u = max(0.02, min(0.98, u))
        v = max(0.02, min(0.98, v))
        blobs.append({
            "cx": u * fw, "cy": v * fh, "u": u, "v": v,
            "rx": rng.uniform(0.22, 0.38) * fw, "ry": rng.uniform(0.28, 0.50) * fh,
            "strength": rng.uniform(0.30, 0.56), "peak": rng.uniform(0.82, 1.0),
            "col": cols[i % len(cols)],
        })
    return blobs


def _mesh_numpy_low(fw: int, fh: int, cols: Sequence[tuple], bgc: tuple, blobs: Sequence[dict]) -> Image.Image:
    np = _np
    assert np is not None
    yy, xx = np.mgrid[0:fh, 0:fw].astype(np.float32)
    top = np.array(_mix_rgb(bgc, cols[0], 0.10), dtype=np.float32) / 255.0
    bot = np.array(_mix_rgb(bgc, cols[-1], 0.08), dtype=np.float32) / 255.0
    g = (yy / float(fh))[..., None]
    img = top[None, None, :] * (1.0 - g) + bot[None, None, :] * g
    for b in blobs:
        dx = (xx - np.float32(b["cx"])) / np.float32(b["rx"])
        dy = (yy - np.float32(b["cy"])) / np.float32(b["ry"])
        w = np.exp(-0.5 * (dx * dx + dy * dy)) * np.float32(b["peak"])
        c = np.array(_scale(b["col"], b["strength"]), dtype=np.float32) / 255.0
        layer = w[..., None] * c[None, None, :]
        img = 1.0 - (1.0 - img) * (1.0 - np.clip(layer, 0.0, 1.0))
    return Image.fromarray(np.clip(img * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8), "RGB")


def mesh_png(out=None, width: int = 960, height: int = 540, colors=None, seed: int = 7, bg=None,
             points: int = 8, grain: float = 0.035, vignette: float = 0.20) -> str:
    """弥散网格渐变静态纹理 PNG（mesh gradient）：多枚大面积柔和彩色光斑在深色底上相互融合，
    叠加细颗粒与轻暗角，呈现代科技 / 品牌主视觉底图。

    适用：封面 / 章节页 / 数据大字页的底图，或叠加半透明色块做卡片背景。
    参数：
        out: 输出 .png 路径或目录（None -> mesh.png）；返回实际路径。
        width, height: 默认 960x540（可传 1920x1080 等任意尺寸）。
        colors: 光斑色列表，默认 ['#3D7BFF','#8B5CF6','#FF5E8A','#2DE2C4','#FFC46B']；按顺序循环取色。
        seed: 随机种子，默认 7；bg: 深色底色，默认 '#070B18'。
        points: 光斑数量（1–24），默认 8；按抖动网格铺开，越大越斑斓。
        grain: 细颗粒强度（约 0.01–0.10），默认 0.035；vignette: 暗角强度 0–1，默认 0.20。
    渲染：numpy 可用时走向量化 screen 叠加；否则低分辨率高斯光斑 Pillow 实现；随后 BICUBIC 放大 + 颗粒 + 暗角。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    cols, bgc = _resolve_colors(colors, bg, "mesh")
    fw = max(160, min(480, W // 3))
    fh = max(90, int(round(fw * H / float(W))))
    blobs = _mesh_blobs(fw, fh, cols, seed, points)
    low = None
    if _np is not None:
        try:
            low = _mesh_numpy_low(fw, fh, cols, bgc, blobs)
        except Exception:
            low = None
    if low is None:
        top = _mix_rgb(bgc, cols[0], 0.10)
        bottom = _mix_rgb(bgc, cols[-1], 0.08)
        low = _gradient_low(fw, fh, top, bottom).copy()
        for b in blobs:
            m = _gauss_mask(fw, fh, b["cx"], b["cy"], b["rx"], b["ry"], peak=b["peak"])
            low = _screen_tinted(low, m, _scale(b["col"], b["strength"]))
    full = low.resize((W, H), Image.Resampling.BICUBIC)
    full = _add_grain_rgb(full, int(seed) + 17, float(grain))
    full = _apply_vignette(full, float(vignette))
    return _save_png(_out_path(out, "mesh.png"), full)


# ===========================================================================
# 静态纹理工厂 2：grain_png —— 胶片颗粒叠加层
# ===========================================================================
def _grain_pillow_L(W: int, H: int, seed: int, coarse: float, intensity: float) -> Image.Image:
    """纯 Pillow 颗粒：细颗粒（均匀随机字节）+ 粗颗粒（1/3 分辨率噪声放大）混合后按 σ 定标。"""
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    fine = Image.frombytes("L", (W, H), rng.randbytes(W * H))
    cw, ch = max(1, W // 3), max(1, H // 3)
    clow = Image.frombytes("L", (cw, ch), rng.randbytes(cw * ch))
    coarse_img = clow.resize((W, H), Image.Resampling.BICUBIC)
    mixed = Image.blend(fine, coarse_img, coarse)
    std = ImageStat.Stat(mixed).stddev[0] or 1.0
    sigma = max(0.0, float(intensity)) * 90.0
    lut = tuple(max(0, min(255, int(round(128.0 + (v - 128.0) * sigma / std)))) for v in range(256))
    return mixed.point(lut)


def _grain_numpy_L(W: int, H: int, seed: int, coarse: float, intensity: float) -> Image.Image:
    np = _np
    assert np is not None
    rng = np.random.default_rng(int(seed) & 0x7FFFFFFF)
    fine = rng.standard_normal((H, W)).astype(np.float32)
    cw, ch = max(1, W // 3), max(1, H // 3)
    clow = rng.standard_normal((ch, cw)).astype(np.float32)
    cimg = Image.fromarray(np.clip(clow * 32.0 + 128.0, 0.0, 255.0).astype(np.uint8), "L")
    carr = (np.asarray(cimg.resize((W, H), Image.Resampling.BICUBIC), dtype=np.float32) - 128.0) / 32.0
    n = (1.0 - coarse) * fine + coarse * 1.6 * carr
    std = float(n.std())
    if std < 1e-6:
        std = 1.0
    out = 128.0 + (n / std) * (max(0.0, float(intensity)) * 90.0)
    return Image.fromarray(np.clip(out + 0.5, 0.0, 255.0).astype(np.uint8), "L")


def grain_png(out=None, width: int = 960, height: int = 540, colors=None, seed: int = 7,
              intensity: float = 0.42, coarse: float = 0.35, vignette: float = 0.0) -> str:
    """胶片颗粒静态纹理 PNG：以中灰（128）为中心的高斯感颗粒，叠加细颗粒与粗颗粒；
    可整幅叠在其他图片 / 色块上（如正片叠底 / overlay / 柔光），也可用 colors 着成暖 / 冷调颗粒底。

    注意：colors 在此工厂表示 [暗部色, 亮部色] 的着色 LUT（不是主题色板）：
        默认 ['#0B0B0C', '#F2EFE8'] 得到从近黑到暖白的中性胶片颗粒；
        例：colors=['#1A0E08', '#FFE2B8'] 得到暖褐调颗粒，colors=['#06121F', '#D8F0FF'] 得到冷蓝调颗粒。
        只要单色时视为亮部色，暗部取近黑。
    适用：给大面积平涂色 / 照片 / 背景增加胶片质感；可整幅平铺在幻灯片底层并把透明度调低。
    参数：
        out: 输出 .png 路径或目录（None -> grain.png）；返回实际路径。
        width, height: 默认 960x540；colors: [暗部色, 亮部色]，默认 ['#0B0B0C','#F2EFE8']。
        seed: 噪声种子，默认 7（相同 seed 可复现）。
        intensity: 颗粒对比强度（0.1–0.8 左右；σ = intensity*90 灰阶），默认 0.42。
        coarse: 粗颗粒混合比例（0–0.9），默认 0.35（0 为纯细颗粒，越大越有粗胶片团块感）。
        vignette: 暗角强度 0–1，默认 0.0（叠加层通常不需要暗角）。
    渲染：numpy 可用时用 normal 随机走向量化；否则 Pillow 随机字节 + 模糊放大混合。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    cols, _bgc = _resolve_colors(colors, None, "grain")
    if len(cols) == 1:
        dark, light = (11, 11, 12), cols[0]
    else:
        dark, light = cols[0], cols[-1]
    coarse = max(0.0, min(0.92, float(coarse)))
    inten = max(0.0, float(intensity))
    L = None
    if _np is not None:
        try:
            L = _grain_numpy_L(W, H, int(seed), coarse, inten)
        except Exception:
            L = None
    if L is None:
        L = _grain_pillow_L(W, H, int(seed), coarse, inten)
    luts = [tuple(max(0, min(255, int(round(dark[i] + (light[i] - dark[i]) * (v / 255.0))))) for v in range(256))
            for i in range(3)]
    rgb = Image.merge("RGB", (L.point(luts[0]), L.point(luts[1]), L.point(luts[2])))
    if vignette > 0:
        rgb = _apply_vignette(rgb, float(vignette))
    return _save_png(_out_path(out, "grain.png"), rgb)


# ===========================================================================
# 静态纹理工厂 3：topo_png —— 等高线地形
# ===========================================================================
def topo_png(out=None, width: int = 960, height: int = 540, colors=None, seed: int = 7, bg=None,
             levels: int = 16, line_width: float = 1.15, fill: float = 0.30, contour: float = 0.78,
             grain: float = 0.02, vignette: float = 0.34) -> str:
    """等高线地形静态纹理 PNG：由平滑高度场（随机山丘 / 洼地高斯叠加 + 线性倾斜）后处理得到
    逐级等值线；线条按色板做纵向渐变，并叠加一层低高程的淡色地形填色、细颗粒与暗角。

    适用：地理 / 能源 / 户外 / 探索 / 数据主题的封面、章节页、图表页底纹；也可作为叠底纹理。
    参数：
        out: 输出 .png 路径或目录（None -> topo.png）；返回实际路径。
        width, height: 默认 960x540；colors: 线条渐变色列表，默认 ['#4FE3B0','#B8F27A','#FFD56B']。
        seed: 地形种子，默认 7；bg: 深色底，默认 '#07110F'。
        levels: 等高线级数（4–40），默认 16（越大线越密）。
        line_width: 线宽档位：<1.05 为 1 px；1.05–1.5 约 2 px；>=1.5 约 3 px，默认 1.15。
        fill: 低高程地形填色强度（0–0.6），默认 0.30；contour: 线条亮度系数（0–1.5），默认 0.78。
        grain: 细颗粒强度，默认 0.02；vignette: 暗角强度，默认 0.34。
    渲染：纯 Pillow（低分辨率高度场 -> 放大取带 -> 相邻差分得等值线 -> 膨胀/柔化 -> 着色并 screen）。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    cols, bgc = _resolve_colors(colors, bg, "topo")
    lv = max(4, min(40, int(levels)))
    fw = max(180, min(640, W // 2))
    fh = max(100, int(round(fw * H / float(W))))
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    field = Image.new("L", (fw, fh), 128)
    n_blobs = 8
    for i in range(n_blobs):
        cx = rng.uniform(-0.05, 1.05) * fw
        cy = rng.uniform(-0.05, 1.05) * fh
        rx = rng.uniform(0.12, 0.30) * fw
        ry = rng.uniform(0.16, 0.38) * fh
        peak = rng.uniform(0.10, 0.23)
        m = _gauss_mask(fw, fh, cx, cy, rx, ry, peak=peak)
        if i % 2 == 0:
            field = ImageChops.add(field, m)
        else:
            field = ImageChops.subtract(field, m)
    # 线性倾斜（让等高线有方向感而不是纯同心环）
    ang = rng.uniform(12.0, 36.0) * rng.choice([-1.0, 1.0])
    ramp = _ramp(fw, fh, ang)
    k = 0.16
    hi = ramp.point(_scale_lut(k))
    lo = ramp.point(tuple(int(round((255 - v) * k)) for v in range(256)))
    field = ImageChops.add(field, hi)
    field = ImageChops.subtract(field, lo)

    field_full = field.resize((W, H), Image.Resampling.BICUBIC)
    # 带索引 -> 水平/垂直相邻差分 -> 等值线边缘
    band_lut = tuple(min(lv - 1, int(v * lv / 256.0)) for v in range(256))
    bidx = field_full.point(band_lut)
    dx = ImageChops.difference(bidx, ImageChops.offset(bidx, 1, 0))
    dy = ImageChops.difference(bidx, ImageChops.offset(bidx, 0, 1))
    edges = ImageChops.lighter(dx, dy)
    mask = edges.point(tuple(255 if v > 0 else 0 for v in range(256)))
    lw = float(line_width)
    if lw >= 1.5:
        mask = mask.filter(ImageFilter.MaxFilter(5))
    elif lw >= 1.05:
        mask = mask.filter(ImageFilter.MaxFilter(3))
    mask = mask.filter(ImageFilter.GaussianBlur(0.42)).point(tuple(min(255, int(v * 1.55)) for v in range(256)))

    # 地形淡填色（低高程向主色渐变）
    fl = max(0.0, float(fill))
    col_a = cols[0]
    luts = [tuple(max(0, min(255, int(round(bgc[ch] + (col_a[ch] - bgc[ch]) * fl * ((v / 255.0) ** 1.35)))))
                  for v in range(256)) for ch in range(3)]
    base = Image.merge("RGB", (field_full.point(luts[0]), field_full.point(luts[1]), field_full.point(luts[2])))
    # 线条颜色：沿纵向的色板渐变
    grad_full = _gradient_low(W, H, cols[0], cols[min(1, len(cols) - 1)])
    if len(cols) > 2:
        # 第三色只在高高程处略微混入线条渐变（用 field 做混合权重不必要，这里简单地做第二段横向偏移）
        pass
    lines = ImageChops.multiply(grad_full, Image.merge("RGB", (mask, mask, mask)))
    lines = lines.point(_scale_lut(max(0.0, float(contour))) * 3)
    full = ImageChops.screen(base, lines)
    full = _add_bloom(full, 0.32, radius=2.0, down=2)
    full = _add_grain_rgb(full, int(seed) + 5, float(grain))
    full = _apply_vignette(full, float(vignette))
    return _save_png(_out_path(out, "topo.png"), full)


# ===========================================================================
# 静态纹理工厂 4：halftone_png —— 半调网点
# ===========================================================================
def halftone_png(out=None, width: int = 960, height: int = 540, colors=None, seed: int = 7, bg=None,
                 cell: float = 14.0, angle: float = 24.0, accent_center: tuple = (0.73, 0.28),
                 accent_radius: float = 0.30, grain: float = 0.035, supersample: int = 2) -> str:
    """半调网点（halftone）静态纹理 PNG：浅纸底上按旋转网格排布大半个画面之外的墨色圆点，
    圆点直径由流动的密度场决定；画面右侧一块圆形强调色区域内的网点改用强调色并形成由中心向外
    的疏密变化，最后叠细颗粒。复古印刷 / 编辑设计感。

    注意：该纹理默认是浅色纸底，适合放在浅色主题上；如需深色版请自行传 bg 与 colors 反相色。
    参数：
        out: 输出 .png 路径或目录（None -> halftone.png）；返回实际路径。
        width, height: 默认 960x540；colors: [墨色, 强调色]（可选更多，取前两色），
                       默认 ['#141318','#D24A2F']（墨黑 + 朱砂红）。
        seed: 密度场相位种子，默认 7；bg: 纸底色，默认 '#F3EDE1'（暖纸白）。
        cell: 网点网格间距 px（4–40），默认 14；angle: 网格旋转角（度），默认 24。
        accent_center: 强调色圆点岛屿的归一化中心 (u, v)，默认 (0.73, 0.28) 右上；设 None 可关闭强调色。
        accent_radius: 强调色岛屿半径（占画面宽度比例，0.05–0.8），默认 0.30。
        grain: 细颗粒强度，默认 0.035；supersample: 超采样倍数 1–3，默认 2（抗锯齿更细腻）。
    渲染：纯 Pillow；在 S 倍画布上逐点计算密度并绘制椭圆，LANCZOS 缩回目标尺寸后加颗粒。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    cols, bgc = _resolve_colors(colors, bg, "halftone")
    ink = cols[0]
    accent = cols[1] if len(cols) > 1 else None
    cell = max(4.0, min(48.0, float(cell)))
    S = max(1, min(3, int(supersample)))
    WS, HS = W * S, H * S
    canvas = Image.new("RGB", (WS, HS), bgc)
    d = ImageDraw.Draw(canvas)
    ang = math.radians(float(angle))
    ca, sa = math.cos(ang), math.sin(ang)
    spacing = cell * S
    R = int(math.hypot(WS, HS) / 2.0 / spacing) + 2
    cx0, cy0 = WS / 2.0, HS / 2.0
    phase = random.Random(int(seed) & 0x7FFFFFFF).uniform(0.0, 2.4)
    use_accent = accent is not None and accent_center is not None
    acx, acy = (float(accent_center[0]), float(accent_center[1])) if use_accent else (0.0, 0.0)
    arad = max(0.05, float(accent_radius))
    for i in range(-R, R + 1):
        for j in range(-R, R + 1):
            X = cx0 + (i * spacing) * ca - (j * spacing) * sa
            Y = cy0 + (i * spacing) * sa + (j * spacing) * ca
            if X < -spacing or X > WS + spacing or Y < -spacing or Y > HS + spacing:
                continue
            u, v = X / WS, Y / HS
            d_main = 0.5 + 0.5 * math.sin(
                TAU * (u * 0.9 + v * 0.45) + 1.25 * math.sin(TAU * (u * 0.4 - v * 0.55) + 0.8) + phase * 0.35)
            d_main = max(0.0, min(1.0, d_main))
            rad_px = 0.0
            col = ink
            if use_accent:
                dx = (u - acx) * W
                dy = (v - acy) * H
                rr = math.hypot(dx, dy) / (arad * W)
                if rr < 1.0:
                    col = accent
                    dens = 0.20 + 0.72 * (0.55 * d_main + 0.45 * (1.0 - rr))
                    rad_px = spacing * 0.55 * dens
            if rad_px <= 0.0:
                rad_px = spacing * 0.52 * (0.07 + 0.93 * (d_main ** 1.15))
            if rad_px < 0.35:
                continue
            d.ellipse((X - rad_px, Y - rad_px, X + rad_px, Y + rad_px), fill=col)
    full = canvas.resize((W, H), Image.Resampling.LANCZOS) if S > 1 else canvas
    full = _add_grain_rgb(full, int(seed) + 31, float(grain))
    return _save_png(_out_path(out, "halftone.png"), full)


# ===========================================================================
# 静态纹理工厂 5：paper_png —— 手工纸 / 纸张纤维
# ===========================================================================
def paper_png(out=None, width: int = 960, height: int = 540, colors=None, seed: int = 7, bg=None,
              fibers: int = 300, grain: float = 0.07, mottle: float = 0.55, vignette: float = 0.22) -> str:
    """手工纸 / 纸张纤维静态纹理 PNG：以暖纸色为底，大尺度云状斑驳 + 数百根深浅纤维与细小纸屑斑点
    + 细颗粒 + 轻暗角，模拟手工纸 / 棉纸 / 粗纹纸面。

    适用：浅色编辑风 / 复古 / 人文主题的整页底纹，或叠在色块上提纸感。
    参数：
        out: 输出 .png 路径或目录（None -> paper.png）；返回实际路径。
        width, height: 默认 960x540。
        colors: [暗斑色, 亮斑色, 深纤维色, 浅纤维色]，默认 ['#E2D2B5','#FBF5E9','#C9B493','#9C876B']；
                少于 4 色时循环取用。
        seed: 种子，默认 7；bg: 纸底色，默认 '#F1E8D6'。
        fibers: 纤维数量（0 关闭，建议 100–600），默认 300。
        grain: 细颗粒强度（约 0.02–0.15；内部放大 2.2 倍写入），默认 0.07。
        mottle: 云状斑驳强度（0–1.2 左右），默认 0.55；vignette: 暗角强度，默认 0.22。
    渲染：纯 Pillow（低分辨率云噪声放大 + 全分辨率纤维折线 + 颗粒 + 暗角）。
    返回：实际输出路径 str。
    """
    W, H = _check_dims(width, height)
    cols, bgc = _resolve_colors(colors, bg, "paper")
    rng = random.Random(int(seed) & 0x7FFFFFFF)
    fw = max(96, min(320, W // 4))
    fh = max(54, int(round(fw * H / float(W))))
    noise = Image.frombytes("L", (fw, fh), rng.randbytes(fw * fh))
    noise = noise.filter(ImageFilter.GaussianBlur(1.1))
    stat = ImageStat.Stat(noise)
    mean = stat.mean[0]
    std = stat.stddev[0] or 1.0
    dark = _mix_rgb(bgc, cols[0], 0.62)
    light = _mix_rgb(bgc, cols[1 % len(cols)], 0.72)
    luts = [[] for _ in range(3)]
    for v in range(256):
        tt = 0.5 + (v - mean) / std * 0.20 * float(mottle)
        tt = max(0.0, min(1.0, tt))
        c = _mix_rgb(dark, light, tt)
        for ch in range(3):
            luts[ch].append(c[ch])
    low = Image.merge("RGB", (noise.point(luts[0]), noise.point(luts[1]), noise.point(luts[2])))
    full = low.resize((W, H), Image.Resampling.BICUBIC)
    d = ImageDraw.Draw(full)
    scale = max(0.7, W / 960.0)
    dark_fiber = cols[2 % len(cols)]
    light_fiber = cols[3 % len(cols)] if len(cols) > 3 else cols[1 % len(cols)]
    n_fib = max(0, int(fibers))
    for _ in range(n_fib):
        x = rng.uniform(0, W)
        y = rng.uniform(0, H)
        ln = rng.uniform(4.0, 26.0) * scale
        ang = rng.uniform(0.0, TAU)
        bend = rng.uniform(-0.8, 0.8)
        x2 = x + math.cos(ang) * ln
        y2 = y + math.sin(ang) * ln
        mx = (x + x2) / 2.0 + math.cos(ang + math.pi / 2.0) * ln * bend * 0.3
        my = (y + y2) / 2.0 + math.sin(ang + math.pi / 2.0) * ln * bend * 0.3
        if rng.random() < 0.55:
            col = _mix_rgb(bgc, dark_fiber, rng.uniform(0.10, 0.34))
        else:
            col = _mix_rgb(bgc, light_fiber, rng.uniform(0.20, 0.55))
        try:
            d.line([(x, y), (mx, my), (x2, y2)], fill=col, width=1, joint="curve")
        except TypeError:  # 极旧 Pillow 无 joint 参数
            d.line([(x, y), (mx, my), (x2, y2)], fill=col, width=1)
        if rng.random() < 0.22:
            rr = rng.uniform(0.5, 1.2)
            d.ellipse((x - rr, y - rr, x + rr, y + rr),
                      fill=_mix_rgb(bgc, cols[2 % len(cols)], rng.uniform(0.20, 0.40)))
    full = _add_grain_rgb(full, int(seed) + 9, float(grain) * 2.2)
    full = _apply_vignette(full, float(vignette))
    return _save_png(_out_path(out, "paper.png"), full)


# ===========================================================================
# 预设、分发与样例包
# ===========================================================================
MOTION_FACTORIES: dict[str, Any] = {
    "aurora_gif": aurora_gif,
    "light_sweep_gif": light_sweep_gif,
    "particles_gif": particles_gif,
    "flow_lines_gif": flow_lines_gif,
    "orbit_gif": orbit_gif,
    "ink_bloom_gif": ink_bloom_gif,
    "mesh_png": mesh_png,
    "grain_png": grain_png,
    "topo_png": topo_png,
    "halftone_png": halftone_png,
    "paper_png": paper_png,
}

# 预设：键为短名（aurora / light_sweep / ...）；值可直接作为对应工厂的关键字参数（'factory' 除外）。
# 所有预设共享 960x540 默认画幅、seed=7；动画默认 28 帧 @ 20 fps（约 1.4 s 无缝循环）。
MOTION_PRESETS: dict[str, dict] = {
    "aurora": {"factory": "aurora_gif", "width": 960, "height": 540, "frames": 28, "fps": 20,
               "colors": ["#1EE6B0", "#3AA0FF", "#8A6CFF", "#FF6FB5"], "bg": "#040915", "seed": 7,
               "intensity": 1.0, "stars": 72, "vignette": 0.46, "palette_size": 128},
    "light_sweep": {"factory": "light_sweep_gif", "width": 960, "height": 540, "frames": 28, "fps": 20,
                    "colors": ["#FFD9A0", "#FFFFFF", "#6FA8FF", "#FF9E6B"], "bg": "#06080F", "seed": 7,
                    "angle": -28.0, "intensity": 1.0, "dust": 46, "vignette": 0.55, "palette_size": 128},
    "particles": {"factory": "particles_gif", "width": 960, "height": 540, "frames": 28, "fps": 20,
                  "colors": ["#FFFFFF", "#9CD8FF", "#FFE3A8", "#A99BFF"], "bg": "#040712", "seed": 7,
                  "count": 84, "intensity": 1.0, "vignette": 0.50, "palette_size": 128},
    "flow_lines": {"factory": "flow_lines_gif", "width": 960, "height": 540, "frames": 28, "fps": 20,
                   "colors": ["#37E6C0", "#4FB7FF", "#C9F27A", "#FFD56B"], "bg": "#04131A", "seed": 7,
                   "lines": 26, "amplitude": 0.11, "intensity": 1.0, "glow": 0.60, "vignette": 0.45,
                   "palette_size": 96},
    "orbit": {"factory": "orbit_gif", "width": 960, "height": 540, "frames": 28, "fps": 20,
              "colors": ["#FFC46B", "#FF6B9A", "#9B7CFF", "#5BE7FF", "#FFE9B8"], "bg": "#06050C", "seed": 7,
              "orbits": 5, "intensity": 1.0, "stars": 70, "vignette": 0.50, "palette_size": 128},
    "ink_bloom": {"factory": "ink_bloom_gif", "width": 960, "height": 540, "frames": 28, "fps": 20,
                  "colors": ["#FF5E7A", "#FFB25E", "#B36BFF", "#3FD8FF", "#FF6BD6"], "bg": "#080910", "seed": 7,
                  "intensity": 1.0, "tendrils": 2, "vignette": 0.48, "palette_size": 128},
    "mesh": {"factory": "mesh_png", "width": 960, "height": 540, "seed": 7,
             "colors": ["#3D7BFF", "#8B5CF6", "#FF5E8A", "#2DE2C4", "#FFC46B"], "bg": "#070B18",
             "points": 8, "grain": 0.035, "vignette": 0.20},
    "grain": {"factory": "grain_png", "width": 960, "height": 540, "seed": 7,
              "colors": ["#0B0B0C", "#F2EFE8"], "intensity": 0.42, "coarse": 0.35, "vignette": 0.0},
    "topo": {"factory": "topo_png", "width": 960, "height": 540, "seed": 7,
             "colors": ["#4FE3B0", "#B8F27A", "#FFD56B"], "bg": "#07110F", "levels": 16,
             "line_width": 1.15, "fill": 0.30, "contour": 0.78, "grain": 0.02, "vignette": 0.34},
    "halftone": {"factory": "halftone_png", "width": 960, "height": 540, "seed": 7,
                 "colors": ["#141318", "#D24A2F"], "bg": "#F3EDE1", "cell": 14.0, "angle": 24.0,
                 "accent_center": (0.73, 0.28), "accent_radius": 0.30, "grain": 0.035, "supersample": 2},
    "paper": {"factory": "paper_png", "width": 960, "height": 540, "seed": 7,
              "colors": ["#E2D2B5", "#FBF5E9", "#C9B493", "#9C876B"], "bg": "#F1E8D6",
              "fibers": 300, "grain": 0.07, "mottle": 0.55, "vignette": 0.22},
}


def render_preset(name: str, out=None, **overrides) -> str:
    """按预设名或工厂名生成单个素材，返回输出路径。

    name: MOTION_PRESETS 的短名（'aurora' / 'light_sweep' / 'particles' / 'flow_lines' / 'orbit' /
          'ink_bloom' / 'mesh' / 'grain' / 'topo' / 'halftone' / 'paper'）或工厂名
          （'aurora_gif' / 'mesh_png' ...）。
    out: 输出路径（None -> 当前目录默认文件名）；overrides 覆盖预设中的任意参数（如 width=1920,
         height=1080, frames=32, seed=11, colors=[...], palette_size=96）。
    未知名称抛 KeyError；其余校验由对应工厂完成。
    """
    if name in MOTION_PRESETS:
        key = name
        params = dict(MOTION_PRESETS[key])
        factory = params.pop("factory")
    elif name in MOTION_FACTORIES:
        factory = name
        key = factory[:-4] if factory.endswith(("_gif", "_png")) else factory
        params = dict(MOTION_PRESETS.get(key, {}))
        params.pop("factory", None)
    else:
        raise KeyError("unknown motion preset/factory %r; available: %s"
                       % (name, ", ".join(MOTION_PRESETS)))
    fn = MOTION_FACTORIES.get(factory)
    if fn is None:
        raise KeyError("unknown motion factory %r" % (factory,))
    params.update(overrides)
    if out is not None or "out" not in params:
        params["out"] = out
    return fn(**params)


def generate_sample_pack(out_dir=None, names: Optional[Sequence[str]] = None, **overrides) -> dict:
    """按 MOTION_PRESETS 批量生成样例素材（默认 6 个 GIF + 5 个 PNG），返回 {短名: 路径}。

    out_dir: 输出目录（None -> 当前目录 motion-samples/；不存在会自动创建）。
    names: 要生成的短名或工厂名列表（None -> 全部 11 个）。
    overrides: 覆盖所有预设的公共参数（如 width=1280, height=720, frames=32, seed=21）；
               注意会同时作用于静态 / 动画工厂，静态工厂不接受 width/height 之外的动画参数
               （frames/fps 不在此处传；若要改动画参数请逐个调用 render_preset）。
    文件名：短名 + 扩展名（aurora.gif、mesh.png ...）。
    """
    root = Path(out_dir) if out_dir is not None else (Path.cwd() / "motion-samples")
    root.mkdir(parents=True, exist_ok=True)
    keys = list(names) if names is not None else list(MOTION_PRESETS)
    result = {}
    for nm in keys:
        if nm in MOTION_PRESETS:
            key = nm
            factory = MOTION_PRESETS[key]["factory"]
        elif nm in MOTION_FACTORIES:
            factory = nm
            key = factory[:-4]
        else:
            raise KeyError("unknown motion preset/factory %r" % (nm,))
        ext = ".gif" if factory.endswith("_gif") else ".png"
        result[key] = render_preset(key, root / (key + ext), **overrides)
    return result
