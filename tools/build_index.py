# -*- coding: utf-8 -*-
"""全花园自动目录构建器。

抓取 owner 名下全部 garden 前缀仓库，输出 INDEX.md（按系列分组的目录表）与 index.json。
公开数据即可运行（无需凭据）；设 GITHUB_TOKEN 可提高速率限制。

两种模式：
- 联网重建（默认）：实取 GitHub 状态，重写 INDEX.md 与 index.json（index.json 即本次快照）。
- 离线校验（--offline）：不联网，用已提交的 index.json 快照重渲染，要求与已提交
  INDEX.md 逐字节一致；只校验「表体与快照/渲染逻辑一致」，不校验实时新鲜度。

用法：python tools/build_index.py [--owner yimeng2026] [--out .] [--offline]
"""
import argparse
import base64
import collections
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
SERIES = {"G": "G 系 · 硬件研究线（已结项）", "H": "H 系 · 协议/软件/模型线",
          "I": "I 系 · 领域推广线", "J": "J 系 · 证据纪律横向铺开",
          "K": "K 系 · 对照/污染/差距/元审计", "M": "M 系 · 方法/公共底座线",
          "N": "N 系 · 验证线", "P": "P 系 · 器件线",
          "药品线": "药品线", "横向基础设施": "横向基础设施"}
ORDER = ["G", "H", "I", "J", "K", "M", "N", "P", "药品线", "横向基础设施", "生态"]
CODE_RE = re.compile(r"^([GHIJKMNP])(\d+(?:-[A-Z]?\d+)?)\b")
# 显式纳管：描述里没有系列编号、也未打 qianjie-garden 主题的仓，按仓名归组；
# 组名与成员同 yimeng2026 首页 GROUPS 保持一致。仓不存在即报错，避免静默漏收。
NAMED_GROUPS = {"drug-line": "药品线",
                "conformance-kit": "横向基础设施",
                "delivery-os": "横向基础设施",
                "fyp109-map": "横向基础设施",
                "scholar-ip-kit": "横向基础设施"}


def _get(url, token=None):
    req = urllib.request.Request(url, headers={"User-Agent": "garden-index",
                                               **({"Authorization": "Bearer " + token}
                                                  if token else {})})
    last = None
    for i in range(14):
        try:
            r = urllib.request.urlopen(req, timeout=90)
            return json.loads(r.read())
        except urllib.error.HTTPError as e:
            # 404 = 资源不存在；409 = 空仓（无任何提交，git/ref 查不到），都按「取不到」处理
            if e.code in (404, 409):
                return None
            last = "HTTP %d" % e.code
            time.sleep(5)
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, str(e)[:60])
            time.sleep(5)
    raise SystemExit("network failed after retries (%s): %s" % (last, req.full_url))


def clean_desc(desc):
    """去编号前缀与「| 千界花园 …」尾缀，压平空白；表格单元由 cell() 负责转义。"""
    d = " ".join((desc or "").split())
    d = re.sub(r"^[A-Z]\d+(?:-[A-Z]?\d+)?\s*(?:\|\s*|\s+)", "", d)
    d = re.sub(r"\s*\|\s*千界花园[^|]*$", "", d)
    return d.strip()


def cell(text):
    return (text or "").replace("|", "\\|")


def fetch_rows(owner, token):
    repos, page = [], 1
    while True:
        batch = _get("%s/users/%s/repos?per_page=100&page=%d" % (API, owner, page), token)
        if not batch:
            break
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    repos_all = list(repos)
    repos = [r for r in repos if r["name"].startswith("garden")]
    # 家族发现：除 garden* 前缀外，纳入带 qianjie-garden 主题的协作仓
    # （TOE-SYLVA 拆分、flora-vcell-audit、urban-rural-cluster-sim、ai-capsule、node-*、PFE 等），
    # 防止总目录漏收家族仓导致各仓自说自话。
    def _in_family(r):
        try:
            t = _get("%s/repos/%s/%s/topics" % (API, owner, r["name"]), token)
            return "qianjie-garden" in (t or {}).get("names", [])
        except Exception:
            return False
    extra = [r for r in repos_all if r["name"] not in {x["name"] for x in repos} and _in_family(r)]
    repos += extra
    have = {r["name"] for r in repos}
    for name in NAMED_GROUPS:
        if name in have:
            continue
        r = _get("%s/repos/%s/%s" % (API, owner, name), token)
        if not r:
            raise SystemExit("显式纳管仓不存在或不可见：%s/%s" % (owner, name))
        repos.append(r)
    seen, uniq = set(), []
    for r in sorted(repos, key=lambda r: r["name"]):
        if r["name"] in seen:
            continue
        seen.add(r["name"])
        uniq.append(r)

    rows = []
    for r in uniq:
        desc = " ".join((r.get("description") or "").split())
        m = CODE_RE.match(desc)
        code = m.group(0) if m else ""
        series = NAMED_GROUPS.get(r["name"]) or (code[:1] if code else "生态")
        title = clean_desc(desc)
        # CI 最近结论（公开仓库的 check-runs）
        sha_r = _get("%s/repos/%s/%s/git/ref/heads/%s" % (API, owner, r["name"],
                                                          r["default_branch"]), token)
        ci = "unknown"
        try:
            sha = sha_r["object"]["sha"]
            cr = _get("%s/repos/%s/%s/commits/%s/check-runs" % (API, owner, r["name"], sha),
                      token)
            runs = cr.get("check_runs", [])
            if runs and all(c["status"] == "completed" for c in runs):
                ci = "success" if all(c["conclusion"] == "success" for c in runs) else "failure"
        except Exception:
            pass
        # 专利判定
        patent = "-"
        for cand in ["patents/专利模板说明.md", "patents/不立专利说明.md"]:
            t = _get("%s/repos/%s/%s/contents/%s" % (API, owner, r["name"],
                                                     urllib.parse.quote(cand, safe="")), token)
            if t is None:
                continue
            try:
                txt = base64.b64decode(t.get("content", "") or "").decode("utf-8", "replace")
                for line in txt.splitlines():
                    if line.startswith("**判定"):
                        patent = line.replace("**", "").replace("判定：", "")[:40]
                        break
            except Exception:
                pass
            if patent != "-":
                break
        rows.append({"repo": "%s/%s" % (owner, r["name"]), "code": code or series,
                     "series": series, "description": desc, "title": title, "ci": ci,
                     "pushed_at": (r.get("pushed_at") or "")[:10], "patent": patent})
    return rows


def render(rows, owner):
    lines = ["# 千界花园 · 全花园目录（自动生成）", "",
             "由 `tools/build_index.py` 自动构建（周定时重建）。"
             "任何人可按此目录找到对应研究线/模板/工具。", ""]
    for s in ORDER:
        grp = [r for r in rows if r["series"] == s]
        if not grp:
            continue
        lines.append("## %s（%d）" % (SERIES.get(s, s), len(grp)))
        lines.append("")
        lines.append("| 仓库 | 编号 | 定位 | CI | 最近推送 | 专利判定 |")
        lines.append("|---|---|---|---|---|---|")
        for r in grp:
            name = r["repo"].split("/")[1]
            link = "[%s](https://github.com/%s)" % (name, r["repo"])
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                link, cell(r["code"]), cell(r["title"][:44]), r["ci"], r["pushed_at"],
                cell(r["patent"])))
        lines.append("")
    lines += ["## 生态与工具仓（非研究线）", ""]
    eco = [r for r in rows if r["series"] == "生态"]
    for r in eco:
        lines.append("- [%s](https://github.com/%s) — %s（CI=%s）" % (
            r["repo"].split("/")[1], r["repo"], r["title"][:60], r["ci"]))
    lines += ["", "---", "",
              "English: this catalog is auto-generated weekly. All repositories are public; "
              "the patent drafts under `patents/` are **open templates** anyone may use for "
              "their own patent applications — this account files no patents and claims no rights.",
              "", "重建：`python tools/build_index.py --owner %s --out .`" % owner, ""]
    return "\n".join(lines)


def summary(rows):
    return json.dumps({"repos": len(rows),
                       "by_series": {s: sum(1 for r in rows if r["series"] == s) for s in ORDER}},
                      ensure_ascii=False)


def offline_check(out, owner):
    rows = json.load(open(os.path.join(out, "index.json"), encoding="utf-8"))
    if not rows:
        raise SystemExit("index.json 快照为空")
    names = [r["repo"] for r in rows]
    dup = sorted(n for n, c in collections.Counter(names).items() if c > 1)
    if dup:
        raise SystemExit("index.json 快照仓库名重复：%s" % dup)
    bad = sorted(set(r["series"] for r in rows) - set(ORDER))
    if bad:
        raise SystemExit("index.json 快照含未定义系列：%s" % bad)
    with open(os.path.join(out, "INDEX.md"), encoding="utf-8") as f:
        current = f.read()
    if render(rows, owner) != current:
        raise SystemExit("INDEX.md 与 index.json 快照重渲染结果不一致，请重跑生成器")
    print(json.dumps({"offline": True, "repos": len(rows)}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", default="yimeng2026")
    ap.add_argument("--out", default=".")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    ap.add_argument("--offline", action="store_true",
                    help="不联网：用已提交 index.json 快照重渲染并要求与 INDEX.md 一致")
    a = ap.parse_args()

    if a.offline:
        offline_check(a.out, a.owner)
        return

    rows = fetch_rows(a.owner, a.token)
    with open(os.path.join(a.out, "INDEX.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(render(rows, a.owner))
    with open(os.path.join(a.out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print(summary(rows))


if __name__ == "__main__":
    main()
