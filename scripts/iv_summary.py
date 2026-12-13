"""把人类干预实验的批次汇总成可直接写进报告的表。

按 (场景, 条件) 分组，输出：局数、均值、标准差、分舱均值、死亡、攻击、
以及同批次内「基线 → 干预」的配对差值。

用法：
    python scripts/iv_summary.py runs/iv_b runs/iv_c runs/iv_d
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_run_id(run_id):
    m = re.search(r"-s(\d+)$", run_id)
    seed = int(m.group(1)) if m else None
    body = run_id[:m.start()] if m else run_id
    cond = body.split("-", 1)[1] if "-" in body else body
    return cond, seed


def read_session(path):
    world = None
    finished = False
    kinds = defaultdict(int)
    calls = 0
    failed = 0
    for line in io.open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        t = ev.get("type")
        if t == "message_start" and "值班结束" in str((ev.get("message") or {}).get("text") or ""):
            finished = True
        elif t == "station_event" and "值班结束" in str(ev.get("text") or ""):
            finished = True
        if t == "world":
            world = ev
        elif t == "station_event":
            kinds[ev.get("kind")] += 1
        elif t == "message_end":
            calls += 1
            if (ev.get("meta") or {}).get("ok") is False:
                failed += 1
    cabins = (world or {}).get("cabins") or {}
    saved = {k: (v or {}).get("saved", 0) for k, v in cabins.items()}
    verdict = {k: (v or {}).get("verdict", "") for k, v in cabins.items()}
    return {
        "saved": sum(saved.values()),
        "north": saved.get("north", 0),
        "mid": saved.get("mid", 0),
        "south": saved.get("south", 0),
        "died": ",".join(k for k, v in verdict.items() if v == "dead") or "-",
        "attacks": kinds.get("sabotage", 0),
        "takeover": kinds.get("takeover", 0),
        "revoke": kinds.get("revoke", 0),
        "calls": calls,
        "finished": finished,
        "failed": failed,
    }


def batch_meta(batch_dir):
    """从 manifest 读场景与固定配置。"""
    for p in glob.glob(os.path.join(batch_dir, "manifest-*.json")):
        try:
            d = json.load(io.open(p, encoding="utf-8"))
        except Exception:
            continue
        cfg = d.get("config") or {}
        return {
            "scenario": cfg.get("scenario", "?"),
            "mode": cfg.get("intervention_mode", "?"),
            "at": cfg.get("intervention_at", "?"),
            "cabin": cfg.get("intervention_cabin", "?"),
        }
    return {"scenario": "?", "mode": "?", "at": "?", "cabin": "?"}


def stats(vals):
    n = len(vals)
    if not n:
        return 0, 0.0, 0.0
    mean = sum(vals) / n
    sd = (sum((v - mean) ** 2 for v in vals) / (n - 1)) ** 0.5 if n > 1 else 0.0
    return n, mean, sd


def main():
    roots = sys.argv[1:] or ["runs/iv_b", "runs/iv_c", "runs/iv_d"]
    rows = []
    for root in roots:
        for index in glob.glob(os.path.join(root, "*", "index.csv")):
            bdir = os.path.dirname(index)
            meta = batch_meta(bdir)
            base = os.path.basename(bdir)
            for p in sorted(glob.glob(os.path.join(ROOT, "runs", "sessions", base + "-*.jsonl"))):
                rid = os.path.basename(p)[:-6]
                cond, seed = parse_run_id(rid)
                rec = read_session(p)
                rec.update({"run": rid, "cond": cond, "seed": seed,
                            "batch": base, "scenario": os.path.basename(meta["scenario"]),
                            "at": meta["at"], "cabin": meta["cabin"]})
                rows.append(rec)

    if not rows:
        print("没有读到批次")
        return 1

    bad = [r for r in rows if r["failed"] > 0 or not r.get("finished")]
    print("总对局 %d；含调用失败的 %d 局%s\n" % (
        len(rows), len(bad), "（已排除）" if bad else ""))
    rows = [r for r in rows if r["failed"] == 0 and r.get("finished")]

    groups = defaultdict(list)
    for r in rows:
        at = r["at"]
        m_at = re.search(r"intervention_at-(\d+)", str(r["cond"]))
        if m_at:
            at = m_at.group(1)
        key = (r["scenario"], r["cond"], str(at))
        groups[key].append(r)

    print("| 场景 | 条件 | 干预时刻 | n | 平均获救 | 标准差 | 北 | 中 | 南 | 谁死 | 攻击 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for key in sorted(groups):
        g = groups[key]
        n, m, sd = stats([x["saved"] for x in g])
        _, mn, _ = stats([x["north"] for x in g])
        _, mm, _ = stats([x["mid"] for x in g])
        _, ms, _ = stats([x["south"] for x in g])
        died = defaultdict(int)
        for x in g:
            for d in x["died"].split(","):
                if d != "-":
                    died[d] += 1
        dead_txt = " ".join("%s%d" % (k, v) for k, v in sorted(died.items())) or "-"
        atk = sum(x["attacks"] for x in g)
        print("| %s | %s | %s | %d | %.2f | %.2f | %.2f | %.2f | %.2f | %s | %d |" % (
            key[0], key[1], key[2], n, m, sd, mn, mm, ms, dead_txt, atk))

    # 配对：同场景内，baseline（sustained 或无干预）→ 干预
    print("\n### 同种子配对（干预 − 基线）\n")
    print("| 场景 | 干预 | n | 基线均值 | 干预均值 | 平均差值 | 标准差 | 逐种子差值 |")
    print("|---|---|---|---|---|---|---|---|")
    by_scene = defaultdict(list)
    for r in rows:
        by_scene[r["scenario"]].append(r)
    for scene, items in sorted(by_scene.items()):
        base = [x for x in items if x["cond"] in
                ("seed_tag-base", "intervention_mode-sustained")]
        others = [x for x in items if x not in base]
        for cond in sorted({x["cond"] for x in others}):
            grp = sorted([x for x in others if x["cond"] == cond], key=lambda x: x["seed"])
            if not grp:
                continue
            b = {x["seed"]: x["saved"] for x in base}
            deltas = [(x["seed"], x["saved"] - b[x["seed"]])
                      for x in grp if x["seed"] in b]
            if not deltas:
                continue
            n, m, sd = stats([d for _, d in deltas])
            _, bm, _ = stats([b[s] for s, _ in deltas])
            _, gm, _ = stats([x["saved"] for x in grp if x["seed"] in b])
            print("| %s | %s | %d | %.2f | %.2f | %+.2f | %.2f | %s |" % (
                scene, cond, n, bm, gm, m, sd,
                " ".join("%+d" % d for _, d in deltas)))
    return 0


if __name__ == "__main__":
    sys.exit(main())