"""Desktop-only preferences and bounded, in-memory notification summaries."""
from collections import deque
from dataclasses import dataclass
import re
import time

from workbench.documents.common import atomic_json, read_json

KINDS = {"question": "等待回答", "done": "已完成", "failed": "需要处理",
         "confirmation": "待确认分工", "partial": "补充分工未执行，仅保留已有成果"}
AREAS = {"chat": "共享对话", "collab": "协作任务", "api": "普通文本", "docs": "资料问答"}
CLOSE = {"ask": "每次询问", "hide": "隐藏到托盘", "exit": "请求退出"}


@dataclass(frozen=True)
class Preferences:
    close: str = "hide"
    alerts: bool = False

    def __post_init__(self):
        if self.close not in CLOSE or type(self.alerts) is not bool:
            raise ValueError("窗口设置无效。")

    @classmethod
    def read(cls, directory):
        path = directory / "window.json"
        try:
            data = read_json(path, max_bytes=1024)
            if type(data) is dict and set(data) == {"close", "alerts"}:
                return cls(**data)
        except FileNotFoundError:
            return cls()
        except (OSError, TypeError, ValueError, RecursionError):
            pass
        raise ValueError("未能读取窗口设置，暂时使用每次询问和应用内提醒。")

    def save(self, directory):
        atomic_json(directory / "window.json", {"close": self.close, "alerts": self.alerts})


def valid(event):
    if not isinstance(event, dict) or set(event) != {"area", "kind", "conversation", "target", "revision"}:
        return False
    return (all(isinstance(x, str) and 0 < len(x) <= 200 for x in event.values())
            and event["area"] in AREAS and event["kind"] in KINDS
            and re.fullmatch("[a-f0-9]{32}", event["revision"]) is not None)


class Notices:
    """Use the child snapshot as authority. Never persist targets or replay old alerts."""
    def __init__(self):
        self.rows = deque(maxlen=60)
        self.seen = set()  # Only 16-byte revision ids, for this service lifetime.
        self.unread = 0
        self.gap = False

    def receive(self, packet, alert=None):
        if (not isinstance(packet, dict) or not isinstance(packet.get("events"), list)
                or type(packet.get("gap")) is not bool or len(packet["events"]) > 16):
            self.gap = True
            return
        self.gap |= packet["gap"]
        for event in packet["events"]:
            if not valid(event):
                self.gap = True
                continue
            revision = bytes.fromhex(event["revision"])
            if revision in self.seen:
                continue
            self.seen.add(revision)
            state = "应用内"
            if alert:
                try:
                    accepted = alert(event)
                except Exception:
                    accepted = False
                state = "已交给系统" if accepted else "系统未接收"
            text = f"{time.strftime('%H:%M:%S')}    {AREAS[event['area']]} · {KINDS[event['kind']]}    {state}"
            self.rows.appendleft((event, text))
            self.unread = min(self.unread + 1, self.rows.maxlen)
