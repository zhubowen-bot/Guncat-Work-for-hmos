# -*- coding: utf-8 -*-
"""「AI生成标识」开关测试: 默认关闭、关闭态产物零标识、打开态保持标记、配置优先级。

应用设置页把总开关写入 Python 运行库根目录的 aigc_mark.conf, shell 里还会注入
GUNCAT_AIGC_MARK。这里用环境变量 / GUNCAT_AIGC_MARK_CONFIG 模拟两种入口。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL_PKGS = ROOT / "tooling" / "python" / "local-pkgs"
if str(LOCAL_PKGS) not in sys.path:
    sys.path.insert(0, str(LOCAL_PKGS))

from guncat_office import Deck, Doc, Workbook, core  # noqa: E402
from guncat_office.docx import _qa_report_lines  # noqa: E402
from guncat_office.ppt import inspect_pptx  # noqa: E402


FORBIDDEN = ("AI生成", "AI 生成", "AIGC", "aigc-mark", "人工智能", "AI-generated")


def _clear_switch_env():
    os.environ.pop("GUNCAT_AIGC_MARK", None)
    os.environ.pop("GUNCAT_AIGC_MARK_CONFIG", None)


class AigcSwitchTest(unittest.TestCase):
    def setUp(self):
        self._saved_env = os.environ.copy()
        _clear_switch_env()
        self.tmp = Path(tempfile.mkdtemp(prefix="guncat_aigc_switch_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.clear()
        os.environ.update(self._saved_env)

    def _set_config(self, value: str) -> Path:
        cfg = self.tmp / "aigc_mark.conf"
        cfg.write_text(value, encoding="utf-8")
        os.environ["GUNCAT_AIGC_MARK_CONFIG"] = str(cfg)
        return cfg

    def test_default_is_off(self):
        _clear_switch_env()
        self.assertFalse(core.aigc_mark_enabled())
        self.assertFalse(core.resolve_aigc(None))
        # 关闭时即使调用方显式传 aigc=True 也不得写入标识(总开关是最终裁决)
        self.assertFalse(core.resolve_aigc(True))
        self.assertEqual(core.stamp_ooxml(str(self.tmp / "none.docx")), "")

    def test_config_file_and_env_priority(self):
        self._set_config("0")
        self.assertFalse(core.resolve_aigc(None))
        self._set_config("1")
        self.assertTrue(core.aigc_mark_enabled())
        self.assertTrue(core.resolve_aigc(None))
        self.assertTrue(core.resolve_aigc(True))
        # 打开时允许个别产物显式关闭(兼容既有 aigc=False 参数)
        self.assertFalse(core.resolve_aigc(False))
        # 环境变量优先于配置文件 (shell 里由 IecShellService 注入)
        os.environ["GUNCAT_AIGC_MARK"] = "0"
        self.assertFalse(core.aigc_mark_enabled())
        self._set_config("1")
        os.environ["GUNCAT_AIGC_MARK"] = "1"
        self.assertTrue(core.aigc_mark_enabled())

    def test_runtime_dir_config_file(self):
        # 模拟设备端 PythonService 写入运行库根目录的 aigc_mark.conf (无显式 CONFIG 路径)
        _clear_switch_env()
        fake_home = self.tmp / "python_runtime"
        fake_home.mkdir()
        (fake_home / "aigc_mark.conf").write_text("1", encoding="utf-8")
        os.environ["PYTHONHOME"] = str(fake_home)
        self.assertTrue(core.aigc_mark_enabled())
        (fake_home / "aigc_mark.conf").write_text("0", encoding="utf-8")
        self.assertFalse(core.aigc_mark_enabled())
        os.environ["GUNCAT_AIGC_MARK"] = "1"
        self.assertTrue(core.aigc_mark_enabled())

    def _assert_zip_clean(self, path: Path, forbidden_names=()):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            for bad_name in forbidden_names:
                self.assertNotIn(bad_name, names)
            for name in names:
                if not name.endswith((".xml", ".rels", ".json", ".txt")):
                    continue
                text = z.read(name).decode("utf-8", "replace")
                for word in FORBIDDEN:
                    self.assertNotIn(word, text, f"{path.name}:{name} 仍含 {word!r}")

    def test_off_artifacts_contain_no_marks_even_with_explicit_true(self):
        d = self.tmp / "off"
        d.mkdir(parents=True, exist_ok=True)

        # Word: 显式传 aigc=True 也应被总开关压掉; 页脚/末尾/文档属性/隐式属性全无
        doc = Doc(title="关闭标识测试", theme="academic-paper", aigc=True)
        doc.h1("正文")
        doc.p("普通正文，不含任何标识。")
        res_doc = doc.build(d / "off.docx", preview_dir=d / "prev_docx", qa=False,
                            contact_sheet=False)
        self.assertTrue(res_doc["ok"], res_doc["errors"])
        self.assertFalse(res_doc["aigc"]["visible"])
        self.assertIsNone(res_doc["aigc"]["produce_id"])
        self._assert_zip_clean(d / "off.docx", ("docProps/custom.xml",))
        self.assertTrue(list((d / "prev_docx").glob("page-*.png")))
        # 评审回归: QA 报告未显式传 expected.aigc 时也必须跟随总开关, 不得默认写“含 AI生成”
        qa_text = "\n".join(_qa_report_lines(
            {"ok": True, "errors": [], "warnings": [], "stats": {"ir": {}, "readback": {}}, "checks": []}, None))
        self.assertNotIn("与 AI生成", qa_text)
        self.assertNotIn("AIGC 末尾声明", qa_text)

        # PowerPoint: 无可见 _aigc_footer、无 custom.xml、文档属性无 AI-generated
        deck = Deck(title="关闭标识测试", theme="swiss-paper", aigc=True)
        s = deck.slide("A")
        s.text("t", 40, 40, 400, 60, "普通内容", size=32, bold=True, color="ink")
        res_ppt = deck.build(d / "off.pptx", preview_dir=False, qa=False, contact_sheet=False)
        self.assertTrue(res_ppt["ok"], res_ppt["warnings"])
        self.assertFalse(res_ppt["aigc"])
        self.assertIsNone(res_ppt["produce_id"])
        self._assert_zip_clean(d / "off.pptx", ("docProps/custom.xml",))
        ins = inspect_pptx(d / "off.pptx")
        self.assertFalse(ins["aigc"]["custom_prop"])
        self.assertEqual(ins["visible_aigc_slides"], [])

        # Excel: 打印页脚空、无 custom.xml、属性/预览页脚均无标识
        wb = Workbook(title="关闭标识测试", theme="editorial-ivory", aigc=True)
        ws = wb.sheet("数据")
        ws.title("关闭标识测试", subtitle="无任何标识", tag="OFF", width_cols=4)
        ws.write_cell(5, 1, "普通内容", format="body")
        res_x = wb.build(d / "off.xlsx", preview_dir=d / "prev_xlsx", qa=False, contact_sheet=False)
        self.assertTrue(res_x["ok"], res_x.get("errors"))
        self._assert_zip_clean(d / "off.xlsx", ("docProps/custom.xml",))
        import openpyxl
        wb_f = openpyxl.load_workbook(d / "off.xlsx")
        self.assertFalse(wb_f["数据"].oddFooter.left.text)
        self.assertFalse(wb_f["数据"].oddFooter.right.text)

    def test_on_artifacts_keep_existing_marks(self):
        os.environ["GUNCAT_AIGC_MARK"] = "1"
        d = self.tmp / "on"
        d.mkdir(parents=True, exist_ok=True)
        deck = Deck(title="打开标识", theme="swiss-paper")
        s = deck.slide("A")
        s.text("t", 40, 40, 400, 60, "内容", size=32, bold=True, color="ink")
        res = deck.build(d / "on.pptx", preview_dir=False, qa=False, contact_sheet=False)
        self.assertTrue(res["aigc"])
        self.assertTrue(res["produce_id"])
        ins = inspect_pptx(d / "on.pptx")
        self.assertTrue(ins["aigc"]["custom_prop"])
        self.assertEqual(ins["visible_aigc_slides"], [1])

        wb = Workbook(title="打开标识", theme="editorial-ivory")
        ws = wb.sheet("数据")
        ws.title("打开标识", width_cols=4)
        ws.write_cell(5, 1, "内容", format="body")
        res_x = wb.build(d / "on.xlsx", preview_dir=d / "prev_on_xlsx", qa=False, contact_sheet=False)
        self.assertTrue(res_x["ok"], res_x.get("errors"))
        self.assertTrue(wb.aigc)
        with zipfile.ZipFile(d / "on.xlsx") as z:
            self.assertIn("docProps/custom.xml", z.namelist())
            sheets = [n for n in z.namelist() if n.startswith("xl/worksheets/sheet")]
            self.assertTrue(sheets)
            self.assertIn("AI生成", z.read(sheets[0]).decode("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
