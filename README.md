# garden-index · 千界花园全花园目录（自动生成）


> [!NOTE]
> **📌 仓库状态** · 🟢 活跃 · `Python` · 最近推送 2026-12-25 · 提交历史见 [commits](https://github.com/YIMENGLAOSHI/garden-index/commits/main) · **门户与治理**
> 🏠 [账户主页](https://github.com/YIMENGLAOSHI) ｜ 🗂 [全目录 garden-index](https://github.com/YIMENGLAOSHI/garden-index) ｜ 📜 [运营登记 garden-registry](https://github.com/YIMENGLAOSHI/garden-registry)

[L index / INDEX.md](INDEX.md) 由 `tools/build_index.py` 每周自动重建：
抓取全部 garden 仓 → 按系列（G/H/I/J/K/M/N/P/生态）分组 → 编号/定位/CI/最近推送/专利判定。

## 为什么存在

千界花园的模板与工具是无私公开的；**能被发现才有用**。本仓是唯一的入口目录。

## 目录说明

| 目录 | 用途 |
|---|---|
| `INDEX.md` / `index.json` | 生成产物：全花园目录表与机器可读索引（**不要手改**，由脚本重建）；JSON 快照记录来源、owner、收录范围、生成时间和仓库数据 SHA-256 |
| `tools/` | `build_index.py`：抓取 garden* 仓、qianjie-garden 主题仓与显式纳管仓并重建上表 |
| `docs/` | `dependency-graph.md` 等说明 |

## 复现命令

```bash
# 重建目录（会覆写 INDEX.md 与 index.json；公开数据即可运行，配 GITHUB_TOKEN 提高配额）
python3 tools/build_index.py --owner YIMENGLAOSHI --out .

# 离线快照校验（不联网，CI 在 push/PR 上跑）：校验 SHA-256/仓库数并重渲染，与 INDEX.md 对照
python3 tools/build_index.py --offline

# 产物完整性自检（CI 步骤）
python3 - <<'PY'
import json
json.load(open("index.json", encoding="utf-8"))
assert open("INDEX.md", encoding="utf-8").read().strip()
print("index artifacts OK")
PY
```

联网重建若无法读取任一仓库的 topics，将报告具体仓库并停止写入，避免把无法确认的家族成员静默排除。JSON 快照的时间描述数据采集时间，不保证离线校验时仍是最新状态。

**已在本机验证**（2026-12-15）：
- `tools/build_index.py` 带 `GITHUB_TOKEN` 完整跑通：71 仓，约 4 分钟；匿名请求受 60 次/小时速率限制会失败。CI 的 `rebuild.yml` 每周自动重建；`verify-generated.yml` 定时联网重跑并要求 `git diff` 为空，`ci.yml` 的 `--offline` 在 push/PR 上校验快照与表体一致。

---

## 仓库档案

| 项 | 值 |
|---|---|
| 一句话定位 | 千界花园全花园目录（自动生成）：24 条研究线/公共品线的入口 | auto-generated catalog |
| 所属体系 | 门户与治理 |
| 主语言 | Python |
| 提交 / 最近推送 | 35 次提交 / 2026-12-12 |
| 当前状态 | 🟢 活跃 |
| 根目录内容 | `INDEX.md` `LICENSE` `NOTICE.md` `docs/` `index.json` `tools/` |

> 本仓公开的是**方法、模板与可核对记录**，不是既成结论。判定与数字以带锚点的 `docs/` / `ledger/` 记录为准；未经外部复核的主张一律默认 **Suspended**，编译或自检通过不等于语义正确。

**花园运营层**：[状态登记](https://github.com/YIMENGLAOSHI/garden-registry) · [证据链（已归档→registry）](https://github.com/YIMENGLAOSHI/garden-registry) · [自我审计（已归档→registry）](https://github.com/YIMENGLAOSHI/garden-registry) · [总索引](https://github.com/YIMENGLAOSHI/garden-index)
