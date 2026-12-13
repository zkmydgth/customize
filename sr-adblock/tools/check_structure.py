#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模块结构断言（第④层：边界/结构）。

用法: python3 tools/check_structure.py [--module dist/blockAds.sr.module]
退出码 1 = 结构不合格。
"""
import argparse
import os
import re
import sys

SEC_RE = re.compile(r"^\[([^\[\]]+)\]\s*$")


def load(path):
    secs, cur = {}, None
    with open(path, encoding="utf-8") as f:
        raw = f.read().split("\n")
    for line in raw:
        line = line.rstrip("\n")
        m = SEC_RE.match(line)
        if m:
            cur = m.group(1)
            secs.setdefault(cur, [])
            continue
        if cur and line.strip() and not line.lstrip().startswith("#"):
            secs[cur].append(line)
    return secs


def _upstream_candidates():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return [os.path.join(here, "..", ".cache", "upstream.module"),
            "/tmp/upstream.module",
            os.path.join(here, "..", ".cache", "upstream.srmodule")]


def check_tinygif_count(urw):
    """reject-tinygif 条数断言：应与上游的 tiny-gif Map Local 条数一致

    上游条数会波动（2026-12 为 101），写死阈值只留 1 条余量 → 上游一改就误报。
    """
    got = sum(1 for l in urw if l.endswith("reject-tinygif"))
    for path in _upstream_candidates():
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                want = sum(1 for l in f if "data-type=tiny-gif" in l)
        except Exception:
            continue
        if want:
            return (got == want,
                    "reject-tinygif 条数 %d != 上游 tiny-gif %d（Map Local 转换丢失/多出）"
                    % (got, want))
    return (got >= 50, "reject-tinygif 条数异常: %d" % got)


def check_body_rewrite_count(body_rules):
    """Body Rewrite 条数断言：与本次构建产出的规则数一致（不写死，上游会增删）

    基准取 build/body-rewrite.rules（两条流水线都会重新生成它）：
    - 同步流水线用它装配模块
    - 测试流水线也用它装配到 /tmp
    不能用 build/assemble.json：测试流水线把报告写到 /tmp/assemble.json，
    仓库里的 build/assemble.json 是旧值（96），会把新产物（98）误判为不一致。
    """
    rules_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "build", "body-rewrite.rules")
    if os.path.exists(rules_path):
        try:
            with open(rules_path, encoding="utf-8") as f:
                expect = len([l for l in f
                              if l.strip() and not l.strip().startswith("#")])
            if expect:
                return (len(body_rules) == expect,
                        "Body Rewrite 脚本数 %d != 规则源 %d" % (len(body_rules), expect))
        except Exception:
            pass
    return (len(body_rules) >= 90, "Body Rewrite 脚本数异常: %d" % len(body_rules))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="dist/blockAds.sr.module")
    a = ap.parse_args()
    secs = load(a.module)
    fails = []

    def need(cond, msg):
        if not cond:
            fails.append(msg)

    need("Rule" in secs, "缺少 [Rule]")
    need("Script" in secs, "缺少 [Script]")
    need("MITM" in secs, "缺少 [MITM]")
    need("URL Rewrite" in secs, "缺少 [URL Rewrite]")
    need("Map Local" in secs, "缺少 [Map Local]")
    need("Body Rewrite" not in secs, "含 SR 不支持的 [Body Rewrite]")
    need("Header Rewrite" not in secs, "含 SR 不支持的 [Header Rewrite]")

    need(len(secs.get("Rule", [])) > 2000, "Rule 条数异常: %d" % len(secs.get("Rule", [])))
    need(len(secs.get("Script", [])) > 300, "Script 条数异常: %d" % len(secs.get("Script", [])))

    body_rules = [l for l in secs.get("Script", []) if l.startswith("body-rewrite-")]
    # 条数不能写死：上游 Body Rewrite 规则集会增删（2026-12 上游 96 → 98）。
    # 断言「与本次构建产出的规则数一致」，build/assemble.json 缺失时退回下限。
    ok, msg = check_body_rewrite_count(body_rules)
    need(ok, msg)
    need(all("script-path=" in l for l in body_rules), "有脚本行缺 script-path")
    need(all("requires-body=1" in l for l in body_rules), "有脚本行缺 requires-body=1")

    # Script 行内语法：删 argument= 时若按逗号截断，会残留 "…{{{x}}}]" 这类垃圾，
    # 条数仍然正确、所有计数检查都过，但该条脚本在 SR 里加载失败 → 静默失效
    junk = [l for l in secs.get("Script", []) if "}}" in l]
    need(not junk, "Script 段含 argument= 残留垃圾: %d 条，例: ...%s"
         % (len(junk), junk[0][-48:] if junk else ""))
    malformed = [l for l in secs.get("Script", []) if not re.match(r"^[^=]+ = .+$", l)]
    need(not malformed, "Script 段行格式异常: %d 条" % len(malformed))

    mitm = " ".join(secs.get("MITM", []))
    need("hostname" in mitm, "MITM 缺 hostname")
    # %APPEND% 是模块追加到全局 MITM 的必要语法，但必须恰好一次且在最前
    _app = mitm.lower().count("%append%")
    need(_app <= 1, "MITM 里 %%APPEND%% 出现 %d 次（应为 1，重复会导致域名解析错乱）" % _app)
    if _app == 1:
        need(mitm.lower().index("%append%") < mitm.lower().index("gab.122.gov.cn")
             if "gab.122.gov.cn" in mitm.lower() else True,
             "MITM 的 %APPEND% 不在行首")
    need("%insert%" not in mitm.lower(), "MITM 仍含 %INSERT%")
    hosts = []
    for l in secs.get("MITM", []):
        if l.lower().startswith("hostname"):
            hosts = [re.sub(r"^%(APPEND|INSERT)%\s*", "", h.strip(), flags=re.I)
                     for h in l.split("=", 1)[1].split(",") if h.strip()]
            hosts = [h for h in hosts if h]
    need(len(hosts) > 800, "MITM hostname 过少: %d" % len(hosts))
    need(len(set(hosts)) == len(hosts), "MITM hostname 有重复")
    need(not any(" " in h for h in hosts), "MITM hostname 含空格（解析失败）")

    # Rule 段不得出现 Map Local / URL Rewrite 语法（放错段 = 规则不生效）
    misplaced = [l for l in secs.get("Rule", [])
                 if "data-type=" in l or " status-code=" in l or l.endswith(" - reject")]
    need(not misplaced, "Rule 段含其他段语法（放错段）: %d 条，例: %s"
         % (len(misplaced), misplaced[0][:60] if misplaced else ""))

    # Map Local 段不得出现纯 Rule 语法（只有 TYPE,value,policy 三段且无 data-type）
    bad_ml = [l for l in secs.get("Map Local", [])
              if "data-type=" not in l and l.count(",") == 2]
    need(not bad_ml, "Map Local 段疑似混入 Rule 语法: %d 条" % len(bad_ml))

    urw = secs.get("URL Rewrite", [])
    # reject-tinygif 条数不能写死（上游 101 条，余量只有 1 条就会误报）：
    # 基准取上游模块里的 tiny-gif Map Local 条数；找不到上游时退回宽松下限。
    ok, msg = check_tinygif_count(urw)
    need(ok, msg)

    if fails:
        print("STRUCTURE FAIL:")
        for f in fails:
            print("  -", f)
        return 1
    print("STRUCTURE PASS: Rule=%d Script=%d BodyRewrite=%d MITM=%d URLRewrite=%d"
          % (len(secs["Rule"]), len(secs["Script"]), len(body_rules), len(hosts), len(urw)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
