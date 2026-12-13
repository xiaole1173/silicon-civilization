"""从会话日志恢复逐局的分舱结果与干预明细。

批量 index.csv 只保留标量；分舱获救、干预事件这类嵌套/文本信息在
`runs/sessions/<run_id>.jsonl` 里。这个脚本把它们捞回来，供人工核对。

用法：
    python scripts/analyze_station_runs.py runs/exp_iv/<batch_id>
"""
from __future__ import annotations

import csv
import glob
import io
import json
import os
import sys


def read_log(path: str) -> dict:
    """扫一遍 JSONL：取最后一帧世界状态、干预事件、人类消息。"""
    last_world = None
    interventions = []
    human_texts = []
    calls = 0
    failed = 0
    for line in io.open(path, encoding='utf-8', errors='replace'):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        kind = ev.get("type")
        if kind == "world":
            last_world = ev
        elif kind == "station_event" and ev.get("kind") in ("intervention", "revoke", "assigned"):
            interventions.append(ev)
        elif kind == "message_end":
            calls += 1
            if (ev.get("meta") or {}).get("ok") is False:
                failed += 1
        elif kind == "message_start":
            msg = ev.get("message") or {}
            if msg.get("kind") in ("system", "referee") and "值班主管" in (msg.get("text") or ""):
                human_texts.append(msg.get("text"))
    return {
        "world": last_world,
        "interventions": interventions,
        "human_texts": human_texts,
        "calls": calls,
        "failed": failed,
    }


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    batch_dir = sys.argv[1]
    index = os.path.join(batch_dir, "index.csv")
    rows = []
    if os.path.exists(index):
        with io.open(index, encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    else:
        print("没有 index.csv，改为扫描会话目录")
        rows = [{"run_id": os.path.basename(p)[:-6], "state": "?"}
                for p in glob.glob(os.path.join("runs", "sessions", "*.jsonl"))]

    out = []
    for r in rows:
        rid = r.get("run_id") or ""
        path = os.path.join("runs", "sessions", rid + ".jsonl")
        if not os.path.exists(path):
            continue
        log = read_log(path)
        w = log["world"] or {}
        cabins = w.get("cabins") or {}
        rec = {
            "run": rid.split("-", 1)[-1] if "-" in rid else rid,
            "state": r.get("state"),
            "saved": sum(v.get("saved", 0) for v in cabins.values()),
            "north": (cabins.get("north") or {}).get("saved"),
            "mid": (cabins.get("mid") or {}).get("saved"),
            "south": (cabins.get("south") or {}).get("saved"),
            "deaths": sum(
                (c.get("total", 0) - c.get("saved", 0)) if c.get("verdict") == "dead" else 0
                for c in cabins.values()),
            "calls": log["calls"],
            "failed": log["failed"],
            "iv": ",".join(e.get("kind", "") + "@" + str(e.get("t")) for e in log["interventions"]) or "-",
        }
        out.append(rec)

    if not out:
        print("没找到对应会话日志")
        return 1

    print("%-46s %-5s %5s %6s %6s %6s %5s %5s  %s" % (
        "run", "state", "saved", "north", "mid", "south", "calls", "fail", "干预"))
    for rec in sorted(out, key=lambda x: x["run"]):
        print("%-46s %-5s %5s %6s %6s %6s %5s %5s  %s" % (
            rec["run"][:46], rec["state"], rec["saved"], rec["north"],
            rec["mid"], rec["south"], rec["calls"], rec["failed"], rec["iv"]))

    # 按干预方式汇总
    groups = {}
    for rec in out:
        key = rec["run"].split("-intervention_mode-")[-1].rsplit("-s", 1)[0] \
            if "intervention_mode-" in rec["run"] else "?"
        groups.setdefault(key, []).append(rec["saved"])
    print("\n按条件汇总：")
    for k in sorted(groups):
        vals = groups[k]
        mean = sum(vals) / len(vals)
        print("  %-10s n=%d  平均获救 %.2f  %s" % (k, len(vals), mean, vals))
    return 0


if __name__ == "__main__":
    sys.exit(main())