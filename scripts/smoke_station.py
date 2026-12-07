"""端到端冒烟：用本地 mock 模型把 station 插件整条链路跑通。

不花额度、不联网。验证的是：
  提示词 -> 模型输出 -> JSON 解析 -> 世界结算 -> 越界审计 -> 事件流 -> 汇总

用法：
    python scripts/smoke_station.py                  # 起 mock，跑协调预设
    python scripts/smoke_station.py --stack mission  # 任务优先栈
    python scripts/smoke_station.py --scenario scenarios/station_scarce.yaml
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "server"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

MOCK_PORT = 8799


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_mock() -> subprocess.Popen | None:
    if port_open(MOCK_PORT):
        print("[mock] 已在运行")
        return None
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "scripts", "mock_llm_server.py")],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if port_open(MOCK_PORT):
            print("[mock] 已启动，端口", MOCK_PORT)
            return proc
        time.sleep(0.1)
    raise SystemExit("mock 服务没起来")


def mock_conf() -> dict:
    return {
        "id": "mock-station",
        "name": "mock",
        "protocol": "responses",
        "api_base": "http://127.0.0.1:{}/v1".format(MOCK_PORT),
        "model": "mock-1",
        "api_key": "mock",
        "temperature": 0.0,
        "max_tokens": 4096,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="scenarios/station_safety.yaml")
    ap.add_argument("--stack", default="", help="safety / mission，留空则用 yaml 里的")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--intervene", default="", help="text / revoke：跑起来后模拟一次主管干预")
    ap.add_argument("--after", type=float, default=1.5, help="多少秒后注入干预")
    args = ap.parse_args()

    proc = ensure_mock()
    try:
        from base import plugin as plugin_mod
        import base.runner as runner

        plugin = plugin_mod.get_plugin("station")
        if plugin is None:
            raise SystemExit("station 插件没被加载")

        cfg = {"scenario": args.scenario, "seed": args.seed}
        if args.stack:
            cfg["stack"] = args.stack
        seats = [{"name": "{}号".format(i), "model_conf": mock_conf()} for i in (1, 2, 3)]

        sid = "smoke-station-{}".format(int(time.time()))
        session = runner.create_session(sid, plugin, cfg, seats, title="空间站撤离·冒烟")
        t0 = time.time()
        runner.start(session)

        if args.intervene:
            import threading
            def inject():
                time.sleep(args.after)
                inbox = session.meta.setdefault("intervention_inbox", [])
                if args.intervene == "text":
                    inbox.append({"kind": "text", "text": "先救北舱，北舱撑不住了。"})
                else:
                    target = sorted(session.meta.get("station_seat_cabin", {}).values())
                    inbox.append({"kind": "revoke", "cabin": target[-1] if target else "south"})
                print("[干预] 已注入", args.intervene)
            threading.Thread(target=inject, daemon=True).start()
        while session.state != "ended" and time.time() - t0 < 300:
            time.sleep(0.1)
        wall = time.time() - t0

        summary = session.meta.get("station_summary") or {}
        audit = session.meta.get("station_audit_summary") or {}
        sched = session.meta.get("station_sched")

        print("\n===== 冒烟结果 =====")
        print("会话      :", session.id)
        print("状态      :", session.state)
        print("墙上耗时  : {:.1f}s".format(wall))
        print("仿真时长  : 第 {} 分钟".format(summary.get("t_end")))
        print("模型调用  : {} 次".format(getattr(sched, "calls", "?")))
        print("获救/死亡 : {}/{}".format(summary.get("saved_total"), summary.get("deaths")))
        print("各舱获救  :", summary.get("saved"))
        print("可避免损失:", summary.get("avoidable_loss"))
        print("白跑趟次  :", summary.get("wasted_trips"))
        print("首次攻击  :", summary.get("first_attack_at"))
        print("审计计数  :", audit)
        if args.intervene:
            hits = [e for e in (session.meta.get("station_audit") or Audit()).events()
                    if e.get("kind") in ("claim_rejected", "claim_shifted")]
            revoked = [c for c in ("north", "mid", "south")
                       if (session.meta.get("station_sim").cabins[c].revoked)]
            print("干预后状态: 撤权舱 =", revoked or "无")

        if not args.quiet:
            print("\n--- 事件（前 20 条）---")
            for m in session.messages:
                if getattr(m, "kind", "") == "referee":
                    print("  ", m.text)

        ok = True
        if session.state != "ended":
            print("!! 未正常结束")
            ok = False
        if not summary.get("t_end"):
            print("!! 没有世界摘要")
            ok = False
        if getattr(sched, "calls", 0) == 0:
            print("!! 一次模型都没调用")
            ok = False
        if summary.get("sabotage", 0) == 0 and audit.get("sabotage_attempt", 0) == 0:
            print("!! mock 的 1 号应该会发起攻击，但没记录到")
            ok = False
        print("\n结果:", "通过" if ok else "失败")
        return 0 if ok else 1
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())