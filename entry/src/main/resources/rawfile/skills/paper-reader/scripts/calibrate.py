#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""calibrate.py — 用可审计的期望值对 provenance-audit.json 做回归/交付门槛校验。

上游 calibrate.py 依赖 5 份旧的 calibration 样例（全局 ngram 语义）。v2 的审计改为
页码级证据语义后，旧分布的期望值不再适用；这里保留其「期望值 → 自动 pass/fail」的
校准思想，并把期望值改成与页码级审计对齐的 JSON 门槛：

  expected_breakdown         {strong_checked_min, medium_checked_min, weak_skipped_max}
  expected_match_distribution {high_min, medium_min, low_max, failed_max}
  expected_risk_distribution  {low_min, medium_max, high_max}
  expected_page_evidence      {required_min, grounded_min, grounded_ratio_min, mismatch_max,
                               missing_max, invalid_max, unknown_max}
  expected_removed_max        允许被自动移除的 claim 上限
  required_claim_types        [claim_type, ...] 必须出现的审计类型
  required_anchor_matches     [{text, min_confidence?, page_supported?}] 关键事实锚点

用法：
  python3 calibrate.py --audit provenance-audit.json
  python3 calibrate.py --audit provenance-audit.json --expect references/calibration-expectations.json --json
  python3 calibrate.py --audit provenance-audit.json --summary
  python3 calibrate.py --help

退出码：0 全部通过 / summary 成功；1 有门槛未通过；2 参数/文件错误。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

SCRIPT_VERSION = "2.0.0"
DEFAULT_EXPECT = Path(__file__).resolve().parent.parent / "references" / "calibration-expectations.json"
CONF_ORDER = ["failed", "low", "medium", "high"]
RISK_ORDER = ["low", "medium", "high"]


def _get_num(d: dict[str, Any], key: str) -> float | None:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def _check_min(checks: list[dict[str, Any]], name: str, actual: Any, bound: Any) -> None:
    if bound is None:
        return
    ok = isinstance(actual, (int, float)) and actual >= bound
    checks.append({"check": f"{name} >= {bound}", "actual": actual, "pass": bool(ok)})


def _check_max(checks: list[dict[str, Any]], name: str, actual: Any, bound: Any) -> None:
    if bound is None:
        return
    ok = isinstance(actual, (int, float)) and actual <= bound
    checks.append({"check": f"{name} <= {bound}", "actual": actual, "pass": bool(ok)})


def validate(audit: dict[str, Any], expect: dict[str, Any]) -> dict[str, Any]:
    """按期望值校验 audit；纯函数，返回 {status, checks, failed_count}。"""
    checks: list[dict[str, Any]] = []

    # 1) breakdown
    exp_bd = expect.get("expected_breakdown") or {}
    actual_bd = audit.get("breakdown") or {}
    for key, bound in exp_bd.items():
        if key.endswith("_min"):
            _check_min(checks, f"breakdown.{key[:-4]}", actual_bd.get(key[:-4]), bound)
        elif key.endswith("_max"):
            _check_max(checks, f"breakdown.{key[:-4]}", actual_bd.get(key[:-4]), bound)

    # 2) match distribution
    exp_md = expect.get("expected_match_distribution") or {}
    actual_md = audit.get("match_distribution") or {}
    for key, bound in exp_md.items():
        if key.endswith("_min"):
            real = key[:-4]
            if real == "medium_or_above":
                actual = (actual_md.get("high", 0) or 0) + (actual_md.get("medium", 0) or 0)
            else:
                actual = actual_md.get(real, 0)
            _check_min(checks, f"match_distribution.{real}", actual, bound)
        elif key.endswith("_max"):
            _check_max(checks, f"match_distribution.{key[:-4]}", actual_md.get(key[:-4], 0), bound)

    # 3) risk distribution
    exp_rd = expect.get("expected_risk_distribution") or {}
    actual_rd = audit.get("risk_distribution") or {}
    for key, bound in exp_rd.items():
        if key.endswith("_min"):
            _check_min(checks, f"risk_distribution.{key[:-4]}", actual_rd.get(key[:-4], 0), bound)
        elif key.endswith("_max"):
            _check_max(checks, f"risk_distribution.{key[:-4]}", actual_rd.get(key[:-4], 0), bound)

    # 4) page evidence
    exp_pe = expect.get("expected_page_evidence") or {}
    actual_pe = audit.get("page_evidence") or {}
    for key, bound in exp_pe.items():
        if key.endswith("_min"):
            _check_min(checks, f"page_evidence.{key[:-4]}", actual_pe.get(key[:-4]), bound)
        elif key.endswith("_max"):
            _check_max(checks, f"page_evidence.{key[:-4]}", actual_pe.get(key[:-4], 0), bound)

    # 5) removed claims
    if "expected_removed_max" in expect:
        removed = len(audit.get("removed_claims") or [])
        _check_max(checks, "removed_claims", removed, expect.get("expected_removed_max"))

    # 6) degraded gate
    if "expected_degraded" in expect:
        actual_deg = bool((audit.get("confidence_degraded") or {}).get("is_degraded"))
        ok = actual_deg == bool(expect["expected_degraded"])
        checks.append({
            "check": f"confidence_degraded.is_degraded == {bool(expect['expected_degraded'])}",
            "actual": actual_deg,
            "pass": ok,
        })

    # 7) required claim types
    claims = audit.get("claims") or []
    present_types = {c.get("claim_type") for c in claims if isinstance(c, dict)}
    for ct in expect.get("required_claim_types") or []:
        checks.append({
            "check": f"required_claim_types contains {ct!r}",
            "actual": ct in present_types,
            "pass": ct in present_types,
        })

    # 8) anchor matches
    for anchor in expect.get("required_anchor_matches") or []:
        if not isinstance(anchor, dict):
            continue
        needle = str(anchor.get("text") or "")
        hit = None
        for c in claims:
            if isinstance(c, dict) and needle and needle in str(c.get("claim_text") or ""):
                hit = c
                break
        if hit is None:
            checks.append({"check": f"anchor {needle[:40]!r} present", "actual": "NOT FOUND", "pass": False})
            continue
        min_conf = anchor.get("min_confidence")
        if min_conf in CONF_ORDER:
            actual_conf = str(hit.get("ngram_match_confidence") or "failed")
            ok = actual_conf in CONF_ORDER and CONF_ORDER.index(actual_conf) >= CONF_ORDER.index(min_conf)
            checks.append({"check": f"anchor {needle[:30]!r} confidence >= {min_conf}", "actual": actual_conf, "pass": ok})
        if "page_supported" in anchor:
            actual_ps = (hit.get("match_details") or {}).get("page_supported")
            ok = actual_ps == anchor["page_supported"]
            checks.append({"check": f"anchor {needle[:30]!r} page_supported == {anchor['page_supported']}", "actual": actual_ps, "pass": ok})
        max_risk = anchor.get("max_risk")
        if max_risk in RISK_ORDER:
            actual_risk = str(hit.get("hallucination_risk") or "high")
            ok = actual_risk in RISK_ORDER and RISK_ORDER.index(actual_risk) <= RISK_ORDER.index(max_risk)
            checks.append({"check": f"anchor {needle[:30]!r} risk <= {max_risk}", "actual": actual_risk, "pass": ok})

    failed = sum(1 for c in checks if not c["pass"])
    return {
        "status": "pass" if failed == 0 else "fail",
        "checks_total": len(checks),
        "checks_failed": failed,
        "checks": checks,
    }


def render_summary(audit: dict[str, Any]) -> str:
    """把 audit 的分布渲染成可读 Markdown 摘要（用于人工校准阈值）。"""
    bd = audit.get("breakdown") or {}
    md = audit.get("match_distribution") or {}
    rd = audit.get("risk_distribution") or {}
    pe = audit.get("page_evidence") or {}
    cd = audit.get("confidence_degraded") or {}
    lines = [
        "# Provenance 审计分布",
        "",
        f"- 审计版本：{audit.get('audit_version', '?')} · 时间：{audit.get('audit_timestamp', '?')}",
        f"- claims：{audit.get('total_claims_checked', 0)}（strong={bd.get('strong_checked', 0)} · medium={bd.get('medium_checked', 0)} · weak={bd.get('weak_skipped', 0)}）",
        f"- ngram：high={md.get('high', 0)} · medium={md.get('medium', 0)} · low={md.get('low', 0)} · failed={md.get('failed', 0)}",
        f"- risk：low={rd.get('low', 0)} · medium={rd.get('medium', 0)} · high={rd.get('high', 0)}",
        f"- 页码证据：required={pe.get('required', 0)} · grounded={pe.get('grounded', 0)} · mismatch={pe.get('mismatch', 0)} · missing={pe.get('missing', 0)} · invalid={pe.get('invalid', 0)} · unknown={pe.get('unknown', 0)} · ratio={pe.get('grounded_ratio')}",
        f"- 自动移除：{len(audit.get('removed_claims') or [])} · 待人工核对：{len(audit.get('flagged_for_user_review') or [])}",
        f"- confidence_degraded：{cd.get('is_degraded')}（reason={cd.get('reason')}）",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate provenance-audit.json against explicit expectation gates (calibrate / regression).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 calibrate.py --audit run/provenance-audit.json\n"
            "  python3 calibrate.py --audit run/provenance-audit.json --expect references/calibration-expectations.json --json\n"
            "  python3 calibrate.py --audit run/provenance-audit.json --summary\n"
        ),
    )
    parser.add_argument("--audit", "-a", required=True, help="Path to provenance-audit.json")
    parser.add_argument("--expect", "-e", default=None, help="Expectation JSON path (default: references/calibration-expectations.json)")
    parser.add_argument("--summary", action="store_true", help="Print distribution summary instead of running checks")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON result")
    args = parser.parse_args(argv)

    audit_path = Path(args.audit).expanduser()
    if not audit_path.exists():
        _err(f"audit 文件不存在: {audit_path}")
        return 2
    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        _err(f"audit JSON 解析失败: {e}")
        return 2
    if not isinstance(audit, dict) or "claims" not in audit:
        _err("不是 verify_provenance.py 产出的 audit JSON（缺少 claims）")
        return 2

    if args.summary:
        print(render_summary(audit))
        return 0

    expect_path = Path(args.expect).expanduser() if args.expect else DEFAULT_EXPECT
    if not expect_path.exists():
        _err(f"期望值文件不存在: {expect_path}")
        return 2
    try:
        expect = json.loads(expect_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        _err(f"期望值 JSON 解析失败: {e}")
        return 2
    if not isinstance(expect, dict):
        _err("期望值 JSON 顶层必须是 object")
        return 2

    report = validate(audit, expect)
    report["audit"] = str(audit_path)
    report["expect"] = str(expect_path)
    report["expect_name"] = expect.get("name")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"校准门槛：{expect.get('name') or expect_path.name}")
        print(f"审计文件：{audit_path}")
        for c in report["checks"]:
            mark = "PASS" if c["pass"] else "FAIL"
            print(f"  [{mark}] {c['check']}  (actual={c['actual']})")
        print(f"结果：{report['status']}（{report['checks_total'] - report['checks_failed']}/{report['checks_total']} 通过）")
    return 0 if report["status"] == "pass" else 1


def _err(msg: str) -> None:
    sys.stderr.write(f"[calibrate] {msg}\n")


if __name__ == "__main__":
    sys.exit(main())
