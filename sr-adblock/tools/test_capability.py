#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""能力矩阵自测：验证本运行时**自己声明支持**的 jq 语法族。

动机（2026-12-13 审计）：
  差分测试的语料 100% 来自上游（74 条表达式），
  而运行时实现了 ~55 个语法族 —— 上游只用到 14 个。
  也就是说：上游今天第一次用某个语法族，我们才第一次知道它对不对。
  2026-12-12 的 `del(.items[] | select(...))` 就是这样炸的 CI。

做法：
  tools/jq_capability.json 是「能力声明」——每个语法族 + 用真 jq 生成的期望值。
  本脚本用 JS 运行时跑一遍，与期望值比对：
    期望有输出 → 必须输出完全一致
    期望报错   → 必须也报错（不能悄悄放行）
  known_gaps 里登记「jq 能跑但我们没实现」的族：
    若哪天我们实现了，本脚本会提示把它挪进 supported（防止声明与实现脱节）。

用法: python3 tools/test_capability.py
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from jqparse import parse  # noqa: E402

MATRIX = os.path.join(HERE, "jq_capability.json")
RUNNER = os.path.join(HERE, "test_runner.js")


def main():  # noqa: C901
    if not os.path.exists(MATRIX):
        print("CAPABILITY FAIL: tools/jq_capability.json 缺失")
        return 1
    with open(MATRIX, encoding="utf-8") as f:
        mtx = json.load(f)

    cases, meta, parse_fail = [], [], []
    for idx, item in enumerate(mtx.get("supported", [])):
        expr = item["expr"]
        try:
            ast = parse(expr)
        except Exception as e:
            parse_fail.append((expr, str(e)[:80]))
            continue
        inputs = [c["in"] for c in item["cases"]]
        cases.append({"id": idx, "ast": ast, "inputs": inputs})
        meta.append({"id": idx, "expr": expr, "cases": item["cases"]})

    if not cases:
        print("CAPABILITY FAIL: 矩阵里没有可测用例")
        return 1

    tmp = "/tmp/_cap_cases.json"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cases, f, ensure_ascii=False)
    js = subprocess.run(["node", RUNNER, tmp], capture_output=True, text=True)
    if js.returncode != 0:
        print("CAPABILITY FAIL: node 执行失败:", js.stderr[:600])
        return 1
    res = {r["id"]: r for r in json.loads(js.stdout)}

    total = ok = 0
    fails = []
    for m in meta:
        r = res.get(str(m["id"]), {})
        runs = r.get("runs", [])
        for k, c in enumerate(m["cases"]):
            total += 1
            exp = c["exp"]
            jr = runs[k] if k < len(runs) else {"ok": False}
            if "out" in exp:
                want = exp["out"]
                got = jr.get("vals", []) if jr.get("ok") else None
                if c.get("loose"):
                    # try/catch：jq 输出的是错误消息，文本不必逐字一致
                    good = (got is not None and len(got) == 1
                            and isinstance(got[0], str) and len(got[0]) > 0)
                else:
                    good = (got == want)
                if good:
                    ok += 1
                else:
                    fails.append((m["expr"], c["in"], want, got if jr.get("ok") else "ERR:" + str(jr.get("err"))[:40]))
            else:
                if not jr.get("ok"):
                    ok += 1
                else:
                    fails.append((m["expr"], c["in"], "报错", jr.get("vals")))

    # known_gaps：若已实现 → 提示挪进 supported（不判失败）
    closed = []
    for g in mtx.get("known_gaps", []):
        try:
            ast = parse(g)
        except Exception:
            continue
        with open("/tmp/_cap_gap.json", "w", encoding="utf-8") as f:
            json.dump([{"id": 0, "ast": ast, "inputs": [{"a": 1}, [1, 2], "s"]}], f, ensure_ascii=False)
        out = subprocess.run(["node", RUNNER, "/tmp/_cap_gap.json"], capture_output=True, text=True)
        if out.returncode != 0:
            continue
        try:
            runs = json.loads(out.stdout)[0].get("runs", [])
        except Exception:
            continue
        if any(x.get("ok") for x in runs):
            closed.append(g)

    print("CAPABILITY %s" % ("PASS" if not fails and not parse_fail else "FAIL"))
    print("  声明语法族: %d ｜ 用例: %d ｜ 一致: %d ｜ 差异: %d ｜ 解析失败: %d"
          % (len(meta), total, ok, len(fails), len(parse_fail)))
    print("  known_gaps（jq 能跑、本运行时未实现）: %d 族" % len(mtx.get("known_gaps", [])))
    for e in parse_fail:
        print("   ✗ 解析失败: %s — %s" % (e[0][:70], e[1]))
    for f in fails[:12]:
        print("   ✗ %s" % f[0][:70])
        print("       in=%s" % json.dumps(f[1], ensure_ascii=False)[:90])
        print("       期望=%s" % json.dumps(f[2], ensure_ascii=False)[:90])
        print("       实得=%s" % json.dumps(f[3], ensure_ascii=False)[:90])
    if len(fails) > 12:
        print("   ... 共 %d 条差异" % len(fails))
    if closed:
        print("  ⚠ 以下 known_gaps 已能运行，请挪进 supported 并更新矩阵：")
        for g in closed:
            print("     -", g)
    return 1 if (fails or parse_fail) else 0


if __name__ == "__main__":
    sys.exit(main())
