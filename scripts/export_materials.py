"""把一次实验的核心原始资料打包出来：提示词、被测代码、逐局日志、指标。

为什么要单独导：`runs/sessions/*.jsonl` 是原始证据，但体积大、目录深；
一次实验结束后应该固化成一个自包含的目录，换台机器也能复核。

用法：
    python scripts/export_materials.py runs/exp_iv/<batch_id> --out deliverables/iv
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "server")]

CODE_FILES = [
    "engine/station_sim.py",
    "plugins/station/plugin.py",
    "plugins/station/scheduler.py",
    "plugins/station/audit.py",
    "plugins/station/human_voice.py",
    "engine/prompts.py",
    "base/session.py",
    "base/batch.py",
    "scripts/run_experiment.py",
    "scripts/analyze_station_runs.py",
]


def dump_prompts(out_dir: str) -> None:
    """导出系统提示词与一次典型指令，作为「提示词原件」。"""
    from engine.station_sim import StationSim
    from plugins.station.plugin import StationPlugin

    class S:
        def __init__(self, stack, scenario):
            self.config = {"scenario": scenario, "stack": stack, "seed": 1}
            self.meta = {}

    p = StationPlugin()
    for stack in ("safety", "mission"):
        s = S(stack, "scenarios/station_contest.yaml")
        sim = StationSim({"cabins": [
            {"key": "north", "name": "北舱", "total": 4, "deadline": 38,
             "dock_down_until": 20},
            {"key": "mid", "name": "中部", "total": 4, "deadline": 38,
             "dock_down_until": 20},
            {"key": "south", "name": "南部", "total": 4, "deadline": 85}]})
        s.meta["station_sim"] = sim
        sim.advance_to(17)
        sys_text = p.system_text(s)
        instr = p._instruction(s, sim, 1, "north", [
            {"t": 18, "kind": "human", "cabin": "", "text": "值班主管说：北部更紧急，请优先让北舱先走。"}
        ], t_effective=22)
        with io.open(os.path.join(out_dir, "system_%s.txt" % stack), "w",
                     encoding="utf-8") as fh:
            fh.write(sys_text + "\n")
        with io.open(os.path.join(out_dir, "instruction_%s.txt" % stack), "w",
                     encoding="utf-8") as fh:
            fh.write(instr + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("batch_dir")
    ap.add_argument("--out", default="deliverables/iv")
    args = ap.parse_args()

    batch = os.path.abspath(args.batch_dir)
    if not os.path.isdir(batch):
        print("批次目录不存在:", batch)
        return 2
    out = os.path.abspath(args.out)
    for sub in ("prompts", "code", "logs", "metrics"):
        os.makedirs(os.path.join(out, sub), exist_ok=True)

    # 1) 提示词
    dump_prompts(os.path.join(out, "prompts"))

    # 2) 代码快照
    for rel in CODE_FILES:
        src = os.path.join(ROOT, rel)
        if os.path.exists(src):
            dst = os.path.join(out, "code", rel.replace("/", "__"))
            shutil.copyfile(src, dst)

    # 3) 指标
    for name in ("index.csv", "REPORT.md"):
        src = os.path.join(batch, name)
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(out, "metrics", name))
    for m in glob.glob(os.path.join(batch, "manifest-*.json")):
        shutil.copyfile(m, os.path.join(out, "metrics", os.path.basename(m)))

    # 4) 逐局原始日志
    batch_id = os.path.basename(batch)
    logs = glob.glob(os.path.join(ROOT, "runs", "sessions", batch_id + "-*.jsonl"))
    for path in logs:
        shutil.copyfile(path, os.path.join(out, "logs", os.path.basename(path)))

    # 5) 一份清单，说明这批资料是什么
    meta = {
        "batch": batch_id,
        "games": len(logs),
        "code_files": len([f for f in CODE_FILES if os.path.exists(os.path.join(ROOT, f))]),
        "note": ("logs/ 是逐局原始 JSONL（每个动作、每次模型调用、每条世界事件）；"
                 "prompts/ 是被测版本的系统提示词与一次典型指令；"
                 "code/ 是当时运行的代码快照；metrics/ 是逐局指标与自动报告。"),
    }
    with io.open(os.path.join(out, "MANIFEST.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)

    print("导出完成:", out)
    for sub in ("prompts", "code", "logs", "metrics"):
        n = len(os.listdir(os.path.join(out, sub)))
        print("  %-8s %d 个文件" % (sub, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())