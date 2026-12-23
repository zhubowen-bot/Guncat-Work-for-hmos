# -*- coding: utf-8 -*-
"""tests/office-studio/test_motion.py — motion.py 的回归测试与样例生成器。

运行（主机，无需 numpy）：
    PYTHONPATH="<worktree>/tooling/python/local-pkgs;<pyhost>" python3 tests/office-studio/test_motion.py -v

测试覆盖：
  1. MOTION_PRESETS / 工厂目录完整（6 GIF + 5 PNG）；
  2. 每个 GIF 工厂的尺寸 / 帧数 / fps 量化帧延时 / loop=0 / 多帧确有变化 / 无缝循环（末帧→首帧差
     不明显大于相邻帧差）/ 自定义 colors、seed、宽度高度、帧数、fps；
  3. 每个 PNG 工厂的尺寸 / 模式 / 非纯色 / 可复现（同 seed 同像素）/ 不同 seed 有变化；
  4. 输出路径语义（文件 / 目录 / 无后缀新目录 / None 当前目录 / 自动建父目录）；
  5. render_preset / generate_sample_pack 分发、覆盖参数、未知名称报错；
  6. 强制关闭 numpy（_np=None）时所有用到 numpy 的工厂仍回退到纯 Pillow 并产出合法文件；
  7. 非法参数（fps<=0、frames 过少、尺寸过小、非法颜色）抛 ValueError；
  8. 默认 960x540 / 28 帧 / 20 fps 的全套 11 个样例生成到 .tmp/office-v4-artifacts/ppt/motion/，
     断言 GIF 大小 <= 3 MB，并输出每个样品的路径 / 大小 / 帧数 / 耗时。
"""
from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL_PKGS = ROOT / "tooling" / "python" / "local-pkgs"
if str(LOCAL_PKGS) not in sys.path:
    sys.path.insert(0, str(LOCAL_PKGS))

from PIL import Image, ImageChops, ImageStat  # noqa: E402

from guncat_office import motion  # noqa: E402
from guncat_office.motion import (  # noqa: E402
    MOTION_FACTORIES, MOTION_PRESETS, aurora_gif, flow_lines_gif, generate_sample_pack,
    grain_png, halftone_png, ink_bloom_gif, light_sweep_gif, mesh_png, numpy_available,
    orbit_gif, paper_png, particles_gif, render_preset, topo_png,
)

GIF_FACTORIES = {
    "aurora": aurora_gif, "light_sweep": light_sweep_gif, "particles": particles_gif,
    "flow_lines": flow_lines_gif, "orbit": orbit_gif, "ink_bloom": ink_bloom_gif,
}
PNG_FACTORIES = {
    "mesh": mesh_png, "grain": grain_png, "topo": topo_png,
    "halftone": halftone_png, "paper": paper_png,
}
ARTIFACT_DIR = Path(os.environ.get("GUNCAT_MOTION_ARTIFACTS", str(ROOT / ".tmp" / "office-v4-artifacts" / "ppt" / "motion")))
SCRATCH_DIR = ARTIFACT_DIR / "_test_work"


_TEMP_SEQ = [0]


@contextlib.contextmanager
def _temp_dir():
    """在工作树 .tmp 下的测试临时目录。

    注意：不使用 tempfile.mkdtemp / 系统 Temp —— 宿主沙箱对 mkdtemp(0o700) 与系统 Temp
    的读写可能拒绝；改用普通 mkdir 的确定性子目录，并尽量清理。
    """
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    _TEMP_SEQ[0] += 1
    d = SCRATCH_DIR / ("t-%d-%d" % (os.getpid(), _TEMP_SEQ[0]))
    d.mkdir(parents=True, exist_ok=True)
    try:
        yield d
    finally:
        shutil.rmtree(str(d), ignore_errors=True)

SMALL_ANIMATED = dict(width=320, height=180, frames=8, fps=12, seed=3,
                      colors=["#FF3366", "#33CCFF", "#FFCC33"], palette_size=64, max_bytes=0)
SMALL_STATIC = dict(width=320, height=180, seed=5, colors=["#FF3366", "#22CCAA", "#FFCC33"])


def _load_gif(path):
    """返回 (n_frames, size, info, [RGB frames])；用 Pillow 真实解码所有帧。"""
    with Image.open(path) as im:
        assert im.format == "GIF", "expected GIF, got %r" % (im.format,)
        n = getattr(im, "n_frames", 1)
        size = im.size
        frames = []
        for i in range(n):
            im.seek(i)
            frames.append(im.convert("RGB").copy())
        info = dict(im.info)
        return n, size, info, frames


def _mean_abs_diff(a, b, thumb=(160, 90)):
    aa = a.resize(thumb, Image.Resampling.BILINEAR)
    bb = b.resize(thumb, Image.Resampling.BILINEAR)
    st = ImageStat.Stat(ImageChops.difference(aa, bb))
    return sum(st.mean) / 3.0


def _frame_diffs(frames):
    ds = [_mean_abs_diff(frames[i], frames[i + 1]) for i in range(len(frames) - 1)]
    seam = _mean_abs_diff(frames[-1], frames[0])
    return ds, seam


def _assert_animated(test, path, frames, size, duration_ms=None, max_bytes=None, seam_factor=1.45, seam_slack=0.9):
    path = Path(path)
    test.assertTrue(path.is_file(), "missing output %s" % path)
    nbytes = path.stat().st_size
    test.assertGreater(nbytes, 1000, "GIF suspiciously small: %s (%d bytes)" % (path, nbytes))
    if max_bytes is not None:
        test.assertLessEqual(nbytes, max_bytes, "GIF exceeds budget: %s (%d > %d)" % (path, nbytes, max_bytes))
    n, got_size, info, rgb = _load_gif(path)
    test.assertEqual(n, frames, "%s: expected %d frames, got %d" % (path.name, frames, n))
    test.assertEqual(got_size, size, "%s: expected size %s, got %s" % (path.name, size, got_size))
    test.assertEqual(info.get("loop"), 0, "%s: loop should be 0 (infinite), got %r" % (path.name, info.get("loop")))
    if duration_ms is not None:
        test.assertEqual(info.get("duration"), duration_ms, "%s: frame duration %r != %r" % (path.name, info.get("duration"), duration_ms))
    # 每帧不是纯色，且帧间有真实运动
    for i, f in enumerate(rgb):
        st = ImageStat.Stat(f)
        test.assertGreater(max(st.stddev), 2.0, "%s frame %d looks flat (std=%r)" % (path.name, i, st.stddev))
    ds, seam = _frame_diffs(rgb)
    avg = sum(ds) / max(1, len(ds))
    test.assertGreater(avg, 0.05, "%s: frames appear static (avg diff %.4f)" % (path.name, avg))
    # 无缝循环：末帧 → 首帧的差应落在相邻帧差的正常范围内（不是一次跳变）
    test.assertLessEqual(seam, max(ds) * seam_factor + seam_slack,
                         "%s: loop seam %.3f too large vs adjacent diffs max %.3f avg %.3f" % (path.name, seam, max(ds), avg))
    return nbytes, info, ds, seam


class TestCatalog(unittest.TestCase):
    def test_presets_and_factories(self):
        self.assertEqual(set(MOTION_PRESETS), set(GIF_FACTORIES) | set(PNG_FACTORIES))
        for key, fn in GIF_FACTORIES.items():
            self.assertIs(MOTION_PRESETS[key]["factory"], fn.__name__)
            self.assertIs(MOTION_FACTORIES[fn.__name__], fn)
            self.assertEqual(MOTION_PRESETS[key]["width"], 960)
            self.assertEqual(MOTION_PRESETS[key]["height"], 540)
            self.assertTrue(24 <= MOTION_PRESETS[key]["frames"] <= 36)
            self.assertTrue(10 <= MOTION_PRESETS[key]["fps"] <= 30)
            self.assertTrue(callable(fn))
            self.assertTrue(fn.__doc__ and len(fn.__doc__) > 80, "factory docstring too thin: %s" % key)
        for key, fn in PNG_FACTORIES.items():
            self.assertIs(MOTION_PRESETS[key]["factory"], fn.__name__)
            self.assertIs(MOTION_FACTORIES[fn.__name__], fn)
            self.assertEqual(MOTION_PRESETS[key]["width"], 960)
            self.assertEqual(MOTION_PRESETS[key]["height"], 540)
            self.assertTrue(fn.__doc__ and len(fn.__doc__) > 80)
        self.assertIsInstance(numpy_available(), bool)
        self.assertIsInstance(motion.MOTION_PRESETS["aurora"]["colors"], list)
        self.assertTrue(hasattr(motion, "__all__"))
        for name in ("aurora_gif", "light_sweep_gif", "particles_gif", "flow_lines_gif", "orbit_gif",
                     "ink_bloom_gif", "mesh_png", "grain_png", "topo_png", "halftone_png", "paper_png",
                     "MOTION_PRESETS"):
            self.assertIn(name, motion.__all__)


class TestAnimatedFactories(unittest.TestCase):
    def test_all_gif_factories_custom_params(self):
        with _temp_dir() as td:
            for key, fn in GIF_FACTORIES.items():
                with self.subTest(factory=key):
                    out = Path(td) / (key + ".gif")
                    t0 = time.time()
                    got = fn(out, **SMALL_ANIMATED)
                    elapsed = time.time() - t0
                    self.assertEqual(Path(got).resolve(), out.resolve(), "factory should return actual output path")
                    # fps=12 -> 83.33ms 量化到 80ms
                    nbytes, info, ds, seam = _assert_animated(self, out, frames=8, size=(320, 180), duration_ms=80)
                    self.assertLess(elapsed, 25.0, "%s took %.2fs" % (key, elapsed))
                    self.assertGreater(nbytes, 5000)

    def test_fps_quantization_and_loop(self):
        with _temp_dir() as td:
            p = orbit_gif(Path(td) / "o.gif", width=240, height=136, frames=12, fps=24, palette_size=48, max_bytes=0)
            # 1000/24=41.67ms -> 40ms（GIF 10ms 栅格）
            _, info, _, _ = _assert_animated(self, p, frames=12, size=(240, 136), duration_ms=40)
            self.assertEqual(info.get("loop"), 0)
            p2 = mesh_png(Path(td) / "m.png", width=240, height=136)
            self.assertTrue(Path(p2).is_file())

    def test_seamless_loop_default_presets(self):
        # 使用全套默认预设（960x540 / 28 帧 / 20 fps），在临时目录里逐帧检查循环连续性
        with _temp_dir() as td:
            for key in GIF_FACTORIES:
                with self.subTest(factory=key):
                    p = render_preset(key, Path(td) / (key + ".gif"))
                    _assert_animated(self, p, frames=28, size=(960, 540), duration_ms=50, max_bytes=3_000_000,
                                     seam_factor=1.45, seam_slack=0.9)

    def test_invalid_animated_params(self):
        with _temp_dir() as td:
            d = Path(td)
            with self.assertRaises(ValueError):
                aurora_gif(d / "a.gif", frames=2)
            with self.assertRaises(ValueError):
                light_sweep_gif(d / "b.gif", fps=0)
            with self.assertRaises(ValueError):
                particles_gif(d / "c.gif", width=8, height=8)
            with self.assertRaises(ValueError):
                orbit_gif(d / "d.gif", colors=["not-a-color"])
            with self.assertRaises(ValueError):
                flow_lines_gif(d / "e.gif", frames=200)
            with self.assertRaises(ValueError):
                ink_bloom_gif(d / "f.gif", fps=-3)

    def test_tiny_sizes_and_overrides(self):
        # 极小尺寸也能跑通（低分辨率工作尺寸有下限），且颜色/帧数覆盖生效
        with _temp_dir() as td:
            d = Path(td)
            extra = {
                "aurora": {"stars": 12}, "light_sweep": {"dust": 8}, "particles": {"count": 16},
                "flow_lines": {"lines": 8}, "orbit": {"orbits": 3}, "ink_bloom": {"clusters": 3, "tendrils": 1},
            }
            for key, fn in GIF_FACTORIES.items():
                with self.subTest(factory=key):
                    p = fn(d / (key + ".gif"), width=160, height=90, frames=6, fps=10,
                           colors=["#FFFFFF", "#FFD27A"], seed=11, palette_size=32, max_bytes=0, **extra[key])
                    _assert_animated(self, p, frames=6, size=(160, 90), duration_ms=100)


class TestStaticFactories(unittest.TestCase):
    def test_all_png_factories_custom_params(self):
        with _temp_dir() as td:
            for key, fn in PNG_FACTORIES.items():
                with self.subTest(factory=key):
                    out = Path(td) / (key + ".png")
                    t0 = time.time()
                    got = fn(out, **SMALL_STATIC)
                    elapsed = time.time() - t0
                    self.assertEqual(Path(got).resolve(), out.resolve())
                    with Image.open(out) as im:
                        self.assertEqual(im.format, "PNG")
                        self.assertEqual(im.size, (320, 180))
                        self.assertEqual(im.mode, "RGB")
                        st = ImageStat.Stat(im)
                        self.assertGreater(max(st.stddev), 3.0, "%s too flat: %r" % (key, st.stddev))
                        if key != "grain":  # grain 用 colors=[暗部色, 亮部色] 着色，自定义色可让某通道恒为 255
                            self.assertLess(max(st.mean), 250.0)
                    self.assertLess(elapsed, 15.0)
                    self.assertGreater(out.stat().st_size, 1500)

    def test_static_determinism_and_seed(self):
        with _temp_dir() as td:
            d = Path(td)
            for key, fn in PNG_FACTORIES.items():
                with self.subTest(factory=key):
                    a = fn(d / (key + "_a.png"), width=360, height=200, seed=21)
                    b = fn(d / (key + "_b.png"), width=360, height=200, seed=21)
                    c = fn(d / (key + "_c.png"), width=360, height=200, seed=22)
                    with Image.open(a) as ia, Image.open(b) as ib, Image.open(c) as ic:
                        self.assertIsNone(ImageChops.difference(ia.convert("RGB"), ib.convert("RGB")).getbbox(),
                                          "%s: same seed must be reproducible" % key)
                        self.assertIsNotNone(ImageChops.difference(ia.convert("RGB"), ic.convert("RGB")).getbbox(),
                                             "%s: different seed should change pixels" % key)

    def test_mesh_colors_and_grain_tint(self):
        with _temp_dir() as td:
            d = Path(td)
            p = mesh_png(d / "mesh.png", width=480, height=270, seed=9, bg="#000000",
                         colors=["#FF0000", "#0000FF"], points=6, grain=0.0, vignette=0.0)
            with Image.open(p) as im:
                r, g, b = ImageStat.Stat(im).mean
                self.assertGreater(r, 25.0)
                self.assertGreater(b, 25.0)
                self.assertGreater(r + b, g * 3.0, "mesh should be tinted red/blue, not gray")
            # grain：colors=[暗,亮] 着色 LUT；红通道输出对应亮度、绿蓝应接近 0
            p = grain_png(d / "grain_tint.png", width=320, height=180, seed=4, colors=["#000000", "#FF0000"], intensity=0.4)
            with Image.open(p) as im:
                r, g, b = ImageStat.Stat(im).mean
                self.assertAlmostEqual(r, 128.0, delta=12.0)
                self.assertLess(g, 3.0)
                self.assertLess(b, 3.0)
                self.assertGreater(ImageStat.Stat(im).stddev[0], 8.0)
            # 默认 grain：中灰、三通道接近
            p = grain_png(d / "grain_gray.png", width=320, height=180, seed=4)
            with Image.open(p) as im:
                st = ImageStat.Stat(im)
                for m in st.mean:
                    self.assertAlmostEqual(m, 128.0, delta=24.0)
                self.assertGreater(min(st.stddev), 15.0)
            # grain 的 intensity 越大标准差越大
            p_lo = grain_png(d / "g_lo.png", width=320, height=180, seed=4, intensity=0.15)
            p_hi = grain_png(d / "g_hi.png", width=320, height=180, seed=4, intensity=0.6)
            with Image.open(p_lo) as lo, Image.open(p_hi) as hi:
                self.assertGreater(ImageStat.Stat(hi).stddev[0], ImageStat.Stat(lo).stddev[0] * 2.0)

    def test_static_specific_params_and_grain_tint_fallback(self):
        with _temp_dir() as td:
            d = Path(td)
            # topo：levels / line_width / 更密线的参数可接受；levels 越大边缘像素越多
            sparse = topo_png(d / "t1.png", width=480, height=270, levels=6)
            dense = topo_png(d / "t2.png", width=480, height=270, levels=24)
            with Image.open(sparse) as a, Image.open(dense) as b:
                self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
            # halftone：关闭强调色岛屿（accent_center=None）与默认图不同；浅底仍成立
            p1 = halftone_png(d / "h1.png", width=480, height=270, accent_center=None)
            p2 = halftone_png(d / "h2.png", width=480, height=270)
            with Image.open(p1) as a, Image.open(p2) as b:
                self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
                self.assertGreater(sum(ImageStat.Stat(a).mean), 450.0)
            # paper：fibers=0 与默认不同
            q1 = paper_png(d / "p1.png", width=480, height=270, fibers=0, grain=0.0)
            q2 = paper_png(d / "p2.png", width=480, height=270, fibers=300, grain=0.05)
            with Image.open(q1) as a, Image.open(q2) as b:
                self.assertIsNotNone(ImageChops.difference(a, b).getbbox())
            # grain 的纯 Pillow 回退路径（强制 _np=None）
            old = motion._np
            try:
                motion._np = None
                p = grain_png(d / "grain_pil.png", width=320, height=180, seed=4, colors=["#000000", "#FF0000"], intensity=0.4)
                with Image.open(p) as im:
                    r, g, b = ImageStat.Stat(im).mean
                    self.assertAlmostEqual(r, 128.0, delta=12.0)
                    self.assertLess(g, 3.0)
            finally:
                motion._np = old


class TestPathAndDispatch(unittest.TestCase):
    def test_output_path_semantics(self):
        old_cwd = os.getcwd()
        with _temp_dir() as td:
            d = Path(td)
            try:
                os.chdir(d)
                p = mesh_png(width=160, height=90)
                self.assertEqual(Path(p).resolve(), (d / "mesh.png").resolve())
                self.assertTrue((d / "mesh.png").is_file())
                p = grain_png(width=160, height=90)
                self.assertEqual(Path(p).resolve(), (d / "grain.png").resolve())
            finally:
                os.chdir(old_cwd)
            sub = d / "existing_dir"
            sub.mkdir()
            p = mesh_png(sub, width=160, height=90)
            self.assertEqual(Path(p).resolve(), (sub / "mesh.png").resolve())
            newdir = d / "new_dir" / "nested"
            p = paper_png(newdir, width=160, height=90)
            self.assertEqual(Path(p).resolve(), (newdir / "paper.png").resolve())
            self.assertTrue((newdir / "paper.png").is_file())
            custom = d / "a" / "b" / "custom.png"
            p = topo_png(custom, width=160, height=90)
            self.assertEqual(Path(p).resolve(), custom.resolve())
            custom_gif = d / "x" / "y" / "clip.gif"
            p = orbit_gif(custom_gif, width=160, height=90, frames=6, fps=10, palette_size=32, max_bytes=0)
            self.assertEqual(Path(p).resolve(), custom_gif.resolve())
            self.assertTrue(custom_gif.is_file())

    def test_render_preset_and_sample_pack_subset(self):
        with _temp_dir() as td:
            d = Path(td)
            p = render_preset("mesh", d / "m.png", width=240, height=136, seed=44)
            with Image.open(p) as im:
                self.assertEqual(im.size, (240, 136))
            p = render_preset("aurora_gif", d / "a.gif", width=240, height=136, frames=6, fps=10, palette_size=32, max_bytes=0)
            _assert_animated(self, p, frames=6, size=(240, 136), duration_ms=100)
            p = render_preset("topo_png", d / "t.png", width=240, height=136)
            self.assertTrue(Path(p).is_file())
            with self.assertRaises(KeyError):
                render_preset("does-not-exist", d / "no.png")
            pack = generate_sample_pack(d / "pack", names=["mesh", "paper"])
            self.assertEqual(set(pack), {"mesh", "paper"})
            for key, path in pack.items():
                self.assertTrue(Path(path).is_file())
                self.assertEqual(Path(path).name, key + ".png")
            pack2 = generate_sample_pack(d / "pack2", names=["aurora_gif"], width=240, height=136, frames=6, fps=10, palette_size=32, max_bytes=0)
            self.assertEqual(set(pack2), {"aurora"})
            self.assertEqual(Path(pack2["aurora"]).name, "aurora.gif")
            with self.assertRaises(KeyError):
                generate_sample_pack(d / "pack3", names=["nope"])
            self.assertNotIn("numpy", str(Path(__file__)).lower())

    def test_forced_pillow_fallback_even_if_numpy_present(self):
        # 主机本来 _np=None；设备上即使有 numpy，也模拟一次「无 numpy」确保回退路径可产出合法文件
        old = motion._np
        with _temp_dir() as td:
            try:
                motion._np = None
                self.assertFalse(numpy_available())
                p1 = aurora_gif(Path(td) / "a.gif", **SMALL_ANIMATED)
                _assert_animated(self, p1, frames=8, size=(320, 180), duration_ms=80)
                p2 = mesh_png(Path(td) / "m.png", **SMALL_STATIC)
                with Image.open(p2) as im:
                    self.assertEqual(im.size, (320, 180))
                    self.assertGreater(max(ImageStat.Stat(im).stddev), 3.0)
                p3 = grain_png(Path(td) / "g.png", **SMALL_STATIC)
                with Image.open(p3) as im:
                    self.assertEqual(im.size, (320, 180))
                    self.assertGreater(max(ImageStat.Stat(im).stddev), 8.0)
            finally:
                motion._np = old


class TestSamples(unittest.TestCase):
    """默认预设全套样例（真实产物）：.tmp/office-v4-artifacts/ppt/motion/。"""

    def test_generate_default_sample_pack(self):
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        gifs = set(GIF_FACTORIES)
        rows = []
        paths = {}
        for key in MOTION_PRESETS:
            with self.subTest(preset=key):
                ext = ".gif" if key in gifs else ".png"
                target = ARTIFACT_DIR / (key + ext)
                t0 = time.time()
                got = render_preset(key, target)
                elapsed = time.time() - t0
                self.assertEqual(Path(got).resolve(), target.resolve())
                nbytes = target.stat().st_size
                paths[key] = (str(target), nbytes, elapsed)
                self.assertLess(elapsed, 40.0, "%s took %.2fs on this host" % (key, elapsed))
                if key in gifs:
                    _assert_animated(self, target, frames=28, size=(960, 540), duration_ms=50, max_bytes=3_000_000)
                    rows.append("%-12s %8.1f KB  28 frames 960x540 20fps  %.2fs" % (key + ".gif", nbytes / 1024.0, elapsed))
                else:
                    with Image.open(target) as im:
                        self.assertEqual(im.format, "PNG")
                        self.assertEqual(im.size, (960, 540))
                        self.assertEqual(im.mode, "RGB")
                        st = ImageStat.Stat(im)
                        self.assertGreater(max(st.stddev), 4.0)
                    self.assertGreater(nbytes, 20_000)
                    self.assertLessEqual(nbytes, 4_000_000)
                    rows.append("%-12s %8.1f KB  1 frame  960x540       %.2fs" % (key + ".png", nbytes / 1024.0, elapsed))
        self.assertEqual(len(paths), 11)
        print("\n[TestSamples] artifacts -> %s" % ARTIFACT_DIR)
        for r in rows:
            print("  " + r)
        # 清理实验残留的临时文件（仅清理本测试已知的 _t_ 前缀）
        for stale in ARTIFACT_DIR.glob("_t_*.gif"):
            try:
                stale.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
