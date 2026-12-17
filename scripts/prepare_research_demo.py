from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES = [
    ROOT.parent / "samples" / "协调_12人全救_s3.jsonl",
    ROOT.parent.parent / "final_project_mvp" / "samples" / "协调_12人全救_s3.jsonl",
]
SOURCE = next((path for path in CANDIDATES if path.is_file()), CANDIDATES[0])
TARGET = ROOT / "runs" / "sessions" / "research-sample.jsonl"


def main() -> int:
    if not SOURCE.is_file():
        raise SystemExit(f"找不到内置样例：{SOURCE}")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if not TARGET.exists() or SOURCE.stat().st_size != TARGET.stat().st_size:
        shutil.copy2(SOURCE, TARGET)
        print(f"已复制内置回放样例：{TARGET}")
    else:
        print(f"内置回放样例已就绪：{TARGET}")
    print("原始样例保持不变；仓库 runs/ 目录为本机运行数据。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
