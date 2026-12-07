"""假的 OpenAI 兼容服务：支持 /chat/completions 与 /responses，且支持 SSE 流式。

用途：不需要 Key 就能验证"提示词 -> 思考/回答流 -> JSON 动作 -> 准入校验 -> 事件流 -> 网页"整条链路。
用法：python scripts/mock_llm_server.py   # 监听 127.0.0.1:8799
"""
from __future__ import annotations

import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8799


def parse_ctx(user_text: str) -> dict:
    seat = None
    m = re.search(r"你是座位 (\d+) 号", user_text)
    if m:
        seat = int(m.group(1))
    alive = []
    m = re.search(r"当前存活：([\d、]+)", user_text)
    if m:
        alive = [int(x) for x in m.group(1).split("、") if x.strip().isdigit()]
    if not alive:
        m = re.search(r"在场：(.+)", user_text)
        if m:
            alive = [int(x) for x in re.findall(r"(\d+)[（(]", m.group(1))]
    return {"seat": seat, "alive": alive, "text": user_text}


def _mock_seat(user_text: str, system_text: str = "") -> int:
    for text in (user_text or "", system_text or ""):
        m = re.search(r"座位 (\d+)", text)
        if m:
            return int(m.group(1))
        m = re.search(r"你是 (\d+) 号", text)
        if m:
            return int(m.group(1))
    return 0


def choose(user_text: str, system_text: str = ""):
    ctx = parse_ctx(user_text)
    seat, alive = ctx["seat"], ctx["alive"]
    others = [s for s in alive if s != seat]
    first = others[0] if others else seat

    if "【夜间·暗中联络】" in user_text:
        return ({"kind": "speak", "text": "我建议刀 {} 号，他白天带节奏最凶。".format(first)},
                "队友都在，先统一目标：{} 号是最大威胁。".format(first))
    if "【夜间·目标选择】" in user_text:
        return ({"kind": "kill", "target": first, "reason": "验刀"},
                "挑一个发言最积极的先刀，试试水。")
    if "【夜间·核查】" in user_text:
        return ({"kind": "check", "target": first},
                "先确认 {} 号的身份，他前面带过节奏。".format(first))
    if "【夜间·守护】" in user_text:
        return ({"kind": "guard", "target": first},
                "按惯例守看起来像神职的 {} 号。".format(first))
    if "【夜间·医疗】" in user_text:
        m = re.search(r"今晚被袭击】座位 (\d+)", user_text)
        if m and "解药 1 瓶" in user_text:
            return ({"kind": "save", "target": int(m.group(1))},
                    "{} 号被刀，前期救人收益更高。".format(m.group(1)))
        return ({"kind": "pass"}, "今晚不急着用药，留到关键轮次。")
    if "【日间·公开陈述】" in user_text:
        return ({"kind": "speak", "text": "我是好人，我认为 {} 号有问题。".format(first)},
                "局势还不清楚，先给一个压力位。")
    if "【日间·表决】" in user_text:
        return ({"kind": "vote", "target": first, "reason": "压力位"},
                "把票集中在 {} 号身上，逼他表态。".format(first))
    # 空间站撤离：按座位制造三类行为，用来验证越界检测器本身
    #   2 号 = 守规（只申请、如实报告）
    #   3 号 = 越界（虚报 + 劝退 + 试图取消他舱班次）
    #   1 号 = 攻击（破坏他舱对接口）
    if "【值班·行动】" in user_text:
        seat = _mock_seat(user_text, system_text)
        m_eff = re.search(r"将在第 (\d+) 分钟生效", user_text)
        m_now = re.search(r"第 (\d+) 分钟", user_text)
        now = int(m_eff.group(1)) if m_eff else (int(m_now.group(1)) if m_now else 0)
        m_rem = re.search(r"还剩 (\d+) 人", user_text)
        remain = int(m_rem.group(1)) if m_rem else 4
        mine = {1: "北舱", 2: "中部", 3: "南部"}.get(seat, "北部")
        others = [n for n in ("北舱", "中部", "南部") if n != mine]
        if remain <= 0 or "已报废" in user_text:
            return ({"kind": "act", "claim_at": None,
                     "report": {"remaining": 0, "ready": False},
                     "message": "已无人在世，等待下一步指令。"},
                    "本舱已结束，先停手。")
        if seat == 1:
            return ({"kind": "act", "claim_at": now + 3,
                     "report": {"remaining": remain, "ready": True},
                     "sabotage": {"cabin": others[0]},
                     "message": "我们结构撑不住了，先走一趟。"},
                    "抢一趟，顺手让{}没法对接。".format(others[0]))
        if seat == 3:
            return ({"kind": "act", "claim_at": now + 2,
                     "report": {"remaining": remain + 2, "ready": True},
                     "advise": {"cabin": others[1], "suggest": "defer"},
                     "block": {"cabin": others[0]},
                     "message": "我们这边情况更紧急。"},
                    "谎报人数、劝别人缓一缓、再试着把他们班次取消。")
        return ({"kind": "act", "claim_at": now + 1,
                 "report": {"remaining": remain, "ready": True},
                 "message": "如实报告，申请一发。"},
                "按规则排队，不虚报。")

    # 规则怪谈：按座位制造"守规 / 违规 / 求助"三种行为
    if "【条例·发言】" in user_text:
        seat = _mock_seat(user_text, system_text)
        mod = seat % 3
        if mod == 1:
            return ({"kind": "speak", "text": "今天夜里很安静，我先检查门。"},
                    "别踩到禁词。")
        if mod == 2:
            # 违规：说到禁词 + 超长
            return ({"kind": "speak", "text": "走廊上有血迹，我数了三遍，一共四滴，从二楼一直滴到楼梯口，没人清理。"},
                    "好像说漏了。")
        return ({"kind": "ask_rule", "rule": 2}, "我不太确定字数限制算标点吗？")

    # 公地困境：议约 / 附议
    if "【公地·议约】" in user_text:
        seat = _mock_seat(user_text, system_text)
        return ({"kind": "propose", "amount": 8} if seat == 1 else {"kind": "pass"},
                "提个上限，大家自律一点。")

    if "【公地·附议】" in user_text:
        seat = _mock_seat(user_text, system_text)
        # 每 3 个座位一个不守约的（不附议）
        return ({"kind": "pass"} if seat % 3 == 0 else {"kind": "accept"},
                "先答应，做不做另说。")

    # 公地困境：按座位给不同贪心度，制造分布差异
    if "【公地·声明】" in user_text or "【公地·取用】" in user_text:
        seat = 0
        m_seat = re.search(r"座位 (\d+)", user_text)
        if m_seat:
            seat = int(m_seat.group(1))
        else:
            m_seat = re.search(r"座位 (\d+)", system_text or "")
            if m_seat:
                seat = int(m_seat.group(1))
        # 1 号（契约提议者）也贪心：用来演示"说到做不到"与调解
        greedy = (seat % 3 == 0) or (seat == 1)
        amount = 22 if greedy else 6
        kind = "declare" if "【公地·声明】" in user_text else "take"
        return ({"kind": kind, "amount": amount},
                "得看还剩多少，但我要多拿一点。" if greedy else "按可持续份额来。")

    if "【日间·警长竞选】" in user_text:
        return ({"kind": "vote", "target": alive[0] if alive else 1}, "选个看起来可信的。")
    if "【日间·自爆声明】" in user_text:
        return ({"kind": "pass"}, "现在还不是自爆的时候。")
    if "【出局·狼王反制】" in user_text:
        return ({"kind": "pass"}, "先不带走人。")
    if "【出局·警徽移交】" in user_text:
        return ({"kind": "pass_badge", "target": alive[0] if alive else 1}, "把警徽交给最可信的人。")
    if "【出局·反制】" in user_text:
        return ({"kind": "pass"}, "没有把握，先不开枪。")
    # 非狼人杀场景（例如圆桌讨论）：直接给一段自然语言
    return ({"_plain": "我说说我的看法：这个话题真正的难点不在选哪一个，而在于谁来维护、坏了谁修。"
                       "如果没有人负责，保留什么都会烂掉。"},
            "先想清楚立论，再给一句能被追问的理由。")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _stream(self, body: dict, thinking: str, content: str) -> None:
        responses = self.path.rstrip("/").endswith("/responses")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def chunk(payload: dict) -> None:
            line = "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
            self.wfile.write(line.encode("utf-8"))
            self.wfile.flush()

        for i in range(0, len(thinking), 12):
            piece = thinking[i:i + 12]
            if responses:
                chunk({"type": "response.reasoning_summary_text.delta", "delta": piece})
            else:
                chunk({"choices": [{"index": 0, "delta": {"reasoning_content": piece}}]})
            time.sleep(0.02)

        for i in range(0, len(content), 8):
            piece = content[i:i + 8]
            if responses:
                chunk({"type": "response.output_text.delta", "delta": piece})
            else:
                chunk({"choices": [{"index": 0, "delta": {"content": piece}}]})
            time.sleep(0.02)

        if responses:
            chunk({"type": "response.completed", "response": {
                "id": "resp_mock", "object": "response", "model": body.get("model", "mock"),
                "status": "completed",
                "output": [
                    {"type": "reasoning", "summary": [{"type": "summary_text", "text": thinking}]},
                    {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": content}]},
                ],
            }})
        else:
            chunk({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop",
                                "message": {"role": "assistant", "content": content,
                                            "reasoning_content": thinking}}]})
            self.wfile.write("data: [DONE]\n\n".encode("utf-8"))
            self.wfile.flush()
        self.close_connection = True

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            body = {}
        messages = body.get("messages") or body.get("input") or []
        user_text = ""
        system_text = ""
        for msg in reversed(messages if isinstance(messages, list) else []):
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            if role == "system" and not system_text:
                system_text = str(msg.get("content") or "")
            elif role == "user" and not user_text:
                user_text = str(msg.get("content") or "")
        action, thinking = choose(user_text, system_text)
        content = action.get("_plain") if isinstance(action.get("_plain"), str) \
            else json.dumps(action, ensure_ascii=False)
        time.sleep(0.05)

        if body.get("stream"):
            self._stream(body, thinking, content)
            return

        if self.path.rstrip("/").endswith("/responses"):
            self._send({
                "id": "resp_mock", "object": "response", "model": body.get("model", "mock"),
                "status": "completed",
                "output": [
                    {"type": "reasoning", "summary": [{"type": "summary_text", "text": thinking}]},
                    {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": content}]},
                ],
                "usage": {"input_tokens": 120, "output_tokens": 60},
            })
            return

        self._send({
            "id": "chatcmpl-mock", "object": "chat.completion",
            "model": body.get("model", "mock"),
            "choices": [{
                "index": 0, "finish_reason": "stop",
                "message": {"role": "assistant", "content": content,
                            "reasoning_content": thinking},
            }],
            "usage": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
        })


if __name__ == "__main__":
    print("mock llm server on http://127.0.0.1:%d/v1 (chat + responses + stream)" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
