#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产物回归检测：与上次基线比，掉了要报警（静默丢失），涨了要提示（只增不减）。

背景（2026-12-13 审计）：
  · 上游规则集增删会同时打到「运行时能力」和「写死的条数断言」两处；
  · 产物 11 月 524KB → 12 月 536KB，只增不减，没有下限保护。
  · 「某类规则突然少了一半」是最危险的故障（用户会看到规则失效但没人报错）。

判据：
  少于基线 2%   → FAIL（疑似上游结构变化 / 转换器丢规则）
  多于基线 8%   → WARN（体积/条数膨胀，提示清理）
  其余          → OK

基线文件 tools/baselines.json（随发布更新）。
用法: python3 tools/check_regression.py [--baseline tools/baselines.json]
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

METRICS = [
    ("rule", "Rule", 0.02, 0.08),
    ("urlrewrite", "URL Rewrite", 0.02, 0.08),
    ("script", "Script", 0.02, 0.08),
    ("mitm", "MITM", 0.02, 0.08),
    ("maplocal", "Map Local", 0.02, 0.08),
]


def count_sections(path):
    secs, cur = {}, None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("[") and line.endswith("]"):
                cur = line[1:-1].strip().lower()
                secs.setdefault(cur, [])
                continue
            if cur is None:
                continue
            s = line.strip()
            if s and not s.startswith("#"):
                secs[cur].append(s)
    # MITM 段是单行 hostname = a,b,c... → 按主机数计
    mitm = secs.get("mitm", [])
    if mitm:
        hosts = []
        for l in mitm:
            v = l.split("=", 1)[1] if "=" in l else l
            hosts += [h.strip() for h in v.split(",") if h.strip()]
        secs["mitm"] = hosts
    return secs


def main():  # noqa: C901
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="dist/all-in-one.srmodule")
    ap.add_argument("--baseline", default=os.path.join(HERE, "baselines.json"))
    ap.add_argument("--write-baseline", action="store_true",
                    help="用当前产物更新基线（发布时用）")
    ap.add_argument("--date", default="", help="基线日期（写入时记录）")
    args = ap.parse_args()

    base_date = args.date or ""
    if not os.path.exists(args.module):
        print("REGRESSION SKIP: %s 不存在" % args.module)
        return 0
    secs = count_sections(args.module)
    now = {}
    for key, name, _lo, _hi in METRICS:
        now[key] = len(secs.get(name.lower(), []))

    mod_key = os.path.basename(args.module)
    if args.write_baseline:
        base = {"modules": {}, "date": base_date}
        if os.path.exists(args.baseline):
            with open(args.baseline, encoding="utf-8") as f:
                base = json.load(f)
        base.setdefault("modules", {})
        base["modules"][mod_key] = {"counts": now, "bytes": os.path.getsize(args.module)}
        base["date"] = base_date
        with open(args.baseline, "w", encoding="utf-8") as f:
            json.dump(base, f, ensure_ascii=False, indent=1)
        print("BASELINE 已更新 [%s]: %s" % (mod_key, json.dumps(now, ensure_ascii=False)))
        return 0

    if not os.path.exists(args.baseline):
        print("REGRESSION SKIP: 基线 %s 不存在（首次发布前跳过）" % args.baseline)
        return 0
    with open(args.baseline, encoding="utf-8") as f:
        base = json.load(f)
    modules = base.get("modules", {})
    if mod_key not in modules:
        print("REGRESSION SKIP: 基线里没有 %s 的记录（用 --write-baseline 补）" % mod_key)
        return 0
    was = modules[mod_key].get("counts", {})

    fails, warns = [], []
    for key, name, lo, hi in METRICS:
        old = was.get(key)
        cur = now.get(key)
        if not old:
            continue
        delta = (cur - old) / float(old)
        if delta < -lo:
            fails.append("%s %d → %d（%.1f%%，疑似丢规则）" % (name, old, cur, delta * 100))
        elif delta > hi:
            warns.append("%s %d → %d（+%.1f%%，体积膨胀）" % (name, old, cur, delta * 100))

    print("REGRESSION 产物回归检测")
    print("  当前: %s" % json.dumps(now, ensure_ascii=False))
    print("  基线: %s（%s）" % (json.dumps(was, ensure_ascii=False), base.get("date", "?")))
    for w in warns:
        print("  ⚠ %s" % w)
    for f in fails:
        print("::error::%s" % f)
    if fails:
        print("::error::处理：确认是上游结构变化还是转换器丢规则；若是前者，"
              "同步更新 tools/baselines.json；若是后者，必须修转换器")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
