#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""research-lineage-map 校验器回归测试（离线）。

覆盖：
  - 正例：reference 文档中的完整 8 节点示例通过 --strict；基础 6 节点样例 0 error/0 warning
  - 语法：围栏未闭合/未知图类型/括号/引号/竖线/subgraph-end/内联标签/未定义节点/自环/classDef
  - 年份：节点缺年份、年份越界/倒置、边年份倒置、timeline 倒序、明细表非法/待考/年份不一致
  - 边叙事：缺边标签、空泛/过短标签、边引用未定义节点
  - 图-表一致性：节点未入表/表未入图、年份不一致
  - CLI：退出码、--strict、--json、--no-year-check、多文件、不可读文件、--help

运行：
  python3 -m unittest discover -s test/skills-harness -p 'research_lineage_map_test.py' -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # 不在技能目录生成 __pycache__

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills" / "research-lineage-map"
VALIDATOR = SKILL_DIR / "scripts" / "validate_mermaid.py"
TEMPLATE_REF = SKILL_DIR / "references" / "output-template.md"
FENCE = chr(96) * 3


def md(text: str) -> str:
    return text.replace("@@F@@", FENCE)


def load_validator():
    spec = importlib.util.spec_from_file_location("research_lineage_validator", VALIDATOR)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BASE_DOC = md("""# 示例演进图（2018–2023）

> 一句话概览：从 Alpha 到 Zeta 的示例主线；年份口径按首次公开发布年。

## 演进总图

@@F@@mermaid
flowchart LR
  subgraph E1["2018–2020 · 早期探索"]
    direction TB
    A["Alpha (2018)"]:::pioneer
    B["Beta (2019)"]:::improve
    C["Gamma (2020)"]:::improve
  end
  subgraph E2["2021–2023 · 发展与分化"]
    direction TB
    D["Delta (2021)"]:::improve
    E["Epsilon (2022)"]:::branch
    F["Zeta (2023)"]:::improve
  end
  A -->|"Alpha 缺少可扩展的训练方式"| B
  B -->|"Beta 仍然依赖人工特征"| C
  C -->|"Gamma 推理成本过高"| D
  D -->|"Delta 训练不稳定"| E
  E -.->|"旁支启发：Epsilon 提示质量优先"| F
  classDef pioneer fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
  classDef improve fill:#dcfce7,stroke:#16a34a,color:#14532d
  classDef branch fill:#ffedd5,stroke:#ea580c,color:#7c2d12
@@F@@

## 关键节点明细

| 节点 | 年份 | 核心贡献 | 解决了什么问题 | 来源 |
|---|---|---|---|---|
| Alpha | 2018 | 提出早期统一框架 | 缺少统一建模方式 | [Alpha](https://example.org/alpha) |
| Beta | 2019 | 引入可扩展训练流程 | Alpha 难以扩展训练 | [Beta](https://example.org/beta) |
| Gamma | 2020 | 去除人工特征依赖 | Beta 仍依赖人工特征 | [Gamma](https://example.org/gamma) |
| Delta | 2021 | 降低推理成本 | Gamma 推理成本过高 | [Delta](https://example.org/delta) |
| Epsilon | 2022 | 提出质量优先的旁支路线 | Delta 训练不稳定 | [Epsilon](https://example.org/epsilon) |
| Zeta | 2023 | 合并主线并稳定训练 | 旁支启发下的质量优先 | [Zeta](https://example.org/zeta) |

## 演进阶段叙事

### 第一阶段：2018–2020 · 早期探索

Alpha、Beta、Gamma 逐步解决统一建模、扩展训练与人工特征依赖的问题，留下推理成本高的瓶颈。

### 第二阶段：2021–2023 · 发展与分化

Delta、Epsilon、Zeta 回应推理成本与训练稳定性问题，并分化出质量优先的旁支。

## 参考资料

- [Alpha](https://example.org/alpha) — 核实 Alpha 年份与统一框架主张。
- [Beta](https://example.org/beta) — 核实 Beta 年份与可扩展训练贡献。
- [Gamma](https://example.org/gamma) — 核实 Gamma 年份与去除人工特征的动机。
- [Delta](https://example.org/delta) — 核实 Delta 年份与推理成本问题。
- [Epsilon](https://example.org/epsilon) — 核实 Epsilon 年份与质量优先路线。
- [Zeta](https://example.org/zeta) — 核实 Zeta 年份与稳定训练贡献。
""")


def run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(VALIDATOR), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=60,
    )


class TestValidatorUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vm = load_validator()

    def analyze(self, text: str, **kw):
        return self.vm.analyze_markdown(text, path="test.md", **kw)

    def messages(self, report: dict, kind: str) -> str:
        return "\n".join(x["message"] for x in report[kind])

    def test_base_doc_is_clean(self) -> None:
        rep = self.analyze(BASE_DOC)
        self.assertEqual(rep["errors"], [], self.messages(rep, "errors"))
        self.assertEqual(rep["warnings"], [], self.messages(rep, "warnings"))
        self.assertEqual(rep["stats"]["blocks"], 1)
        self.assertEqual(rep["stats"]["flowchart_blocks"], 1)
        self.assertEqual(rep["stats"]["nodes"], 6)
        self.assertEqual(rep["stats"]["edges"], 5)
        info = rep["blocks"][0]["info"]
        self.assertEqual(info["node_order"], ["A", "B", "C", "D", "E", "F"])
        self.assertEqual([(e["src"], e["dst"]) for e in info["edges"]], [("A", "B"), ("B", "C"), ("C", "D"), ("D", "E"), ("E", "F")])
        self.assertEqual(info["edges"][4]["arrow"], "-.->")
        self.assertEqual(info["nodes"]["E"]["years"], [2022])

    def test_docs_example_is_clean(self) -> None:
        example = extract_docs_example()
        rep = self.analyze(example)
        self.assertEqual(rep["errors"], [], self.messages(rep, "errors"))
        self.assertEqual(rep["warnings"], [], self.messages(rep, "warnings"))
        self.assertEqual(rep["stats"]["blocks"], 2)
        self.assertEqual(rep["stats"]["nodes"], 8)
        self.assertEqual(rep["stats"]["edges"], 7)
        self.assertEqual(rep["blocks"][1]["info"]["type"], "timeline")

    def test_missing_year_is_error(self) -> None:
        rep = self.analyze(BASE_DOC.replace('B["Beta (2019)"]', 'B["Beta"]'))
        self.assertTrue(any("缺少 4 位年份" in e["message"] and "Beta" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_pending_year_is_warning_not_error(self) -> None:
        doc = BASE_DOC.replace('B["Beta (2019)"]', 'B["Beta (年份待考)"]').replace("| Beta | 2019 |", "| Beta | 年份待考 |")
        rep = self.analyze(doc)
        self.assertEqual(rep["errors"], [], self.messages(rep, "errors"))
        warn_text = self.messages(rep, "warnings")
        self.assertIn("待考", warn_text)
        self.assertIn("Beta", warn_text)

    def test_year_inversion_on_edge_is_error(self) -> None:
        doc = BASE_DOC.replace('B -->|"Beta 仍然依赖人工特征"| C', 'C -->|"Gamma 想回应 Beta 的人工特征问题"| B')
        rep = self.analyze(doc)
        self.assertTrue(any("年份倒置" in e["message"] and "Gamma" in e["message"] and "Beta" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_same_year_edge_allowed(self) -> None:
        doc = BASE_DOC.replace('E -.->|"旁支启发：Epsilon 提示质量优先"| F', 'D -->|"同年并行：Delta 与 Epsilon 回应同一问题"| E')
        rep = self.analyze(doc)
        self.assertEqual(rep["errors"], [], rep["errors"])

    def test_missing_edge_label_is_error(self) -> None:
        doc = BASE_DOC.replace('A -->|"Alpha 缺少可扩展的训练方式"| B', "A --> B")
        rep = self.analyze(doc)
        self.assertTrue(any("演进边缺少" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_empty_edge_label_is_error(self) -> None:
        doc = BASE_DOC.replace('A -->|"Alpha 缺少可扩展的训练方式"| B', 'A -->|""| B')
        rep = self.analyze(doc)
        self.assertTrue(any("演进边缺少" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_vague_or_short_edge_label_warns(self) -> None:
        rep = self.analyze(BASE_DOC.replace('"Beta 仍然依赖人工特征"', '"改进"'))
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertTrue(any("空泛" in w["message"] and "改进" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_undefined_node_in_edge_is_error(self) -> None:
        doc = BASE_DOC.replace('D -->|"Delta 训练不稳定"| E', 'D -->|"Delta 的局限"| Q')
        rep = self.analyze(doc)
        self.assertTrue(any("未定义的节点 'Q'" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_self_loop_is_error(self) -> None:
        doc = BASE_DOC.replace('A -->|"Alpha 缺少可扩展的训练方式"| B', 'A -->|"Alpha 的自我改进"| A')
        rep = self.analyze(doc)
        self.assertTrue(any("自环" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_unquoted_special_label_is_error(self) -> None:
        rep = self.analyze(BASE_DOC.replace('A["Alpha (2018)"]', 'A[Alpha (2018)]'))
        self.assertTrue(any("特殊字符" in e["message"] and "Alpha" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_unquoted_plain_label_is_only_warning(self) -> None:
        rep = self.analyze(BASE_DOC.replace('A["Alpha (2018)"]', "A[Alpha 2018]"))
        self.assertFalse(any("特殊字符" in e["message"] for e in rep["errors"]), rep["errors"])
        self.assertTrue(any("建议加双引号" in w["message"] and "Alpha" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_subgraph_end_mismatch_is_error(self) -> None:
        doc = BASE_DOC.replace('  end\n  subgraph E2["2021–2023 · 发展与分化"]', '  subgraph E2["2021–2023 · 发展与分化"]')
        rep = self.analyze(doc)
        self.assertTrue(any("subgraph 与 end 不配对" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_unquoted_subgraph_title_is_error(self) -> None:
        rep = self.analyze(BASE_DOC.replace('subgraph E1["2018–2020 · 早期探索"]', "subgraph E1[2018–2020 · 早期探索]"))
        self.assertTrue(any("subgraph 标题" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_unclosed_pipe_and_inline_label_are_errors(self) -> None:
        rep = self.analyze(BASE_DOC.replace('A -->|"Alpha 缺少可扩展的训练方式"| B', 'A -->|"Alpha 缺少可扩展的训练方式" B'))
        msg = self.messages(rep, "errors")
        self.assertTrue("竖线" in msg or "缺少目标节点" in msg, msg)
        rep2 = self.analyze(BASE_DOC.replace('A -->|"Alpha 缺少可扩展的训练方式"| B', "A -- 缺少可扩展训练方式 --> B"))
        self.assertTrue(any("内联边标签" in e["message"] for e in rep2["errors"]), rep2["errors"])

    def test_unbalanced_brackets_and_quotes_are_errors(self) -> None:
        rep = self.analyze(BASE_DOC.replace('A["Alpha (2018)"]', 'A["Alpha (2018)"] ]]'))
        self.assertTrue(any("不配平" in e["message"] for e in rep["errors"]), rep["errors"])
        rep2 = self.analyze(BASE_DOC.replace('A["Alpha (2018)"]', 'A["Alpha (2018) ]'))
        self.assertTrue(any("双引号" in e["message"] or "不配平" in e["message"] for e in rep2["errors"]), rep2["errors"])

    def test_undefined_classdef_warns(self) -> None:
        rep = self.analyze(BASE_DOC.replace('E["Epsilon (2022)"]:::branch', 'E["Epsilon (2022)"]:::missing'))
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertTrue(any("未定义的 classDef" in w["message"] and "missing" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_duplicate_node_different_label_warns(self) -> None:
        doc = BASE_DOC.replace('  A -->|"Alpha 缺少可扩展的训练方式"| B', '  A["Alpha-revised (2018)"]:::pioneer\n  A -->|"Alpha 缺少可扩展的训练方式"| B')
        rep = self.analyze(doc)
        self.assertTrue(any("重复定义" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_table_year_conflict_is_error(self) -> None:
        rep = self.analyze(BASE_DOC.replace("| Beta | 2019 |", "| Beta | 2021 |"))
        self.assertTrue(any("年份不一致" in e["message"] and "Beta" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_table_missing_or_invalid_year_is_error(self) -> None:
        rep = self.analyze(BASE_DOC.replace("| Beta | 2019 |", "| Beta | 未给出 |"))
        self.assertTrue(any("年份缺失/非法" in e["message"] and "Beta" in e["message"] for e in rep["errors"]), rep["errors"])

    def test_table_rows_not_in_graph_warn(self) -> None:
        doc = BASE_DOC.replace(
            "| Zeta | 2023 | 合并主线并稳定训练 | 旁支启发下的质量优先 | [Zeta](https://example.org/zeta) |\n",
            "| Zeta | 2023 | 合并主线并稳定训练 | 旁支启发下的质量优先 | [Zeta](https://example.org/zeta) |\n"
            "| Eta | 2024 | 额外工作 | 新问题 | [Eta](https://example.org/eta) |\n",
        )
        rep = self.analyze(doc)
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertTrue(any("明细表节点 'Eta' 未在图中出现" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_graph_node_not_in_table_warns(self) -> None:
        doc = BASE_DOC.replace("| Zeta | 2023 | 合并主线并稳定训练 | 旁支启发下的质量优先 | [Zeta](https://example.org/zeta) |\n", "")
        rep = self.analyze(doc)
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertTrue(any("图中节点 'Zeta (2023)' 未在关键节点明细表" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_table_name_with_year_suffix_and_ranges(self) -> None:
        doc = BASE_DOC.replace('A["Alpha (2018)"]', 'A["GPT 系列 (2018–2020)"]').replace("| Alpha | 2018 |", "| GPT 系列 | 2019 |")
        rep = self.analyze(doc)
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertEqual(self.vm._base_name("Chain-of-Thought (CoT) (2022)"), "chain-of-thought (cot)")
        node = {"years": [2018, 2020]}
        self.assertTrue(self.vm._year_in_node(2019, node))
        self.assertFalse(self.vm._year_in_node(2021, node))
        self.assertTrue(self.vm._year_in_node(2020, {"years": [2020]}))

    def test_timeline_valid_and_inverted(self) -> None:
        tl = md("""

## 时间线速览

@@F@@mermaid
timeline
  title 示例时间线
  2018 : Alpha
  2020 : Gamma
  2023 : Zeta
@@F@@
""")
        rep = self.analyze(BASE_DOC + tl)
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertEqual(rep["stats"]["blocks"], 2)
        bad = tl.replace("2020 : Gamma", "2017 : Gamma")
        rep2 = self.analyze(BASE_DOC + bad)
        self.assertTrue(any("timeline 年份倒序" in e["message"] for e in rep2["errors"]), rep2["errors"])

    def test_unknown_diagram_and_unclosed_fence(self) -> None:
        rep = self.analyze(BASE_DOC.replace("flowchart LR", "flowchat LR"))
        self.assertTrue(any("不是已知 Mermaid 图类型" in e["message"] for e in rep["errors"]), rep["errors"])
        rep2 = self.analyze(BASE_DOC + md("\n@@F@@mermaid\nflowchart LR\n  X[\"X (2024)\"] -->|\"X 的问题\"| Y[\"Y (2025)\"]\n"))
        self.assertTrue(any("未闭合" in e["message"] for e in rep2["errors"]), rep2["errors"])

    def test_no_mermaid_warns(self) -> None:
        rep = self.analyze("# 空文档\n\n没有任何图。\n")
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertTrue(any("未发现任何 mermaid" in w["message"] for w in rep["warnings"]), rep["warnings"])

    def test_no_year_check_skips_year_errors(self) -> None:
        yearless = md("""# 年less 流程图

@@F@@mermaid
flowchart LR
  A["Alpha"]:::pioneer
  B["Beta"]:::improve
  A -->|"Alpha 的局限由 Beta 解决"| B
  classDef pioneer fill:#dbeafe,stroke:#2563eb
  classDef improve fill:#dcfce7,stroke:#16a34a
@@F@@
""")
        rep = self.analyze(yearless)
        self.assertTrue(any("缺少 4 位年份" in e["message"] for e in rep["errors"]), rep["errors"])
        rep2 = self.analyze(yearless, year_check=False)
        self.assertEqual(rep2["errors"], [], rep2["errors"])

    def test_tilde_fences_supported(self) -> None:
        doc = BASE_DOC.replace(FENCE + "mermaid", "~~~mermaid").replace(FENCE + "\n", "~~~\n")
        # 仅替换第一个围栏（flowchart）；文档无其他 mermaid 块
        rep = self.analyze(doc)
        self.assertEqual(rep["errors"], [], rep["errors"])
        self.assertEqual(rep["stats"]["flowchart_blocks"], 1)


class TestValidatorCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="lineage_validator_test_"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _write(self, name: str, text: str) -> Path:
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_docs_example_passes_strict_cli(self) -> None:
        p = self._write("docs-example.md", extract_docs_example())
        r = run_cli([str(p), "--strict"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("全部通过", r.stdout)
        self.assertIn("节点 8 · 边 7", r.stdout)
        self.assertIn("错误 0 · 警告 0", r.stdout)
        r2 = run_cli([str(p), "--json"], self.tmp)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        data = json.loads(r2.stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["stats"]["errors"], 0)
        self.assertEqual(data[0]["stats"]["warnings"], 0)
        self.assertEqual(data[0]["stats"]["nodes"], 8)
        self.assertEqual(data[0]["stats"]["blocks"], 2)  # flowchart + timeline
        self.assertEqual(data[0]["stats"]["flowchart_blocks"], 1)

    def test_base_doc_strict_cli(self) -> None:
        p = self._write("base.md", BASE_DOC)
        r = run_cli([str(p), "--strict"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("通过全部检查", r.stdout)

    def test_error_doc_exit_1(self) -> None:
        p = self._write("bad-year.md", BASE_DOC.replace('B["Beta (2019)"]', 'B["Beta"]'))
        r = run_cli([str(p)], self.tmp)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("[ERROR]", r.stdout)
        self.assertIn("缺少 4 位年份", r.stdout)
        self.assertIn("存在错误", r.stdout)

    def test_warning_only_fails_strict(self) -> None:
        p = self._write("warn.md", BASE_DOC.replace('E["Epsilon (2022)"]:::branch', 'E["Epsilon (2022)"]:::missing'))
        r = run_cli([str(p)], self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("[WARN", r.stdout)
        self.assertIn("未定义的 classDef", r.stdout)
        r2 = run_cli([str(p), "--strict"], self.tmp)
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        self.assertIn("--strict 下有警告视为失败", r2.stdout)
        r3 = run_cli([str(p), "--strict", "--json"], self.tmp)
        self.assertEqual(r3.returncode, 1)
        data = json.loads(r3.stdout)
        self.assertEqual(data[0]["stats"]["errors"], 0)
        self.assertGreaterEqual(data[0]["stats"]["warnings"], 1)

    def test_pending_year_non_strict_passes_with_warning(self) -> None:
        doc = BASE_DOC.replace('B["Beta (2019)"]', 'B["Beta (年份待考)"]').replace("| Beta | 2019 |", "| Beta | 年份待考 |")
        p = self._write("pending.md", doc)
        r = run_cli([str(p)], self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("待考", r.stdout)
        r2 = run_cli([str(p), "--strict"], self.tmp)
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)

    def test_no_year_check_cli(self) -> None:
        yearless = md("""# 年less 流程图

@@F@@mermaid
flowchart LR
  A["Alpha"]:::pioneer
  B["Beta"]:::improve
  C["Gamma"]:::improve
  D["Delta"]:::improve
  E["Epsilon"]:::branch
  F["Zeta"]:::improve
  A -->|"Alpha 的局限由 Beta 解决"| B
  B -->|"Beta 的问题由 Gamma 解决"| C
  C -->|"Gamma 的问题由 Delta 解决"| D
  D -->|"Delta 的问题由 Epsilon 回应"| E
  E -.->|"Epsilon 启发 Zeta 走旁支"| F
  classDef pioneer fill:#dbeafe,stroke:#2563eb
  classDef improve fill:#dcfce7,stroke:#16a34a
  classDef branch fill:#ffedd5,stroke:#ea580c
@@F@@
""")
        p = self._write("yearless.md", yearless)
        r = run_cli([str(p)], self.tmp)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("缺少 4 位年份", r.stdout)
        r2 = run_cli([str(p), "--no-year-check", "--strict"], self.tmp)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("全部通过", r2.stdout)

    def test_multiple_files_and_json(self) -> None:
        good = self._write("good.md", BASE_DOC)
        bad = self._write("bad.md", BASE_DOC.replace('A -->|"Alpha 缺少可扩展的训练方式"| B', "A --> B"))
        r = run_cli([str(good), str(bad), "--json"], self.tmp)
        self.assertEqual(r.returncode, 1, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["stats"]["errors"], 0)
        self.assertGreaterEqual(data[1]["stats"]["errors"], 1)
        r2 = run_cli([str(good), str(bad)], self.tmp)
        self.assertEqual(r2.returncode, 1)
        self.assertIn("good.md", r2.stdout)
        self.assertIn("bad.md", r2.stdout)
        self.assertIn("演进边缺少", r2.stdout)

    def test_missing_file_and_help(self) -> None:
        r = run_cli([str(self.tmp / "nope.md")], self.tmp)
        self.assertEqual(r.returncode, 1)
        self.assertIn("无法读取文件", r.stdout)
        r2 = run_cli(["--help"], self.tmp)
        self.assertEqual(r2.returncode, 0)
        self.assertIn("--strict", r2.stdout)
        self.assertIn("--no-year-check", r2.stdout)
        self.assertIn("--json", r2.stdout)


def extract_docs_example() -> str:
    """从 references/output-template.md 提取“填充示例”全文（确保文档示例始终可校验）。"""
    text = TEMPLATE_REF.read_text(encoding="utf-8")
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("# 指令数据与对齐方法谱系演进图"))
    end = next(i for i, ln in enumerate(lines) if ln.startswith("## 3. 写作要求"))
    block = lines[start:end]
    # 去掉示例末尾的分隔线 "---" 与空行
    while block and block[-1].strip() in ("", "---"):
        block.pop()
    return "\n".join(block) + "\n"


if __name__ == "__main__":
    unittest.main(verbosity=2)
