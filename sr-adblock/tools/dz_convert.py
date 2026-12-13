#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 deezertidal/shadowrocket-rules 的 270 个单 App 模块合并成一个 SR 模块。

用法:
  python3 tools/dz_convert.py <仓库modules目录> <输出.srmodule> [--raw-url URL]

规则:
  - 段名大小写/尾空格归一（仓库里有 [mitm] [Mitm] "[MITM] " 等变体）
  - 丢弃 SR 不支持的段（Header Rewrite / Body Rewrite）
  - [MITM] 去掉 %APPEND%/%INSERT%，忽略 - 开头的排除项
  - [Script] 删掉 script-update-interval（SR 不认），按整行去重
  - [Rule] / [URL Rewrite] 去重，保持首次出现顺序
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import repair  # noqa: E402

SEC_RE = re.compile(r"^\[([^\]]+)\]\s*$")
UNLOCK_RE = re.compile(r"解锁|破解|会员|vip|premium|专业版|订阅|内购|高级版|unlock|crack", re.I)
AD_RE = re.compile(r"去广告|广告|净化|屏蔽|开屏|block|\bad\b|adblock", re.I)


def classify(path):
    """按 #!name / #!desc 判断模块类型：unlock / ad / other"""
    name = desc = ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            t = line.strip()
            if t.startswith("#!name="):
                name = t[7:]
            elif t.startswith("#!desc="):
                desc = t[7:]
            elif t.startswith("#") or not t:
                continue
            elif t.startswith("["):
                break
    text = name + " " + desc
    u = bool(UNLOCK_RE.search(text))
    a = bool(AD_RE.search(text))
    if u:
        return "unlock", name, desc      # 含解锁即归解锁（both 也算）
    if a:
        return "ad", name, desc
    return "other", name, desc
DROP_SEC = {"header rewrite", "body rewrite", "general"}
KEEP = {"rule", "url rewrite", "map local", "script", "mitm"}

# 过宽规则黑名单：某些单 App 模块为保证自身彻底去广告，会拒绝整片域名，
# 但同一批域名被抖音/红果短剧/今日头条等共用，会连带打死它们的基础服务。
# 2026-11-08 实测：fanqie.module 的这两条让红果短剧视频无法加载
#   zijieapi 命中 2225 次（含 gecko5 资源包、polaris 配置）
#   bytedance 命中 128 次（含 pitaya 配置中心）
# 上游 fmz200 没有这么写（它用 13 条精确 AND 规则），所以这里过滤掉。
# MITM 黑名单：Apple 服务对证书链校验极严，解密后必然卡住。
# 2026-11-08 实测：testflight.apple.com 被 startingad.module MITM 后，TestFlight 一直转菊花。
# 注意 buy.itunes.apple.com / itunes.apple.com **不能**移除——有 19 条 App 解锁脚本依赖它们。
MITM_BLOCK = {
    "testflight.apple.com",
    # 2026-11-08：字节 SDK 域名有 SSL Pinning，MITM 后握手失败
    # （日志 199 次 "mitm ssl handshake i.snssdk.com error => A verify action has failed"）
    # 导致红果短剧/抖音/头条的播放器无法初始化。这些通配只服务 1 条皮皮虾去广告脚本，
    # 代价不对等，直接移除。
    "*.snssdk.com",
    "snssdk.com",
    "*.pstatp.com",
    "*.pstatp.com.*",
    "*.pangolin-sdk-toutiao.*",
}

WIDE_BLOCK = {
    "DOMAIN-SUFFIX,bytedance.com",
    "DOMAIN-KEYWORD,zijieapi",
}
SEC_NAME = {"rule": "Rule", "url rewrite": "URL Rewrite", "map local": "Map Local",
            "script": "Script", "mitm": "MITM"}


def clean_script(line):
    # 旧版位置参数格式（`http-response <pattern> requires-body=1,...`）没有名称段，
    # 不能走下面的「名称=type」规范化——否则会把 `requires-body=1` 改成
    # `requires-body = 1`，SR 解析失败（2026-11-07 实测 6 条微博脚本受影响）
    if re.match(r"^http-(request|response)\s", line.strip()):
        return _fix_script_url(line)
    # 规范「名称=type」为「名称 = type」
    # 注意名称可能含空格（如 `AI Remove Background-Collart=type=...`），
    # 所以不能要求名称无空格，只需匹配到第一个 `=`
    line = re.sub(r"^([^=]+?)\s*=\s*", r"\1 = ", line, count=1)
    line = re.sub(r",?\s*script-update-interval=[^,]*", "", line)
    line = re.sub(r",?\s*argument=[^,]*", "", line)
    line = re.sub(r"requires-body=(true|1)\b", "requires-body=1", line, flags=re.I)
    line = re.sub(r",\s*,", ",", line)
    return _fix_script_url(line.rstrip(" ,"))


def _fix_script_url(line):
    """github.com/<o>/<r>/raw/... → raw 直链（会 302，SR 是否跟随不确定）

    2026-12-13 审计发现：主模块走 convert.py（已调用 repair.fix_script_url），
    但 dz 来源的 19 条脚本仍指向 github.com（302），两处逻辑漂移。
    """
    try:
        from repair import fix_script_url
    except Exception:
        return line
    new, _ch, _why = fix_script_url(line)
    return new


ALLOW_ACTION = ("reject", "reject-200", "reject-img", "reject-dict", "reject-tinygif")


LEGACY_RE = re.compile(r"^(http-(?:request|response))\s+(\S+)\s+(.+)$")


def clean_legacy_script(line, idx, stats):
    """旧版 Surge 位置参数语法 -> key=value

    `http-response <pattern> requires-body=1,max-size=0,script-path=...`
      -> `legacy-NN = type=http-response, pattern=<pattern>, requires-body=1, ...`
    """
    m = LEGACY_RE.match(line.strip())
    if not m:
        return None
    typ, pat, rest = m.group(1), m.group(2), m.group(3)
    if "script-path=" not in rest:
        return None
    fields = [x.strip() for x in rest.split(",") if x.strip()]
    if not any(f.startswith("type=") for f in fields):
        fields.insert(0, "type=" + typ)
    if not any(f.startswith("pattern=") for f in fields):
        fields.insert(1, "pattern=" + pat)
    stats["legacy_script_converted"] += 1
    return "legacy-%02d = %s" % (idx, ", ".join(fields))


def clean_url_rewrite(line, stats):
    """规范化 URL Rewrite；只保留拦截类，丢弃跳转类。

    - `pattern - reject`  -> `pattern reject`（去掉 Surge 的空 replacement 占位）
    - 302/307/header       -> 丢弃（这些是搜索引擎跳转/UA 改写，不是「解锁」，
                              合并进来会改变用户的搜索行为）
    - 误写进本段的脚本 URL -> 丢弃
    - 其他无法解析的       -> 丢弃并计数（绝不静默进产物）
    """
    t = line.strip()
    if re.match(r"^https?://\S+\.js$", t):
        stats["urw_script_url"] += 1
        return None
    m = re.match(r"^(.+?)\s+-\s+(reject[\w-]*|302|307|header)$", t)
    if m:
        pat, act = m.group(1), m.group(2)
    else:
        m = re.match(r"^(.+?)\s+(reject[\w-]*|302|307|header)$", t)
        if not m:
            stats["urw_bad"] += 1
            return None
        pat, act = m.group(1), m.group(2)
    if act not in ALLOW_ACTION:
        stats["urw_redirect_dropped"] += 1
        return None
    return pat + " " + act


def parse(path, out, stats):  # noqa: C901
    cur = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()
    for raw in lines:
        t = raw.strip()
        if not t:
            continue
        m = SEC_RE.match(t)
        if m:
            name = m.group(1).strip().lower()
            cur = name if name in KEEP else ("DROP" if name in DROP_SEC else None)
            if cur is None:
                stats["unknown_sections"].add(name)
            continue
        if cur is None or t.startswith("#"):
            continue
        if cur == "DROP":
            stats["dropped"] += 1
            continue

        if cur == "mitm":
            if "hostname" not in t.lower():
                continue
            v = t.split("=", 1)[1] if "=" in t else t
            v = re.sub(r"%APPEND%|%INSERT%", "", v, flags=re.I)
            for h in v.split(","):
                # 统一走 repair.fix_hostname（去 %APPEND%/空白/大小写/重复点/尾点），
                # 避免与 convert.py 的清洗口径漂移（2026-12-13 审计：同一逻辑两份实现必然漂移）
                h = repair.fix_hostname(h)[0]
                if not h or h.startswith("-"):      # SR 不支持负号排除
                    if h.startswith("-"):
                        stats["mitm_negated"].append(h)
                    continue
                if " " in h or "=" in h:
                    continue
                if re.search(r":0$", h):
                    stats["mitm_port0"] += 1
                    continue
                if h.lower() in MITM_BLOCK:
                    stats["mitm_blocked"] = stats.get("mitm_blocked", 0) + 1
                    continue
                out["mitm"].append(h)
            stats["modules"] += 1
        elif cur == "script":
            line = clean_script(t)
            if "type=" not in line or "script-path=" not in line:
                conv = clean_legacy_script(line, stats["legacy_idx"], stats)
                if conv:
                    stats["legacy_idx"] += 1
                    out["script"].append(conv)
                else:
                    # 模块里的 /* */ 说明文字或无法识别的内容
                    stats["script_no_path"] += 1
                continue
            out["script"].append(line)
        elif cur == "url rewrite":
            # 与主模块 Map Local(空对象) 冲突的 reject：URL Rewrite 优先级更高，
            # 会掐断连接让 App 回退缓存广告配置。删掉后由 Map Local 返回 {}。
            if t.strip().endswith("reject") and (
                    ("zhihu" in t and "commercial_api" in t and "www" not in t)
                    or ("douban" in t and "app_ads" in t)):
                stats["urw_conflict_reject_dropped"] = stats.get("urw_conflict_reject_dropped", 0) + 1
                continue
            c = clean_url_rewrite(t, stats)
            if c:
                out[cur].append(c)
        elif cur in ("rule", "map local"):
            key = ",".join(t.split(",")[:2]).strip()
            if cur == "rule" and key in WIDE_BLOCK:
                stats["wide_blocked"] = stats.get("wide_blocked", 0) + 1
                continue
            out[cur].append(t)


def main():  # noqa: C901
    ap = argparse.ArgumentParser()
    ap.add_argument("srcdir")
    ap.add_argument("dst")
    ap.add_argument("--raw-url", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--filter", choices=["all", "unlock", "ad"], default="all",
                    help="只合并指定类别；unlock=解锁/破解，ad=纯去广告")
    a = ap.parse_args()

    files = sorted(f for f in os.listdir(a.srcdir) if f.endswith((".module", ".sgmodule")))
    out = {"rule": [], "url rewrite": [], "map local": [], "script": [], "mitm": []}

    stats = {"modules": 0, "dropped": 0, "script_no_path": 0,
             "mitm_negated": [], "unknown_sections": set(),
             "urw_script_url": 0, "urw_bad": 0,
             "urw_redirect_dropped": 0,
             "legacy_script_converted": 0, "legacy_idx": 0, "mitm_port0": 0}

    if not files:
        raise SystemExit("ERROR: %s 里没有任何 .module/.sgmodule" % a.srcdir)

    picked, kinds = [], {"unlock": 0, "ad": 0, "other": 0}
    for f in files:
        path = os.path.join(a.srcdir, f)
        kind, _, _ = classify(path)
        kinds[kind] += 1
        if a.filter == "all" or kind == a.filter:
            picked.append(path)
    if not picked:
        raise SystemExit("ERROR: 过滤 %s 后没有模块（统计: %s）" % (a.filter, kinds))

    for path in picked:
        parse(path, out, stats)

    # 去重（保序）
    def dedupe(seq):
        seen, res = set(), []
        for x in seq:
            k = re.sub(r"\s+", " ", x).strip()
            if k not in seen:
                seen.add(k)
                res.append(x)
        return res

    if not out["script"] and not out["url rewrite"]:
        raise SystemExit("ERROR: 没解析出任何脚本/改写规则，疑似目录结构变化")
    rule = dedupe(out["rule"])
    urw = dedupe(out["url rewrite"])
    ml = dedupe(out["map local"])
    script = dedupe(out["script"])
    mitm = sorted({h for h in out["mitm"]}, key=str.lower)

    # 脚本/改写规则引用的域名必须进 MITM，否则规则匹配不到完整 URL
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from repair import hosts_of_pattern
    _ref = set()
    for _l in script + urw:
        _m = re.search(r"\bpattern=([^,]+)", _l) or re.match(r"^(\S+)\s", _l)
        if not _m:
            continue
        for _h in hosts_of_pattern(_m.group(1)):
            _hl = _h.lower()
            if not re.fullmatch(r"[a-z0-9]([a-z0-9\-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9\-]*[a-z0-9])?)+", _hl):
                continue
            if len(_hl.rsplit(".", 1)[-1]) < 2:
                continue
            _ref.add(_hl)
    _add = sorted(_ref - set(mitm))
    if _add:
        mitm = sorted(set(mitm) | set(_add), key=str.lower)
        stats["mitm_coverage_added"] = len(_add)

    lines = []
    label = {"unlock": "解锁/破解", "ad": "去广告", "all": "全部"}[a.filter]
    title = "SR 去广告合集（deezertidal）" if a.filter == "ad" else "SR App 解锁合集（deezertidal）"
    lines.append("#!name=" + title)
    lines.append(
        "#!desc=由 deezertidal/shadowrocket-rules 的 %d 个单 App 模块（类别: %s）自动合并："
        "脚本 %d 条、URL Rewrite %d 条、MITM %d 个域名。Header Rewrite 已剔除（SR 不支持）。"
        % (len(picked), label, len(script), len(urw), len(mitm)))
    lines.append("#!author=deezertidal (modules) · sr-adblock (converter)")
    lines.append("#!system=ios")
    lines.append("#!category=工具")
    lines.append("#!tag=" + ("去广告" if a.filter == "ad" else "解锁"))
    if a.raw_url:
        lines.append("#!raw-url=" + a.raw_url)
    lines.append("")
    lines.append("# ============================================================")
    lines.append("#  合并统计: 模块 %d ｜ Rule %d ｜ URL Rewrite %d ｜ Script %d ｜ MITM %d"
                 % (len(picked), len(rule), len(urw), len(script), len(mitm)))
    lines.append("# ============================================================")
    lines.append("")

    def block(title, seq):
        if not seq:
            return
        lines.append("[%s]" % title)
        lines.extend(seq)
        lines.append("")

    block("Rule", rule)
    block("URL Rewrite", urw)
    block("Map Local", ml)
    block("Script", script)
    if mitm:
        lines.append("[MITM]")
        lines.append("hostname = " + ",".join(mitm))
        lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(a.dst)), exist_ok=True)
    with open(a.dst, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines).rstrip() + "\n")

    rep = {"modules": len(picked), "filter": a.filter, "kinds": kinds, "rule": len(rule), "url_rewrite": len(urw),
           "map_local": len(ml), "script": len(script), "mitm": len(mitm),
           "dropped_lines": stats["dropped"], "script_without_path": stats["script_no_path"],
           "mitm_negated_ignored": len(stats["mitm_negated"]),
           "urw_script_url_dropped": stats["urw_script_url"],
           "urw_unparsable_dropped": stats["urw_bad"],
           "urw_redirect_dropped": stats["urw_redirect_dropped"],
           "legacy_script_converted": stats["legacy_script_converted"],
           "mitm_port0_dropped": stats["mitm_port0"],
           "mitm_coverage_added": stats.get("mitm_coverage_added", 0),
           "unknown_sections": sorted(stats["unknown_sections"]),
        "wide_blocked": stats.get("wide_blocked", 0),
        "mitm_blocked": stats.get("mitm_blocked", 0),
           "bytes": os.path.getsize(a.dst)}
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
