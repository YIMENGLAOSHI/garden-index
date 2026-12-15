# -*- coding: utf-8 -*-
"""全花园自动目录构建器。

抓取 owner 名下全部 garden 前缀仓库，输出 INDEX.md（按系列分组的目录表）与 index.json。
公开数据即可运行（无需凭据）；设 GITHUB_TOKEN 可提高速率限制。
用法：python tools/build_index.py [--owner yimeng2026] [--out .]
"""
import argparse
import base64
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
          "N": "N 系 · 验证线", "P": "P 系 · 器件线"}
ORDER = ["G", "H", "I", "J", "K", "M", "N", "P", "生态"]
CODE_RE = re.compile(r"^([GHIJKMNP])(\d+(?:-[A-Z]?\d+)?)\b")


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
            if e.code == 404:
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", default="yimeng2026")
    ap.add_argument("--out", default=".")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    a = ap.parse_args()

    repos, page = [], 1
    while True:
        batch = _get("%s/users/%s/repos?per_page=100&page=%d" % (API, a.owner, page), a.token)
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
            t = _get("%s/repos/%s/%s/topics" % (API, a.owner, r["name"]), a.token)
            return "qianjie-garden" in (t or {}).get("names", [])
        except Exception:
            return False
    extra = [r for r in repos_all if r["name"] not in {x["name"] for x in repos} and _in_family(r)]
    repos += extra
    seen, uniq = set(), []
    for r in sorted(repos, key=lambda r: r["name"]):
        if r["name"] in seen:
            continue
        seen.add(r["name"])
        uniq.append(r)
    repos = uniq

    rows = []
    for r in repos:
        desc = " ".join((r.get("description") or "").split())
        m = CODE_RE.match(desc)
        code = m.group(0) if m else ""
        series = code[:1] if code else "生态"
        title = clean_desc(desc)
        # CI 最近结论（公开仓库的 check-runs）
        sha_r = _get("%s/repos/%s/%s/git/ref/heads/%s" % (API, a.owner, r["name"],
                                                          r["default_branch"]), a.token)
        ci = "unknown"
        try:
            sha = sha_r["object"]["sha"]
            cr = _get("%s/repos/%s/%s/commits/%s/check-runs" % (API, a.owner, r["name"], sha),
                      a.token)
            runs = cr.get("check_runs", [])
            if runs and all(c["status"] == "completed" for c in runs):
                ci = "success" if all(c["conclusion"] == "success" for c in runs) else "failure"
        except Exception:
            pass
        # 专利判定
        patent = "-"
        for cand in ["patents/专利模板说明.md", "patents/不立专利说明.md"]:
            t = _get("%s/repos/%s/%s/contents/%s" % (API, a.owner, r["name"],
                                                     urllib.parse.quote(cand, safe="")), a.token)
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
        rows.append({"repo": "%s/%s" % (a.owner, r["name"]), "code": code or "生态",
                     "series": series, "description": desc, "title": title, "ci": ci,
                     "pushed_at": (r.get("pushed_at") or "")[:10], "patent": patent})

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
              "", "重建：`python tools/build_index.py --owner %s --out .`" % a.owner, ""]
    open(os.path.join(a.out, "INDEX.md"), "w", encoding="utf-8", newline="\n").write(
        "\n".join(lines))
    jp = os.path.join(a.out, "index.json")
    json.dump(rows, open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"repos": len(rows),
                      "by_series": {s: sum(1 for r in rows if r["series"] == s) for s in ORDER}},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
