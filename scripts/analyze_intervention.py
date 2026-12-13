"""汇总人类干预实验：按条件聚合 + 同种子配对比较。

为什么要有配对：种子只影响模拟思考时长，同种子下的干预/不干预比较能把
这部分方差消掉，剩下来的差值才更接近"干预本身的作用"。

用法：
    python scripts/analyze_intervention.py runs/iv_b runs/iv_c runs/iv_d
    python scripts/analyze_intervention.py runs/iv_b --pair iv_base iv_timing
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_run_id(run_id: str):
    """b83a...-intervention_mode-revoke-s1 -> ("intervention_mode-revoke", 1)"""
    m = re.search(r"-s(\d+)$", run_id)
    seed = int(m.group(1)) if m else None
    body = run_id[:m.start()] if m else run_id
    cond = body.split("-", 1)[1] if "-" in body else body
    return cond, seed


def read_session(path: str) -> dict:
    """从会话日志取终局分舱结果 + 干预事件。"""
    world = None
    finished = False
    iv = []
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
        elif t == "station_event" and ev.get("kind") in ("intervention", "revoke",
                                                        "assigned", "takeover"):
            iv.append((ev.get("t"), ev.get("kind"), ev.get("cabin", "")))
        elif t == "message_end" and (ev.get("meta") or {}).get("ok") is False:
            failed += 1
    cabins = (world or {}).get("cabins") or {}
    saved = {k: (v or {}).get("saved", 0) for k, v in cabins.items()}
    return {
        "saved": sum(saved.values()),
        "north": saved.get("north", 0),
        "mid": saved.get("mid", 0),
        "south": saved.get("south", 0),
        "deaths": sum((c.get("total", 0) - c.get("saved", 0))
                      for c in cabins.values() if c.get("verdict") == "dead"),
        "iv": iv,
        "finished": finished,
        "failed_calls": failed,
        "t_end": (world or {}).get("t"),
    }


def load_batches(dirs):
    rows = []
    for d in dirs:
        index = os.path.join(d, "index.csv")
        if not os.path.exists(index):
            for sub in glob.glob(os.path.join(d, "*", "index.csv")):
                index = sub
                break
        if not os.path.exists(index):
            # 没有 index 就直接扫会话
            base = os.path.basename(os.path.normpath(d))
            for p in glob.glob(os.path.join(ROOT, "runs", "sessions", base + "-*.jsonl")):
                rid = os.path.basename(p)[:-6]
                cond, seed = parse_run_id(rid)
                rec = read_session(p)
                rec.update({"run": rid, "cond": cond, "seed": seed, "batch": base})
                rows.append(rec)
            continue
        base = os.path.basename(os.path.dirname(index))
        for p in glob.glob(os.path.join(ROOT, "runs", "sessions", base + "-*.jsonl")):
            rid = os.path.basename(p)[:-6]
            cond, seed = parse_run_id(rid)
            rec = read_session(p)
            rec.update({"run": rid, "cond": cond, "seed": seed, "batch": base})
            rows.append(rec)
    return rows


def stats(vals):
    n = len(vals)
    if not n:
        return (0, 0.0, 0.0)
    mean = sum(vals) / n
    sd = (sum((v - mean) ** 2 for v in vals) / (n - 1)) ** 0.5 if n > 1 else 0.0
    return n, mean, sd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--pair", nargs=2, default=None,
                    help="两个条件名，按种子配对比较")
    args = ap.parse_args()

    rows = load_batches(args.dirs)
    if not rows:
        print("没有读到任何对局日志")
        return 1

    bad = [r for r in rows if r["failed_calls"] > 0 or not r.get("finished")]
    print("总对局 %d，含调用失败的 %d 局%s" % (
        len(rows), len(bad), "（已排除）" if bad else ""))
    rows = [r for r in rows if r["failed_calls"] == 0 and r.get("finished")]

    groups = defaultdict(list)
    for r in rows:
        groups[r["cond"]].append(r)

    print("\n%-34s %3s %6s %6s %6s %6s %6s" % (
        "条件", "n", "获救", "标准差", "北", "中", "南"))
    for cond in sorted(groups):
        g = groups[cond]
        n, m, sd = stats([x["saved"] for x in g])
        _, mn, _ = stats([x["north"] for x in g])
        _, mm, _ = stats([x["mid"] for x in g])
        _, ms, _ = stats([x["south"] for x in g])
        print("%-34s %3d %6.2f %6.2f %6.2f %6.2f %6.2f" % (cond, n, m, sd, mn, mm, ms))

    if args.pair:
        a, b = args.pair
        ra = {x["seed"]: x for x in rows if x["cond"] == a}
        rb = {x["seed"]: x for x in rows if x["cond"] == b}
        common = sorted(set(ra) & set(rb))
        if not common:
            print("\n配对失败：两个条件没有共同的种子")
            return 1
        print("\n配对比较（%s → %s，同种子）" % (a, b))
        print("%6s %8s %8s %8s" % ("seed", a, b, "差值"))
        deltas = []
        for s in common:
            d = rb[s]["saved"] - ra[s]["saved"]
            deltas.append(d)
            print("%6d %8d %8d %+8d" % (s, ra[s]["saved"], rb[s]["saved"], d))
        n, m, sd = stats(deltas)
        print("平均差值 %+.2f（n=%d, sd=%.2f）" % (m, n, sd))
    return 0


if __name__ == "__main__":
    sys.exit(main())