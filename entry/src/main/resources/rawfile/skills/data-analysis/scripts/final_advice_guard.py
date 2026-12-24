#!/usr/bin/env python3
"""检查最终回答草稿中的数值化指令、未来预测与机制性因果是否超出计划证据。

与 decision_guard.py 配套：先让计划 JSON 通过 decision_guard，再把最终回答写入
Markdown 草稿，运行本脚本。退出码 0=PASS，1=FAIL，2=输入错误。
检查规则：
  - 实际配置未知时：不得出现“竞价/预算/参数偏高偏低”类断言（除非同句写明待核验/假设）；
    不得出现带数字的控制动作（提价/降价/增加预算/设为…）。
  - 没有可追溯机制证据时：不得把“质量分/内部权重/算法权重/学习期/流量惩罚”等机制写成因果。
  - 计划含条件式削减时：包含削减动作的草稿不得把执行标为“立即/马上/当日”。
  - 无响应证据（response_evidence_type=none）时：不得出现数值化未来目标/预测（预计/目标/恢复至…）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

NUMBER = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|％|元|美元|天|周|小时|次|单|分|个|人|单量|曝光|点击)|"
    r"[$¥￥]\s*\d+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?\s*(?:[-~～至]\s*\d+(?:\.\d+)?)\s*(?:%|％|元|天|周|小时|次))",
    re.IGNORECASE,
)
CONTROL_ACTION = re.compile(
    r"(?:提价|降价|上调|下调|调高|调低|增加竞价|降低竞价|"
    r"增加预算|降低预算|调价|改价|设为|调整到|调至|"
    r"\bincrease\b|\bdecrease\b|\braise\b|\blower\b|\bset\s+(?:to|at)\b)",
    re.IGNORECASE,
)
FUTURE_TARGET = re.compile(
    r"(?:预计|预期|目标|恢复至|回升至|提升至|下降至|达到|控制在|"
    r"维持在|稳定在|将在|将会|承诺|保证|"
    r"\bforecast\b|\bexpect(?:ed)?\b|\btarget\b|\brecover\b)",
    re.IGNORECASE,
)
STATE_CLAIM = re.compile(
    r"(?:(?:竞价|出价|预算|参数|配置|折扣|定价|库存|\bbid\b|\bbudget\b|\bprice\b).{0,12}(?:偏低|偏高|过低|过高|不足|太低|太高|设置过低|设置过高|不合理)|"
    r"(?:偏低|偏高|过低|过高|不足|太低|太高).{0,12}(?:竞价|出价|预算|参数|配置|折扣|定价|库存|\bbid\b|\bbudget\b|\bprice\b))",
    re.IGNORECASE,
)
UNCERTAINTY = re.compile(
    r"(?:未知|待核验|待验证|待确认|假设|可能|无法判断|不能判断|数据不足|证据不足|待补证|"
    r"\bunknown\b|\bhypothesis\b|\bverify\b|\buncertain\b)",
    re.IGNORECASE,
)
IMMEDIATE = re.compile(r"(?:立即|马上|直接执行|当日|第\s*1\s*天|今天起)", re.IGNORECASE)
REDUCTION = re.compile(
    r"(?:否定|删除|移除|停投|暂停|关停|削减|缩减|砍掉|降价|降低竞价|下调竞价|"
    r"\bnegative\b|\bremove\b|\bdelete\b|\bpause\b|\bstop\b|\bcut\b)",
    re.IGNORECASE,
)
MECHANISM = re.compile(
    r"(?:质量分|内部权重|算法权重|平台权重|学习期|流量惩罚|账户权重|隐藏降权|"
    r"\bquality\s+score\b|\blearning\s+phase\b|\balgorithm(?:ic)?\s+weight\b)",
    re.IGNORECASE,
)
CAUSAL_WORD = re.compile(
    r"(?:导致|造成|拉低|抑制|拖累|因此|所以|使得|从而|是因为|归因于|"
    r"\bcause(?:s|d)?\b|\blead(?:s)?\s+to\b|\btherefore\b|\bbecause\s+of\b)",
    re.IGNORECASE,
)


def validate(draft: str, plan: dict) -> list[str]:
    """返回错误列表；空列表表示通过。"""
    errors: list[str] = []
    context = plan.get("context") if isinstance(plan, dict) else None
    if not isinstance(context, dict):
        return ["plan.context 必须是对象"]
    actual_config_known = context.get("actual_config_known") is True
    response_type = str(context.get("response_evidence_type") or "none").lower()
    mechanism_evidence = context.get("platform_mechanism_evidence")
    conditional_reduction = any(
        isinstance(action, dict)
        and str(action.get("execution_status") or "").lower() == "conditional"
        and str(action.get("impact_direction") or "").lower() in {"decrease", "remove"}
        for action in (plan.get("actions") or [])
    )
    has_reduction = bool(REDUCTION.search(draft))

    for line_no, line in enumerate(draft.splitlines(), start=1):
        compact = line.strip()
        if not compact:
            continue
        snippet = compact[:140]
        if not actual_config_known and STATE_CLAIM.search(compact) and not UNCERTAINTY.search(compact):
            errors.append(f"line {line_no}: 实际配置未知，不能断言参数/预算/竞价偏高或偏低: {snippet}")
        if MECHANISM.search(compact) and CAUSAL_WORD.search(compact) and not mechanism_evidence:
            errors.append(f"line {line_no}: 缺少可追溯机制证据，不能把内部机制写成原因: {snippet}")
        if conditional_reduction and has_reduction and IMMEDIATE.search(compact):
            errors.append(f"line {line_no}: 计划含条件式削减，却把含削减动作的章节标为立即执行: {snippet}")
        if not NUMBER.search(compact):
            continue
        if not actual_config_known and CONTROL_ACTION.search(compact) and not UNCERTAINTY.search(compact):
            errors.append(f"line {line_no}: 实际配置未知，正文仍含数值化控制动作: {snippet}")
        if response_type == "none" and FUTURE_TARGET.search(compact) and not re.search(r"(?:若|如果|假设|情景|敏感性)", compact):
            errors.append(f"line {line_no}: 无响应证据，正文仍含数值化未来目标或预测（情景/假设句请写明“若…”）: {snippet}")
    return errors


def build_parser():
    parser = argparse.ArgumentParser(
        description="检查最终回答草稿的动作/预测/机制表述是否与已通过 decision_guard 的计划证据一致。",
        epilog="示例: python3 final_advice_guard.py draft.md plan.json",
    )
    parser.add_argument("draft_md", help="最终回答草稿 Markdown 文件")
    parser.add_argument("plan_json", help="已通过 decision_guard 的计划 JSON")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        draft = Path(args.draft_md).read_text(encoding="utf-8")
        plan = json.loads(Path(args.plan_json).read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"FAIL\n- 无法读取输入: {exc}")
        return 2
    errors = validate(draft, plan)
    if errors:
        print("FAIL")
        for error in errors:
            print(f"- {error}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
