#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_templates.py — 重建公文内置 DOCX 模板库（正式公文 / 函件 / 会议材料）与 template-catalog.json。

用法:
  python3 .skills/gongwen/scripts/build_templates.py
  python3 .skills/gongwen/scripts/build_templates.py --out-dir custom/templates
  python3 .skills/gongwen/scripts/build_templates.py --show-fields

默认输出到技能目录 assets/templates/（即 .skills/gongwen/assets/templates/）。
模板为 GB/T 9704-2012 版式基线：A4、上37/下35/左28/右26mm、固定行距29pt、显式字体；
不嵌入字体，不依赖 Word 宏/COM/在线服务；生成后可用 fill_template.py 填充，用 audit_gongwen.py 审查。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

sys.dont_write_bytecode = True
if hasattr(sys.stdout, "reconfigure"):  # 保证 Windows 重定向/管道下仍输出 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.shared import Pt

from gongwen_core import (
    BANJI_PT, BODY_PT, CORE_WIDTH_PT, FLAG_OFFSET_PT, FONT_BODY, FONT_H2, FONT_TITLE, LINE_PT, RED, BLACK,
    STYLE_ATTACH, STYLE_BANJI_COPY, STYLE_BANJI_PRINT, STYLE_BODY, STYLE_DOCNUM, STYLE_FLAG, STYLE_H1, STYLE_H2,
    STYLE_LETTER_DOCNUM, STYLE_MEETING_HEAD, STYLE_MEETING_META, STYLE_META, STYLE_RECIPIENT, STYLE_SIGN,
    STYLE_SIGNATORY, STYLE_TITLE, add_gongwen_styles, add_page_numbers, add_para, add_text_run,
    configure_section, set_borders, set_paragraph_rhythm,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE_DIR = ROOT / "assets" / "templates"

CATALOG = {
    "version": 2,
    "templates": [
        {
            "id": "official-document",
            "path": "assets/templates/official-document.docx",
            "name": "正式公文模板",
            "use_for": ["决定", "通知", "通报", "请示", "报告", "批复", "意见"],
            "notes": "含版头（份号/密级/紧急程度/发文机关标志/发文字号/签发人）、红色分隔线、标题、主送机关、正文层次、附件说明、落款、版记。按 GB/T 9704-2012 版式基线生成；字体声明为本机/系统公文字体，未嵌入字库。",
            "required": ["发文机关标志", "发文字号", "标题", "正文第一段", "发文机关署名", "成文日期", "印发机关", "印发日期"],
            "optional": ["份号", "密级和保密期限", "紧急程度", "签发人", "主送机关", "一级标题", "正文第二段", "二级标题", "正文第三段", "附件名称", "抄送机关"],
            "placeholders": [
                "份号", "密级和保密期限", "紧急程度", "发文机关标志", "发文字号", "签发人", "标题",
                "主送机关", "正文第一段", "一级标题", "正文第二段", "二级标题", "正文第三段", "附件名称",
                "发文机关署名", "成文日期", "抄送机关", "印发机关", "印发日期",
            ],
            "field_notes": {
                "发文机关标志": "填发文机关全称或规范化简称，模板自动追加“文件”二字（如“XX市人民政府”）。",
                "发文字号": "格式：机关代字〔年份〕序号号；年份用六角括号〔〕，序号不编虚位、加“号”。",
                "签发人": "上行文（请示、报告等）填写；填入后自动与发文字号同行：字号居左空一字、签发人居右空一字，姓名为3号楷体。",
                "主送机关": "只填机关名称，不含末尾全角冒号；留空则删除该行并把正文上移为空二行。",
                "正文第一段/第二段/第三段": "可为字符串或字符串数组（数组按多段展开）；三级“1.”、四级“（1）”直接写进正文段落。",
                "一级标题": "只填标题文字，不含“一、”；二级标题同理不含“（一）”。",
                "附件名称": "不含“附件：”；多个附件写成“1. XXX\\n2. YYY”或数组，续行自动与附件名称首字对齐。",
                "成文日期": "用阿拉伯数字标全年月日，月日不补零，如“2026年5月27日”。",
                "抄送机关": "只填机关名称，不含“抄送：”和句末句号；留空则删除抄送行。",
                "印发日期": "只填日期，不含“印发”，如“2026年5月28日”。",
            },
        },
        {
            "id": "official-letter",
            "path": "assets/templates/official-letter.docx",
            "name": "函件与普通通知模板",
            "use_for": ["函", "会议通知", "邀请函", "一般事务通知"],
            "notes": "红头函件/通知简化版：红色发文机关标志、红色双线、可选发文字号、标题、主送机关、正文层次、结束语、联系人与落款；首页不显示页码，不含版记。未复刻信函格式30mm版头定位，严格信函格式请按单位版式微调。",
            "required": ["发文机关标志", "标题", "正文第一段", "联系人", "联系电话", "发文机关署名", "成文日期"],
            "optional": ["发文字号", "主送机关", "一级标题", "正文第二段", "二级标题", "正文第三段", "结束语"],
            "placeholders": [
                "发文机关标志", "发文字号", "标题", "主送机关", "正文第一段", "一级标题", "正文第二段",
                "二级标题", "正文第三段", "结束语", "联系人", "联系电话", "发文机关署名", "成文日期",
            ],
            "field_notes": {
                "发文机关标志": "填发文机关全称或规范化简称，模板不自动追加“文件”。",
                "发文字号": "可选；如“XX函〔2026〕5号”，填后居右空一字排在红色双线下方。",
                "主送机关": "只填机关名称，不含末尾冒号；留空则删除该行。",
                "正文第一段/第二段/第三段": "可为字符串或字符串数组（数组按多段展开）。",
                "结束语": "可选，如“专此函达。”“特此函告。”“特此通知。”",
                "联系人/联系电话": "两项均需填写；缺失会以 [待补充：字段名] 标出。",
                "成文日期": "用阿拉伯数字标全年月日，月日不补零。",
            },
        },
        {
            "id": "meeting-material",
            "path": "assets/templates/meeting-material.docx",
            "name": "会议材料模板",
            "use_for": ["讲话稿", "汇报材料", "工作总结", "工作方案", "调研报告"],
            "notes": "会议材料/讲话稿/汇报材料版式：会议名称、标题、讲话人/日期、可选称呼、三个部分、结束段；不设红头、版记与落款。",
            "required": ["标题"],
            "optional": ["会议名称", "讲话人", "日期", "称呼", "开场段", "第一部分标题", "第一部分正文", "第二部分标题", "第二部分正文", "第三部分标题", "第三部分正文", "结束段"],
            "placeholders": [
                "会议名称", "标题", "讲话人", "日期", "称呼", "开场段",
                "第一部分标题", "第一部分正文", "第二部分标题", "第二部分正文", "第三部分标题", "第三部分正文", "结束段",
            ],
            "field_notes": {
                "会议名称": "可选，如“全市数字化转型工作推进会”。",
                "讲话人/日期": "可选；同处一行居中，如“张三　2026年5月27日”。",
                "称呼": "可选，只填“同志们”等称呼语，模板自动加全角冒号。",
                "第一部分标题/正文": "标题只填文字（不含“一、”）；正文可为字符串或字符串数组。各部分标题与正文成对填写。",
                "开场段/结束段": "可为字符串或字符串数组。",
            },
        },
    ],
}


def _official_document(path: Path) -> None:
    doc = Document()
    add_gongwen_styles(doc)
    configure_section(doc.sections[0])
    add_page_numbers(doc, first_page_blank=False)

    # 版头元信息：3号黑体，顶格，自上而下 份号 → 密级和保密期限 → 紧急程度
    for key in ("份号", "密级和保密期限", "紧急程度"):
        add_para(doc, "{{" + key + "}}", "meta_header", style=STYLE_META)

    # 发文机关标志：上边缘距版心上边缘 35mm；模板含 3 行元信息，先按 3 行预留，填充后由 fill_template 校正
    flag_before = FLAG_OFFSET_PT - 3 * LINE_PT
    add_para(doc, "{{发文机关标志}}文件", "flag", style=STYLE_FLAG, before_pt=max(0.0, flag_before))

    # 发文字号：发文机关标志下空二行；居中；其下 4mm 红色分隔线（与版心等宽）
    docnum = add_para(doc, "{{发文字号}}", "docnum", style=STYLE_DOCNUM, before_pt=2 * LINE_PT)
    set_borders(docnum, bottom={"size": 12, "color": RED, "space": 11})

    # 签发人：可选；填充后由 fill_template 合并到发文字号同行（上行文）
    add_para(doc, "签发人：{{签发人}}", "signature", style=STYLE_SIGNATORY, right_indent_chars=1.0)

    # 标题：红色分隔线下空二行，居中，2号小标宋
    add_para(doc, "{{标题}}", "title", style=STYLE_TITLE, before_pt=2 * LINE_PT)

    # 主送机关：标题下空一行，顶格，3号仿宋，全角冒号结尾（可选）
    add_para(doc, "{{主送机关}}：", "recipient", style=STYLE_RECIPIENT, before_pt=LINE_PT)

    # 正文：3号仿宋，首行缩进2字，固定行距29pt；一级黑体、二级楷体
    add_para(doc, "{{正文第一段}}", "body", style=STYLE_BODY)
    add_para(doc, "一、{{一级标题}}", "h1", style=STYLE_H1)
    add_para(doc, "{{正文第二段}}", "body", style=STYLE_BODY)
    add_para(doc, "（一）{{二级标题}}", "h2", style=STYLE_H2)
    add_para(doc, "{{正文第三段}}", "body", style=STYLE_BODY)

    # 附件说明：正文下空一行，左空二字（可选）
    add_para(doc, "附件：{{附件名称}}", "attachment", style=STYLE_ATTACH, before_pt=LINE_PT)

    # 落款：下空一行，署名右空二字、成文日期右空四字（未盖章/电子稿基线；盖章件需在 Word/WPS 中调印章）
    add_para(doc, "{{发文机关署名}}", "signature", style=STYLE_SIGN, before_pt=LINE_PT, right_indent_chars=2.0)
    add_para(doc, "{{成文日期}}", "date", style=STYLE_SIGN, right_indent_chars=4.0)

    # 版记：抄送（可选，4号仿宋，左右各空一字）与印发机关/日期（4号仿宋）
    copy = add_para(doc, "抄送：{{抄送机关}}。", "banji_copy", style=STYLE_BANJI_COPY, before_pt=2 * LINE_PT)
    set_borders(copy, top={"size": 8, "color": BLACK, "space": 4}, bottom={"size": 6, "color": BLACK, "space": 4})

    p = doc.add_paragraph(style=STYLE_BANJI_PRINT)
    add_text_run(p, "\u3000{{印发机关}}", FONT_BODY, BANJI_PT)
    add_text_run(p, "\t{{印发日期}}印发\u3000", FONT_BODY, BANJI_PT)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    set_paragraph_rhythm(p, first_line_chars=0, line_pt=24.0, before_pt=0.0)
    p.paragraph_format.tab_stops.add_tab_stop(Pt(CORE_WIDTH_PT - BANJI_PT), WD_TAB_ALIGNMENT.RIGHT)
    set_borders(p, top=None, bottom={"size": 8, "color": BLACK, "space": 4})

    doc.core_properties.title = "正式公文模板"
    doc.core_properties.subject = "GB/T 9704-2012 公文版式模板"
    doc.save(path)
    patch_ooxml(path)


def _official_letter(path: Path) -> None:
    doc = Document()
    add_gongwen_styles(doc)
    configure_section(doc.sections[0])
    add_page_numbers(doc, first_page_blank=True)

    # 发文机关标志：红色小标宋，居中
    add_para(doc, "{{发文机关标志}}", "flag", style=STYLE_FLAG, size=28.0, line_pt=34.0)

    # 红色双线：上粗下细，与版心等宽（以段落上/下边框模拟，位于发文机关标志下约 4mm）
    line = doc.add_paragraph()
    set_paragraph_rhythm(line, first_line_chars=0, line_pt=3.0, before_pt=5.0)
    set_borders(line, top={"size": 16, "color": RED, "space": 0}, bottom={"size": 8, "color": RED, "space": 1})

    # 发文字号（可选）：红色双线下方，居右空一字
    add_para(doc, "{{发文字号}}", "letter_docnum", style=STYLE_LETTER_DOCNUM, before_pt=LINE_PT, right_indent_chars=1.0)

    # 标题：居中，2号小标宋
    add_para(doc, "{{标题}}", "title", style=STYLE_TITLE, before_pt=2 * LINE_PT)

    # 主送机关（可选）：顶格，全角冒号
    add_para(doc, "{{主送机关}}：", "recipient", style=STYLE_RECIPIENT, before_pt=LINE_PT)

    # 正文
    add_para(doc, "{{正文第一段}}", "body", style=STYLE_BODY)
    add_para(doc, "一、{{一级标题}}", "h1", style=STYLE_H1)
    add_para(doc, "{{正文第二段}}", "body", style=STYLE_BODY)
    add_para(doc, "（一）{{二级标题}}", "h2", style=STYLE_H2)
    add_para(doc, "{{正文第三段}}", "body", style=STYLE_BODY)

    # 结束语（可选）与联系人（必填）
    add_para(doc, "{{结束语}}", "body", style=STYLE_BODY)
    add_para(doc, "联系人：{{联系人}}，联系电话：{{联系电话}}。", "body", style=STYLE_BODY)

    # 落款
    add_para(doc, "{{发文机关署名}}", "signature", style=STYLE_SIGN, before_pt=LINE_PT, right_indent_chars=2.0)
    add_para(doc, "{{成文日期}}", "date", style=STYLE_SIGN, right_indent_chars=4.0)

    doc.core_properties.title = "函件与普通通知模板"
    doc.core_properties.subject = "函件/会议通知/邀请函版式模板"
    doc.save(path)
    patch_ooxml(path)


def _meeting_material(path: Path) -> None:
    doc = Document()
    add_gongwen_styles(doc)
    configure_section(doc.sections[0])
    add_page_numbers(doc, first_page_blank=False)

    # 会议名称（可选）：3号楷体，居中
    add_para(doc, "{{会议名称}}", "meta_center", style=STYLE_MEETING_HEAD, font=FONT_H2, size=BODY_PT, line_pt=LINE_PT)

    # 标题：2号小标宋，居中；会议名称存在时留 6pt 间距
    add_para(doc, "{{标题}}", "title", style=STYLE_TITLE, before_pt=6.0)

    # 讲话人 / 日期（均可选）：4号仿宋，居中
    p = doc.add_paragraph(style=STYLE_MEETING_META)
    add_text_run(p, "{{讲话人}}\u3000\u3000{{日期}}", FONT_BODY, 14.0)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_paragraph_rhythm(p, first_line_chars=0, line_pt=24.0, before_pt=6.0)

    # 称呼（可选）：顶格，全角冒号
    add_para(doc, "{{称呼}}：", "recipient", style=STYLE_RECIPIENT, before_pt=LINE_PT)

    # 开场段与三个部分；每部分标题 3号黑体（一、），正文 3号仿宋
    add_para(doc, "{{开场段}}", "body", style=STYLE_BODY)
    for idx, (title_key, body_key, cn) in enumerate((
        ("第一部分标题", "第一部分正文", "一、"),
        ("第二部分标题", "第二部分正文", "二、"),
        ("第三部分标题", "第三部分正文", "三、"),
    )):
        add_para(doc, cn + "{{" + title_key + "}}", "h1", style=STYLE_H1)
        add_para(doc, "{{" + body_key + "}}", "body", style=STYLE_BODY)
    add_para(doc, "{{结束段}}", "body", style=STYLE_BODY)

    doc.core_properties.title = "会议材料模板"
    doc.core_properties.subject = "讲话稿/汇报材料/工作总结版式模板"
    doc.save(path)
    patch_ooxml(path)


def patch_ooxml(path: Path) -> None:
    """兼容模式升到 15（避免 Word 显示“兼容性模式”），并把默认模板里的主题蓝改成黑色/中性灰。"""
    with ZipFile(path, "r") as src:
        replacements: dict[str, str] = {}
        if "word/settings.xml" in src.namelist():
            settings = src.read("word/settings.xml").decode("utf-8")
            replacements["word/settings.xml"] = settings.replace(
                'w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="14"',
                'w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"',
            )
        if "word/styles.xml" in src.namelist():
            styles = src.read("word/styles.xml").decode("utf-8")
            blue_hex = r"(?:365F91|4F81BD|5B9BD5|2F5496|1F4E79|2E74B5|1F3864|4472C4)"
            styles = re.sub(
                r'<w:color w:val="' + blue_hex + r'"[^>]*/>',
                '<w:color w:val="000000"/>',
                styles,
            )
            styles = re.sub(
                r'w:color="' + blue_hex + r'"(?: w:themeColor="[^"]+")?',
                'w:color="000000"',
                styles,
            )
            styles = re.sub(
                r'w:fill="' + blue_hex + r'"(?: w:themeFill="[^"]+")?',
                'w:fill="E6E6E6"',
                styles,
            )
            replacements["word/styles.xml"] = styles
        if not replacements:
            return
        tmp_path: Path | None = None
        with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
            tmp_path = Path(tmp.name)
        try:
            with ZipFile(tmp_path, "w") as dst:
                for item in src.infolist():
                    if item.filename in replacements:
                        dst.writestr(item, replacements[item.filename])
                    else:
                        dst.writestr(item, src.read(item.filename))
        except Exception:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink()
            raise
    shutil.move(str(tmp_path), str(path))


def write_catalog(out_dir: Path) -> Path:
    catalog_path = out_dir / "template-catalog.json"
    catalog_path.write_text(json.dumps(CATALOG, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return catalog_path


def build_all(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = [
        (out_dir / "official-document.docx", _official_document),
        (out_dir / "official-letter.docx", _official_letter),
        (out_dir / "meeting-material.docx", _meeting_material),
    ]
    for target, builder in targets:
        builder(target)
    write_catalog(out_dir)
    return [t for t, _ in targets] + [out_dir / "template-catalog.json"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="重建 gongwen 内置 DOCX 模板（正式公文/函件/会议材料）与 template-catalog.json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例:\n  python3 .skills/gongwen/scripts/build_templates.py\n"
                "  python3 .skills/gongwen/scripts/build_templates.py --out-dir .skills/gongwen/assets/templates\n"),
    )
    parser.add_argument("--out-dir", default=str(DEFAULT_TEMPLATE_DIR), help="输出目录（默认技能目录 assets/templates）")
    parser.add_argument("--show-fields", action="store_true", help="只打印模板字段清单，不重建文件")
    args = parser.parse_args(argv)

    if args.show_fields:
        for tpl in CATALOG["templates"]:
            print(f"[{tpl['id']}] {tpl['name']}")
            print("  必填: " + "、".join(tpl["required"]))
            print("  可选: " + "、".join(tpl["optional"]))
        return 0

    out_dir = Path(args.out_dir)
    try:
        outputs = build_all(out_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 模板构建失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"已重建 {len(outputs)} 个文件 → {out_dir}")
    for item in outputs:
        print(f"  - {item.name} ({item.stat().st_size} bytes)")
    print("提示：重新生成会覆盖同名模板；如需保留自定义版式请先备份或使用 --out-dir 输出到其它目录。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
