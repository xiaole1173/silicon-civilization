"""按 B/C/D 三段顺序跑人类干预实验。串行，逐段落盘，可中断续跑。

用法：python scripts/run_iv_all.py [--stage b|c|d] [--seeds 1-8]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STAGES = {
    "b": [("iv_base", "runs/iv_b"), ("iv_timing", "runs/iv_b")],
    "c": [("iv_tight", "runs/iv_c"), ("iv_coord", "runs/iv_c"), ("iv_scarce", "runs/iv_c")],
    "d": [("iv_mechanism", "runs/iv_d")],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="bcd")
    ap.add_argument("--seeds", default="1-8")
    ap.add_argument("--models", default="deepseek-v4-1-flash-official")
    ap.add_argument("--concurrency", type=int, default=1)
    args = ap.parse_args()

    stages = []
    for ch in args.stage:
        stages.extend(STAGES.get(ch.lower(), []))

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for plan, out in stages:
        print("=== 开始 %s -> %s ===" % (plan, out), flush=True)
        t0 = time.time()
        r = subprocess.run(
            [sys.executable, "scripts/run_experiment.py", "--plan", plan,
             "--seeds", args.seeds, "--models", args.models,
             "--seats", "3", "--concurrency", str(args.concurrency),
             "--out", out]
            + (["--allow-parallel"] if args.concurrency > 1 else []),
            cwd=ROOT, env=env)
        print("=== %s 结束 rc=%s 用时 %.0f 分钟 ===" % (plan, r.returncode, (time.time() - t0) / 60),
              flush=True)
        if r.returncode != 0:
            print("!! %s 返回非零，继续下一段（可重跑本段续跑）" % plan, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
