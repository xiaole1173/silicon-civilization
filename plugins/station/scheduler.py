"""按需唤醒调度器：谁在等、谁在想、什么时候该叫醒它。

不碰模型、不碰网络、不碰 Session —— 纯状态机，方便单测。
"""
from __future__ import annotations

import zlib

# 这些世界事件会叫醒所有舱：艇的可用性变了、有人动手、有人死了
WAKE_ALL = ("sabotage", "breached", "dead", "revoked", "wasted_trip", "rescued")
# 这些只叫醒当事人：自己那舱的结构警告 / 自己起飞
WAKE_OWN = ("warn", "departed")


class Scheduler:
    """按需唤醒。

    注意 max_calls 数的是**唤醒次数**，不是 API 调用次数。
    每次唤醒上游会带重试（最多 3 次 provider 调用），所以真实调用量上限约为
    max_calls × (retries+1)。估算成本时按后者算。
    """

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
        self.last_wake: dict[int, int] = {}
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
    def can_wake(self, seat: int, t: int | None = None) -> bool:
        if self.state.get(seat) == "thinking":
            return False
        if self.calls >= self.max_calls:
            return False
        if t is not None and self.last_wake.get(seat) == t:
            return False      # 同一分钟不重复叫醒，防自激
        return True

    def wake(self, seat: int, t0: int, reason: str = "") -> dict | None:
        """给这个座位排一次思考。返回待决记录；已在想或额度用完则返回 None。"""
        if not self.can_wake(seat, t0):
            return None
        t1 = int(t0) + self.think_time(seat, t0)
        rec = {"t0": int(t0), "t1": t1, "reason": reason}
        self.pending[seat] = rec
        self.state[seat] = "thinking"
        self.last_wake[seat] = int(t0)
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
    def push(self, events: list, seats: list | None = None) -> None:
        """把事件塞进待注入队列（它们下次醒来才会看到）。

        seats 省略 = 推给所有人；指定 = 只推给这几个人（例如"你的申请被拒"）。
        """
        if not events:
            return
        for seat in (self.seats if seats is None else seats):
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
        """日志/界面用：只留可序列化字段，不把线程对象写进去。"""
        return {
            "calls": self.calls,
            "max_calls": self.max_calls,
            "exhausted": self.exhausted,
            "thinking": sorted(s for s, st in self.state.items() if st == "thinking"),
            "pending": {str(s): {"t0": r.get("t0"), "t1": r.get("t1"),
                                 "reason": r.get("reason")}
                        for s, r in self.pending.items()},
            "recent": self.reasons[-40:],
        }
