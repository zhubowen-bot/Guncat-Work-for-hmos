# -*- coding: utf-8 -*-
"""Office Studio v4 端到端集成测试：三引擎各生成真实文件并回读/校验。"""
from __future__ import annotations
import json, os, sys, tempfile, unittest, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'tooling' / 'python' / 'local-pkgs'))

# 既有集成用例覆盖「AI生成标识」打开时的行为; 关闭态由 test_aigc_switch.py 覆盖。
os.environ.setdefault('GUNCAT_AIGC_MARK', '1')

from guncat_office import Deck, Doc, Workbook, get_theme
from guncat_office.ppt import inspect_pptx
from guncat_office.ppt_motion import validate_motion, read_animations


class OfficeIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='guncat_office_it_'))
        cls.theme = get_theme('editorial-ivory')

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_ppt_end_to_end(self):
        deck = Deck(title='集成测试', theme='midnight-cinema', autoplay=True, hold_ms=1000)
        s = deck.slide(name='cover', transition='fade')
        s.rect('bg', 0, 0, 960, 540, fill=deck.theme.c('bg'))
        s.text('!!kicker', 72, 80, 500, 22, 'INTEGRATION', size=12, color=deck.theme.c('accent'))
        s.text('!!title', 72, 130, 760, 110, '把复杂做成清晰', size=56, bold=True, color=deck.theme.c('ink'))
        s.icon('rocket', 72, 300, 32, color=deck.theme.c('accent'))
        s.anim('!!title', 'flyIn', trigger='with', direction='bottom', duration=600, overshoot=0.5)
        s.notes('讲稿：这是一段集成测试的演讲者备注。')
        s2 = deck.slide(name='data', transition='morph')
        s2.rect('bg', 0, 0, 960, 540, fill=deck.theme.c('bg'))
        s2.text('!!kicker', 72, 60, 500, 22, 'DATA', size=12, color=deck.theme.c('accent'))
        s2.text('!!title', 72, 98, 760, 70, '增长更准，不是更快', size=40, bold=True, color=deck.theme.c('ink'))
        res = s2.chart('bars', 'bar', 72, 210, 500, 230, ['Q1', 'Q2', 'Q3'], [{'name': '转化率', 'values': [2.1, 2.8, 3.6]}])
        s2.table('tbl', ['指标', 'Q1', 'Q3'], [['转化率', '2.1%', '3.6%'], ['留存', '81%', '84%']], 630, 210, 270, 150)
        for i, b in enumerate(res['bars'][0]):
            s2.anim(b, 'fade', trigger='with', duration=350, delay=100 + i * 60)
        s2.notes('数据页讲稿。')
        out = self.tmp / 'ppt' / 'it.pptx'
        r = deck.build(str(out), preview_dir=str(self.tmp / 'ppt' / 'preview'))
        self.assertTrue(r.get('ok'), r.get('errors'))
        self.assertEqual(r.get('slides'), 2)
        self.assertTrue(out.is_file() and out.stat().st_size > 10000)
        self.assertTrue((self.tmp / 'ppt' / 'preview' / 'contact-sheet.png').is_file())
        self.assertGreaterEqual(r.get('motion_animations', 0), 2)
        info = inspect_pptx(str(out))
        self.assertTrue(info.get('ok'), info.get('warnings'))
        self.assertEqual(info.get('slide_count'), 2)
        self.assertTrue(info.get('aigc', {}).get('custom_prop'))
        vm = validate_motion(str(out))
        self.assertTrue(vm.get('ok'), vm.get('errors'))
        self.assertGreaterEqual(vm['summary']['animations'], 3)
        self.assertEqual(vm['summary']['morphs'], 1)
        ra = read_animations(str(out))
        self.assertEqual(ra.get('slide_count'), 2)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIn('docProps/custom.xml', names)
            self.assertIn('ppt/slides/slide1.xml', names)
            self.assertIn('ppt/slides/slide2.xml', names)

    def test_docx_end_to_end(self):
        doc = Doc(title='集成测试报告', subtitle='从数据到行动', theme='editorial-ivory', author='Guncat QA', header_text='GUNCAT QA')
        doc.cover(kicker='INTEGRATION', title='集成测试报告', subtitle='验证封面、目录、表格、图表与域', meta=['Guncat QA', '2026'], style='editorial')
        doc.toc()
        doc.h1('执行摘要', kicker='SUMMARY', page_break=False)
        doc.lead('这是一段用于验证 Word 引擎端到端流程的导语。')
        doc.stats([{'label': '留存率', 'value': '92%', 'hint': '同比 +18pp'}, {'label': '溢价意愿', 'value': '64%'}, {'label': '自动化覆盖', 'value': '71%'}])
        doc.callout('核心判断', '结构、图表与中文排版共同决定文档的专业度。', tone='accent')
        doc.h2('关键数据')
        doc.p('正文段落包含 **粗体**、*斜体* 与 ==强调==，用于测试富文本解析。')
        doc.p('符号回归：收入÷成本 ≥ 100 × 2 – 示例。')
        doc.table(['指标', 'Q1', 'Q2'], [['收入', '120', '148'], ['利润', '18', '25']], variant='three-line', caption='关键指标（示例）', note='来源：集成测试示例数据。')
        doc.chart('bar', ['Q1', 'Q2'], [{'name': '收入', 'values': [120, 148]}], title='收入增长', caption='收入趋势（示例）', width_cm=15, height_cm=7)
        doc.quote('好的文档不是信息容器，而是理解路径。', author='集成测试')
        doc.references(['Guncat Office Studio 集成测试，2026（示例）。'])
        out = self.tmp / 'docx' / 'it.docx'
        r = doc.build(str(out), preview_dir=str(self.tmp / 'docx' / 'preview'))
        self.assertTrue(r.get('ok'), r.get('errors'))
        self.assertEqual(r.get('errors'), [])
        self.assertEqual((r.get('audit') or {}).get('missing_glyphs'), [])
        self.assertGreaterEqual(r.get('pages', 0), 3)
        self.assertTrue(r.get('fields', {}).get('toc'))
        self.assertTrue(r.get('fields', {}).get('page'))
        self.assertTrue(r.get('fields', {}).get('updateFields'))
        self.assertTrue(r.get('aigc', {}).get('custom_property'))
        self.assertTrue(out.is_file() and out.stat().st_size > 10000)
        self.assertTrue((self.tmp / 'docx' / 'preview' / 'contact-sheet.png').is_file())
        import docx as pydocx
        d = pydocx.Document(str(out))
        self.assertGreaterEqual(len(d.paragraphs), 8)
        self.assertGreaterEqual(len(d.tables), 2)
        self.assertGreaterEqual(len(d.inline_shapes), 1)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIn('docProps/custom.xml', names)
            xml = z.read('word/document.xml').decode('utf-8')
            self.assertIn('TOC', xml)
            self.assertIn('AI生成', xml)
            foot_xml = ''.join(z.read(n).decode('utf-8') for n in names if n.startswith('word/footer'))
            self.assertIn('PAGE', foot_xml)
            self.assertIn('NUMPAGES', foot_xml)

    def test_xlsx_end_to_end(self):
        theme = get_theme('editorial-ivory')
        wb = Workbook(title='集成测试工作簿', theme=theme, author='Guncat QA')
        ws = wb.sheet('经营看板', tab_color=theme.c('accent'))
        ws.title('Q1 经营看板', subtitle='收入增长，续费率承压', tag='2026 Q1')
        ws.kpis([{'label': '营业收入', 'value': 12800000, 'format': '¥#,##0', 'delta': '+18.2%', 'tone': 'positive', 'hint': '同比'}, {'label': '续费率', 'value': 0.812, 'format': '0.0%', 'delta': '−3.4pp', 'tone': 'negative', 'hint': '同比'}], row=4, col=1, width_cols=3, gap=1)
        ws.chart('column', 12, 1, width_px=640, height_px=300, categories=['1月', '2月', '3月'], series=[{'name': '收入(万元)', 'values': [386, 420, 474]}], title='收入逐月上升')
        ws.callout(12, 8, '本季结论', '收入增长由老客增购驱动，续费率需在 Q2 止跌。', width_cols=3)
        detail = wb.sheet('收入明细')
        detail.title('收入明细', subtitle='金额单位：元', tag='DATA')
        detail.table(4, 1, ['月份', '渠道', '收入', '成本', '毛利'], [['2026-01', '直营', 2100000, 1100000, '=C5-D5'], ['2026-02', '渠道', 910000, 500000, '=C6-D6']], col_formats=['text', 'text', '¥#,##0', '¥#,##0', '¥#,##0'], col_widths=[12, 12, 16, 16, 16], total_rows=True, conditional=[{'column': '毛利', 'kind': 'data_bar'}], validations=[{'column': '渠道', 'type': 'list', 'values': ['直营', '渠道', '线上']}])
        out = self.tmp / 'xlsx' / 'it.xlsx'
        r = wb.build(str(out), preview_dir=str(self.tmp / 'xlsx' / 'preview'))
        self.assertTrue(r.get('ok'), r.get('errors'))
        self.assertEqual(r.get('errors'), [])
        self.assertGreater(r.get('formula_count', 0), 0)
        self.assertGreater(r.get('charts', 0), 0)
        self.assertTrue(out.is_file() and out.stat().st_size > 5000)
        self.assertTrue((self.tmp / 'xlsx' / 'preview' / 'contact-sheet.png').is_file())
        from openpyxl import load_workbook
        wb_f = load_workbook(str(out), data_only=False)
        self.assertIn('经营看板', wb_f.sheetnames)
        self.assertIn('收入明细', wb_f.sheetnames)
        formulas = [c.value for row in wb_f['收入明细'].iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith('=')]
        self.assertGreaterEqual(len(formulas), 3)
        wb_v = load_workbook(str(out), data_only=True)
        self.assertIsNotNone(wb_v['收入明细']['E5'].value)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIn('docProps/custom.xml', names)
            self.assertTrue(any(n.startswith('xl/charts/chart') for n in names), names)
            foot = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
            self.assertIn('AI生成', foot)


if __name__ == '__main__':
    unittest.main(verbosity=2)
