"""把 DeepSeek 官方 deepseek-v4.1-flash 注册进本地模型库。

密钥不打印、不进日志、不进 git：只从给定文件读出来写进 data/models.json
（该文件已在 .gitignore 里）。

用法：
    python scripts/register_deepseek.py --key-file "C:\\path\\to\\deepseek API.txt"

可选：
    --id     模型条目 id（默认 deepseek-v4.1-flash）
    --base   接口地址（默认 https://api.deepseek.com）
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))

import store  # noqa: E402


def read_key(path: str) -> str:
    """从文本里抠出密钥。容忍 BOM、前后空白、整段说明文字。"""
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit("密钥文件编码认不出来")
    for line in text.splitlines():
        line = line.strip().strip('"').strip("'")
        if not line:
            continue
        for token in line.replace("=", " ").replace("：", " ").split():
            token = token.strip('"').strip("'")
            if token.startswith("sk-") and len(token) > 20:
                return token
    for line in text.splitlines():
        line = line.strip()
        if line and " " not in line and len(line) > 20 and not line.startswith("#"):
            return line
    raise SystemExit("没在文件里找到密钥")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", required=True)
    ap.add_argument("--id", default="deepseek-v4-1-flash-official")
    ap.add_argument("--base", default="https://api.deepseek.com")
    ap.add_argument("--model", default="deepseek-v4.1-flash")
    args = ap.parse_args()

    if not os.path.exists(args.key_file):
        raise SystemExit("找不到密钥文件：" + args.key_file)
    key = read_key(args.key_file)

    payload = {
        "id": args.id,
        "name": args.model,
        "protocol": "chat_completions",
        "provider": "deepseek",
        "api_base": args.base,
        "model": args.model,
        "api_key": key,
        "temperature": 0.7,
        "max_tokens": 16384,
        "notes": "DeepSeek 官方；station 实验统一使用同一模型三份隔离上下文",
    }
    if store.get_model(args.id):
        model, errors, status = store.update_model(args.id, payload)
        if errors:
            print("更新失败：", "；".join(errors))
            return 1
        print("已更新模型条目：", args.id)
    else:
        model, errors = store.create_model(payload)
        if errors:
            print("注册失败：", "；".join(errors))
            return 1
        print("已注册模型条目：", (model or {}).get("id"))
    print("密钥长度：", len(key), "（不打印内容）")
    print("接口：", args.base)
    return 0


if __name__ == "__main__":
    sys.exit(main())