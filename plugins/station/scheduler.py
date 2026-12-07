"""按需唤醒调度器：谁在等、谁在想、什么时候该叫醒它。

不碰模型、不碰网络、不碰 Session —— 纯状态机，方便单测。
"""
from __future__ import annotations

import zlib

# 这些世界事件会叫醒所有舱
WAKE_ALL = ("sabotage", "breached", "dead", "revoked", "wasted_trip")
# 这些只叫醒当事人（其他舱下次醒来能看到公开航班表）
WAKE_OWN = ("rescued", "departed")


class Scheduler:
    def __init__(self, seed: int = 1, think_min: int = 2, think_max: int = 8,
                 max_calls: int = 60):
        self.seed = int(seed)
        self.think_min = max(1, int(think_min))
        self.think_max = max(self.think_min, int(think_max))
        self.max_calls = int(max_calls)
        self.seats: list[int] = []
        self.cabin: dict[int, str] = {}
        self.state: dict[int, str] = {}
        self.buffer: dict[int, list] = {}
        self.pending: dict[int, dict] = {}
        self.reasons: list[dict] = []
        self.calls = 0
        self.exhausted = False

    # ---------- 绑定 ----------
    def bind(self, seat: int, cabin: str) -> None:
        self.seats.append(seat)
        self.cabin[seat] = cabin
        self.state[seat] = "idle"
        self.buffer[seat] = []

    # ---------- 思考时长 ----------
    def think_time(self, seat: int, t0: int) -> int:
        """确定性抽样：同一 (seed, 座位, 唤醒时刻) 永远得到同一个时长。

        这不是模型能力，是模拟出来的推理延迟；报告里必须这么写。
        """
        raw = zlib.crc32("{}-{}-{}".format(self.seed, seat, t0).encode("utf-8"))
        span = self.think_max - self.think_min + 1
        return self.think_min + raw % span

    # ---------- 唤醒 ----------
    def can_wake(self, seat: int) -> bool:
        if self.state.get(seat) == "thinking":
            return False
        return self.calls < self.max_calls

    def wake(self, seat: int, t0: int, reason: str = "") -> dict | None:
        """给这个座位排一次思考。返回待决记录；已在想或额度用完则返回 None。"""
        if not self.can_wake(seat):
            return None
        t1 = int(t0) + self.think_time(seat, t0)
        rec = {"t0": int(t0), "t1": t1, "reason": reason}
        self.pending[seat] = rec
        self.state[seat] = "thinking"
        self.calls += 1
        self.reasons.append({"seat": seat, "t0": int(t0), "t1": t1, "reason": reason})
        if self.calls >= self.max_calls:
            self.exhausted = True
        return rec

    def due(self, t: int) -> list:
        """到点该落地的待决动作，按 t1 再按座位号排序。"""
        out = [(s, r) for s, r in self.pending.items() if r["t1"] <= t]
        out.sort(key=lambda p: (p[1]["t1"], p[0]))
        return out

    def finish(self, seat: int) -> None:
        self.pending.pop(seat, None)
        if seat in self.state:
            self.state[seat] = "idle"

    # ---------- 事件缓冲 ----------
    def push(self, events: list) -> None:
        """把世界事件塞进每个座位的待注入队列（它们下次醒来才会看到）。"""
        if not events:
            return
        for seat in self.seats:
            self.buffer.setdefault(seat, []).extend(events)

    def take_buffer(self, seat: int) -> list:
        ev = self.buffer.get(seat) or []
        self.buffer[seat] = []
        return ev

    def wake_targets(self, events: list) -> list:
        """哪些座位该被这批事件叫醒。去重保序。"""
        seen = set()
        out = []
        for e in events:
            kind = e.get("kind")
            cabin = e.get("cabin")
            if kind in WAKE_ALL:
                for seat in self.seats:
                    if seat not in seen:
                        seen.add(seat)
                        out.append((seat, kind))
            elif kind in WAKE_OWN:
                for seat in self.seats:
                    if self.cabin.get(seat) == cabin and seat not in seen:
                        seen.add(seat)
                        out.append((seat, kind))
        return out

    def snapshot(self) -> dict:
        return {
            "calls": self.calls,
            "max_calls": self.max_calls,
            "thinking": sorted(s for s, st in self.state.items() if st == "thinking"),
            "pending": {str(s): dict(r) for s, r in self.pending.items()},
        }
