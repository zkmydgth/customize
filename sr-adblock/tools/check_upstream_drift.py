#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上游变更体检：上游这版用了哪些 jq 语法族？我们的能力矩阵覆盖了吗？

背景（2026-12-13 审计结论）：
  差分语料 100% 来自上游 → **上游决定我们测什么**。
  上游 2026-12-12 第一次用 `del(.items[] | select(...))`，我们当天才炸 CI、
  当天现场救火。本脚本把这件事提前：
    上游出现**矩阵未覆盖的新语法族** → 直接判 FAIL，并指出该补什么。

三类结果：
  covered  —— 上游用了、矩阵已覆盖 → OK
  gap      —— 上游用了、矩阵登记为 known_gaps（jq 能跑但我们没实现）→
              **判 FAIL**：上游真用起来时我们跑不了
  new      —— 上游用了、矩阵里既没有也没登记 → **判 FAIL**：
              属于「未知变更」，必须人工确认（补矩阵或登记 gap）

用法: python3 tools/check_upstream_drift.py [--body 路径]
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MATRIX = os.path.join(HERE, "jq_capability.json")
sys.path.insert(0, HERE)
from jqparse import parse  # noqa: E402

# jq 的语法关键字（不是函数调用，需单独识别）
KEYWORDS = {"and", "or", "not", "if", "then", "else", "elif", "end", "as", "try",
            "catch", "label", "break", "reduce", "foreach", "import", "include",
            "def", "true", "false", "null"}


def families(expr):
    """抽取一条 jq 表达式用到的语法族"""
    fams = set()
    for m in re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", expr):
        fams.add(m)
    for m in re.findall(r"\.\[\]|\.\?|\[\]\?|==|!=|<=|>=|//=|\|=|\+=|\|", expr):
        fams.add("OP:" + m)
    for kw in KEYWORDS:
        if re.search(r"(?<![\w.])" + kw + r"(?![\w])", expr):
            fams.add(kw)
    return fams


def matrix_covered_families(mtx):
    """矩阵里已覆盖的族（按表达式反推）"""
    cov = set()
    for item in mtx.get("supported", []):
        cov |= families(item["expr"])
    return cov


def main():  # noqa: C901
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", default="/tmp/bodyrewrite.json")
    ap.add_argument("--warn-only", action="store_true",
                    help="只报告不判失败（用于观察上游趋势）")
    args = ap.parse_args()

    if not os.path.exists(MATRIX):
        print("DRIFT FAIL: 能力矩阵 tools/jq_capability.json 缺失")
        return 1
    with open(MATRIX, encoding="utf-8") as f:
        mtx = json.load(f)

    body = args.body
    if not os.path.exists(body):
        print("DRIFT SKIP: %s 不存在（跳过上游语法体检）" % body)
        return 0
    with open(body, encoding="utf-8") as f:
        data = json.load(f)
    exprs = [x["expr"] for x in data if x.get("type") == "jq"]

    # ---- 硬门禁：上游的每条 jq 表达式都必须能解析 ----
    # 解析失败 → 落进 report.unhandled → 那条规则**静默从产物里消失**，
    # 用户看到的是「规则少了」而不是「转换器不支持」。这是最隐蔽的一类失败。
    parse_fail = []
    for e in exprs:
        try:
            parse(e)
        except Exception as ex:
            parse_fail.append((e, str(ex).split("\n")[0][:90]))
    if parse_fail:
        print("::error::上游有 %d 条 jq 表达式无法解析（会被静默丢弃，规则从产物里消失）："
              % len(parse_fail))
        for e, err in parse_fail[:8]:
            print("::error::   %s — %s" % (e[:90], err))

    used = set()
    for e in exprs:
        used |= families(e)

    cov = matrix_covered_families(mtx)
    gaps = set(mtx.get("known_gaps", []))
    # known_gaps 里带参数的写法（range(3)）要归一化成函数名
    gap_names = set()
    for g in gaps:
        m = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)", g)
        gap_names.add(m.group(1) if m else g)

    covered = sorted(used & cov)
    gap_used = sorted(f for f in used if f in gaps or f in gap_names)
    new = sorted(f for f in used if f not in cov and f not in gaps and f not in gap_names)

    print("DRIFT 上游语法体检")
    print("  上游 jq 表达式: %d 条 ｜ 用到的语法族: %d" % (len(exprs), len(used)))
    print("  已覆盖: %d ｜ 命中已知缺口: %d ｜ 未知新语法: %d"
          % (len(covered), len(gap_used), len(new)))
    if covered:
        print("    covered: %s" % " ".join(covered))
    if gap_used:
        print("    ⚠ 命中 known_gaps（我们还没实现）: %s" % " ".join(gap_used))
    if new:
        print("    ⚠ 未知新语法（既没测过也没登记）: %s" % " ".join(new))

    if new:
        print("::error::上游使用了能力矩阵未覆盖的新语法族：%s" % " ".join(new))
        print("::error::处理：① 在 tools/jq_capability.json 的 supported 里补齐并用真 jq 生成期望值；"
              "或 ② 确认 jq 语义与上游用法不匹配时，登记进 known_gaps")
    if gap_used:
        print("::error::上游使用了 known_gaps 里的语法族（我们还没实现）：%s" % " ".join(gap_used))
        print("::error::处理：在 tools/jq_runtime.js 里实现，或确认上游实际路径不受影响后更新矩阵")

    if (new or gap_used or parse_fail) and not args.warn_only:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
