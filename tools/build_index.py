# -*- coding: utf-8 -*-
"""全花园自动目录构建器。

抓取 owner 名下全部 garden 前缀仓库，输出 INDEX.md（按系列分组的目录表）与 index.json。
公开数据即可运行（无需凭据）；设 GITHUB_TOKEN 可提高速率限制。

两种模式：
- 联网重建（默认）：实取 GitHub 状态，重写 INDEX.md 与 index.json（index.json 即本次快照）。
- 离线校验（--offline）：不联网，用已提交的 index.json 快照重渲染，要求与已提交
  INDEX.md 逐字节一致；只校验「表体与快照/渲染逻辑一致」，不校验实时新鲜度。

用法：python tools/build_index.py [--owner <当前登录名>] [--out .] [--offline]
    CI 里不要写死登录名：GitHub 会自动提供 $GITHUB_REPOSITORY_OWNER，生成器自己推断。

2026-12-25 修复（本仓曾被清空过一次，记录在此防止复发）：
  - 账号由 `yimeng2026` 改名为 `YIMENGLAOSHI` 后，`/users/yimeng2026/repos` 返回 404
    （GitHub 对用户改名**不做 API 重定向**，网页侧才会 301）。
  - 旧版 `--owner` 默认写死 `yimeng2026`，`fetch_rows` 把空结果原样返回，于是
    **联网重建会把 INDEX.md 写成只剩 5 个显式纳管仓的空目录并提交**——目录表从 129 仓
    跌到 5 仓，且因为 rebuild.yml 每周定时跑，这是一次会自我重复的数据损坏。
  - 修法：`--owner` 缺省改为自动推断；取不到仓库时**报错退出**，绝不写出空目录。
"""
import argparse
import base64
import collections
import datetime
import hashlib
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
SNAPSHOT_SCOPE = ("public garden* repositories, public repositories with the "
                  "qianjie-garden topic, and configured named repositories")


def rows_hash(rows):
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def snapshot_metadata(rows, owner, source="GitHub REST API", generated_at=None):
    if generated_at is None:
        generated_at = (datetime.datetime.now(datetime.timezone.utc)
                        .replace(microsecond=0).isoformat().replace("+00:00", "Z"))
    return {"source": source, "owner": owner, "scope": SNAPSHOT_SCOPE,
            "generated_at": generated_at, "repo_count": len(rows),
            "rows_sha256": rows_hash(rows)}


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
        if batch is None:
            if page == 1:
                break
            raise SystemExit("GitHub 仓库列表第 %d 页返回缺失，未写入索引快照" % page)
        if not isinstance(batch, list):
            raise SystemExit("GitHub 仓库列表第 %d 页格式无效，未写入索引快照" % page)
        if not batch:
            break
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    repos_all = list(repos)
    # 空结果守卫：登录名失效时这里会拿到 []，旧版一路带到渲染，把目录写成空表并提交。
    # 宁可失败，也不要静默产出空目录（空目录看起来"成功"，破坏力更大）。
    if not repos_all:
        user = _get("%s/users/%s" % (API, owner), token)
        if user is None:
            raise SystemExit(
                "取不到 %s 的任何仓库：该登录名在 API 侧不存在——账号很可能已改名。"
                "GitHub 对用户改名不做 API 重定向（网页侧才会 301）。"
                "请用 `gh api /user --jq .login` 或访问 https://github.com/settings/admin "
                "确认当前登录名，再带 --owner <当前登录名> 重跑。" % owner)
        raise SystemExit("取不到 %s 的任何公开仓库（可能全为私有，或 token 无权查看）" % owner)
    repos = [r for r in repos if r["name"].startswith("garden")]
    # 家族发现：除 garden* 前缀外，纳入带 qianjie-garden 主题的协作仓
    # （TOE-SYLVA 拆分、flora-vcell-audit、urban-rural-cluster-sim、ai-capsule、node-*、PFE 等），
    # 防止总目录漏收家族仓导致各仓自说自话。
    def _in_family(r):
        try:
            t = _get("%s/repos/%s/%s/topics" % (API, owner, r["name"]), token)
        except SystemExit as e:
            raise SystemExit("无法读取 %s/%s 的 topics；家族范围无法确认，"
                             "未写入索引快照：%s" % (owner, r["name"], e))
        except Exception as e:
            raise SystemExit("无法读取 %s/%s 的 topics；家族范围无法确认，"
                             "未写入索引快照：%s" % (owner, r["name"], e))
        if not isinstance(t, dict) or not isinstance(t.get("names"), list):
            raise SystemExit("无法读取 %s/%s 的 topics（API 返回缺失或格式无效）；"
                             "家族范围无法确认，未写入索引快照" % (owner, r["name"]))
        return "qianjie-garden" in t["names"]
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
        missing_data = []
        if sha_r is None:
            missing_data.append("default_branch_ref")
        elif not isinstance(sha_r, dict):
            raise SystemExit("branch ref API 返回格式无效：%s/%s" % (owner, r["name"]))
        else:
            sha = (sha_r.get("object") or {}).get("sha")
            if not sha:
                missing_data.append("default_branch_sha")
            else:
                cr = _get("%s/repos/%s/%s/commits/%s/check-runs" % (API, owner, r["name"], sha),
                          token)
                if cr is None:
                    missing_data.append("check_runs")
                elif not isinstance(cr, dict) or not isinstance(cr.get("check_runs"), list):
                    raise SystemExit("check-runs API 返回格式无效：%s/%s" % (owner, r["name"]))
                else:
                    runs = cr["check_runs"]
                    if any(not isinstance(c, dict) or "status" not in c for c in runs):
                        raise SystemExit("check-runs API 数据不完整：%s/%s" % (owner, r["name"]))
                    if runs and all(c["status"] == "completed" for c in runs):
                        if any("conclusion" not in c for c in runs):
                            raise SystemExit("check-runs API 缺少 conclusion：%s/%s" %
                                             (owner, r["name"]))
                        ci = ("success" if all(c["conclusion"] == "success" for c in runs)
                              else "failure")
        # 专利判定
        patent = "-"
        patent_documents_found = False
        for cand in ["patents/专利模板说明.md", "patents/不立专利说明.md"]:
            t = _get("%s/repos/%s/%s/contents/%s" % (API, owner, r["name"],
                                                     urllib.parse.quote(cand, safe="")), token)
            if t is None:
                continue
            patent_documents_found = True
            if not isinstance(t, dict) or not isinstance(t.get("content"), str):
                raise SystemExit("专利说明 API 返回格式无效：%s/%s/%s" %
                                 (owner, r["name"], cand))
            try:
                txt = base64.b64decode(t["content"], validate=True).decode("utf-8", "replace")
            except (ValueError, TypeError) as e:
                raise SystemExit("无法解码专利说明：%s/%s/%s：%s" %
                                 (owner, r["name"], cand, e))
            for line in txt.splitlines():
                if line.startswith("**判定"):
                    patent = line.replace("**", "").replace("判定：", "")[:40]
                    break
            if patent != "-":
                break
        if not patent_documents_found:
            missing_data.append("patent_documents")
        rows.append({"repo": "%s/%s" % (owner, r["name"]), "code": code or series,
                     "series": series, "description": desc, "title": title, "ci": ci,
                     "pushed_at": (r.get("pushed_at") or "")[:10], "patent": patent,
                     "missing_data": missing_data})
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
                       "by_series": {s: sum(1 for r in rows if r["series"] == s) for s in ORDER},
                       "incomplete": [{"repo": r["repo"], "missing_data": r["missing_data"]}
                                      for r in rows if r.get("missing_data")]},
                      ensure_ascii=False)


def offline_check(out, owner):
    snapshot = json.load(open(os.path.join(out, "index.json"), encoding="utf-8"))
    if isinstance(snapshot, list):
        rows = snapshot
    elif isinstance(snapshot, dict):
        metadata = snapshot.get("metadata")
        rows = snapshot.get("repos")
        if not isinstance(metadata, dict) or not isinstance(rows, list):
            raise SystemExit("index.json 快照格式无效：需要 metadata 与 repos")
        if metadata.get("owner") != owner:
            raise SystemExit("index.json 快照 owner 与当前 owner 不一致")
        if metadata.get("repo_count") != len(rows):
            raise SystemExit("index.json 快照 repo_count 与仓库条数不一致")
        actual_hash = rows_hash(rows)
        if metadata.get("rows_sha256") != actual_hash:
            raise SystemExit("index.json 快照 SHA-256 校验失败（记录值：%s；计算值：%s）" %
                             (metadata.get("rows_sha256"), actual_hash))
        for key in ("source", "scope"):
            if not isinstance(metadata.get(key), str) or not metadata[key].strip():
                raise SystemExit("index.json 快照缺少有效的 metadata.%s" % key)
        generated_at = metadata.get("generated_at")
        if generated_at is not None:
            if not isinstance(generated_at, str):
                raise SystemExit("index.json 快照 metadata.generated_at 格式无效")
            try:
                datetime.datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
            except ValueError:
                raise SystemExit("index.json 快照 metadata.generated_at 不是 ISO 8601 时间")
    else:
        raise SystemExit("index.json 快照格式无效：预期对象或旧版数组")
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


def detect_owner(out):
    """推断当前登录名：优先 CI 环境变量，其次从本仓 git remote 解析。

    登录名绝不写死成默认值——账号改名后，写死的默认值会让联网重建产出空目录、
    让 --offline 用旧名渲染链接，两种模式还会彼此不一致。
    """
    env = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if env:
        return env
    import subprocess
    try:
        url = subprocess.run(["git", "-C", out, "config", "--get", "remote.origin.url"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        url = ""
    m = re.search(r"github\.com[:/]([^/]+)/", url)
    return m.group(1) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", default=None,
                    help="GitHub 登录名；缺省时取 $GITHUB_REPOSITORY_OWNER 或 git remote 推断")
    ap.add_argument("--out", default=".")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN")
                    or os.environ.get("GH_TOKEN") or "")
    ap.add_argument("--offline", action="store_true",
                    help="不联网：用已提交 index.json 快照重渲染并要求与 INDEX.md 一致")
    a = ap.parse_args()
    owner = a.owner or detect_owner(a.out)
    if not owner:
        raise SystemExit("无法确定 GitHub 登录名：请传 --owner <当前登录名>，"
                         "或设置 GITHUB_REPOSITORY_OWNER / 保证仓库有 github.com 的 origin")

    if a.offline:
        offline_check(a.out, owner)
        return

    rows = fetch_rows(owner, a.token)
    with open(os.path.join(a.out, "INDEX.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(render(rows, owner))
    with open(os.path.join(a.out, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"metadata": snapshot_metadata(rows, owner), "repos": rows},
                  f, ensure_ascii=False, indent=1)
    print(summary(rows))


if __name__ == "__main__":
    main()
