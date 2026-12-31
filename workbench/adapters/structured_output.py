"""Capability-gated native output for a single authenticated planning entry."""

from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
import re

from workbench.adapters import model_selection
from workbench.adapters.corrected_text import CODEX_01790_SHA256, GROK_1077_SHA256
from workbench.collaboration.structured_entry import (
    SCHEMA_VERSION, compatible_receipt, entry_schema, structured_prompt,
)
from workbench.collaboration.collaboration_protocol import strict_object


@dataclass(frozen=True)
class EntryCapability:
    agent: str
    version: str
    binary_sha256: str
    model: str
    effort: str
    session_mode: str
    permissions: tuple[str, ...]
    scenario: str = "entry"
    schema_version: int = SCHEMA_VERSION
    reported_model: str | None = None

    def matches_model(self, model):
        # Grok reports the serving model in end.modelUsage. Some selections
        # use a different exact ID there. Never infer aliases from a suffix.
        if self.agent == "grok" or self.reported_model is not None:
            return model == (self.reported_model or self.model)
        return model is None or model == self.model


# Only the exact standard Web entry invocations verified for schema 1.
# Keep permissions literal: changing a command must not silently qualify it.
_GROK_STANDARD = (
    "--permission-mode", "dontAsk", "--allow", "Read", "--allow", "Grep", "--allow", "Bash",
    "--allow", "Write(./**)", "--agent", "workbench-files.md",
    "--allow", "MCPTool(workbench_files__*)", "--no-subagents",
)
VERIFIED_ENTRIES = frozenset(
    entry for mode in ("new", "resume") for entry in (
        EntryCapability("codex", "0.179.0", CODEX_01790_SHA256, "gpt-6.3-astra", "default", mode,
                        ("--sandbox", "workspace-write"), schema_version=1),
        EntryCapability("grok", "1.0.77", GROK_1077_SHA256, "grok-4.7", "default", mode,
                        _GROK_STANDARD, schema_version=1, reported_model="grok-4.7-build"),
    )
)


def select_entry(execution, agent, command, choice, session_id, permissions):
    # Desktop member grants reconstruct the command and limit planning tools.
    # The standard Web schema was never verified for that command or its prompt.
    if getattr(getattr(execution, 'member_registry', None), 'on_demand', False):
        return None
    if (not VERIFIED_ENTRIES or not getattr(execution, "planning_entry", False)
            or not getattr(execution, "entry_request", None) or choice["model"] == "default"
            or getattr(execution, "fresh_after_recovery", False)
            or os.environ.get("AGENT_C02_STRUCTURED", "1").strip() != "1"):
        return None
    version, supported = model_selection.capability(agent, command)
    if not supported:
        return None
    try:
        digest = model_selection._digest(command)
    except (OSError, RuntimeError, ValueError):
        return None
    key = EntryCapability(agent, version, digest, choice["model"], choice["effort"],
                          "resume" if session_id else "new", tuple(permissions))
    matches = [entry for entry in VERIFIED_ENTRIES if replace(entry, reported_model=None) == key]
    if len(matches) != 1:
        return None
    execution.entry_output = EntryOutput(matches[0], getattr(execution, 'member_registry', None))
    return execution.entry_output


@dataclass(frozen=True)
class NativeTerminal:
    session_id: str
    value: object = field(repr=False)
    model: str | None = None


def read_terminal(output, agent, *, structured):
    """Require one unambiguous session and terminal sequence, even on resume."""
    if isinstance(output, bytes):
        output = output.decode("utf-8")
    codex = agent == "codex"
    sid_key = "thread_id" if codex else "sessionId"
    kinds = []
    observed = set()
    last_message = model = None
    text = []
    for line in output.split("\n"):
        if not line.strip():
            continue
        event = strict_object(line)
        kind = event.get("type")
        if (not isinstance(kind, str) or event.get("error") is not None or event.get("isError")
                or event.get("structuredOutputError") is not None):
            raise ValueError("client error")
        kinds.append(kind)
        if sid_key in event:
            sid = event[sid_key]
            if not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._-]{0,255}", sid):
                raise ValueError("invalid session")
            observed.add(sid)
        if codex and kind == "thread.started":
            if sid_key not in event:
                raise ValueError("missing thread")
        elif codex and kind in ("item.started", "item.completed"):
            item = event.get("item")
            if not isinstance(item, dict) or item.get("type") not in ("reasoning", "agent_message"):
                raise ValueError("unexpected planning item")
            if kind == "item.completed" and item["type"] == "agent_message":
                last_message = item.get("text")
        elif not codex and not structured and kind == "text":
            if not isinstance(event.get("data"), str):
                raise ValueError("invalid text event")
            text.append(event["data"])
        elif not codex and kind == "end":
            if sid_key not in event or event.get("stopReason") not in ("end_turn", "EndTurn"):
                raise ValueError("abnormal end")
            usage = event.get("modelUsage")
            if isinstance(usage, dict) and len(usage) == 1:
                model = next(iter(usage))
            if not structured and event.get("structuredOutput") is not None:
                raise ValueError("unexpected result type")
            last_message = event.get("structuredOutput") if structured else "".join(text).strip()
    if len(observed) != 1:
        raise ValueError("session mismatch")
    if codex:
        if (kinds[:2] != ["thread.started", "turn.started"] or kinds[-1] != "turn.completed"
                or any(k not in ("item.started", "item.completed") for k in kinds[2:-1])
                or not isinstance(last_message, str) or not last_message.strip()):
            raise ValueError("incomplete turn")
    elif (kinds[-1] != "end" or any(k not in ("available_commands", "usage", "thought", "text")
                                     for k in kinds[:-1])):
        raise ValueError("incomplete stream")
    return NativeTerminal(next(iter(observed)), last_message, model)


class EntryFailure(ValueError):
    """Messages are fixed at this boundary. Never expose command output or paths."""


@dataclass(frozen=True)
class EntryOutput:
    capability: EntryCapability
    registry: object = field(default=None, repr=False, compare=False)

    def evidence(self, command):
        if model_selection._digest(command) != self.capability.binary_sha256:
            raise EntryFailure("客户端在准备期间发生变化，本次未启动。")
        return dict(entry_output_mode="structured", entry_schema_version=SCHEMA_VERSION,
                    entry_client_sha256=self.capability.binary_sha256,
                    entry_receipt="v1_compatible", entry_client_version=self.capability.version,
                    entry_result_source="codex_file" if self.capability.agent == "codex" else "grok_end")

    def render(self, content, *, directory=None):
        schema = json.dumps(entry_schema(self.registry), ensure_ascii=False, separators=(",", ":"))
        if self.capability.agent == "codex":
            path = Path(directory) / "entry-schema.json"
            with path.open("x", encoding="utf-8") as stream:
                stream.write(schema)
            options = ["--output-schema", str(path)]
        else:
            options = ["--json-schema", schema]
        return structured_prompt(content, self.registry), options


def receive(execution, *, answer_path=None):
    """Only consume this run's observed result after managed exit and session checks."""
    result = execution.result
    if (result is None or result.returncode != 0 or result.outcome != "completed"
            or result.exit_evidence != "confirmed"):
        raise EntryFailure("客户端未确认正常退出。请先核实本轮结果。")
    terminal = execution.native_terminal
    if terminal is None:
        raise EntryFailure("无法确认本次会话和唯一的正常结束事件。")
    value = terminal.value
    if execution.agent_id == "codex":
        try:
            if answer_path.is_symlink() or not answer_path.is_file():
                raise EntryFailure("最终答复文件缺失。")
            value = answer_path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            raise EntryFailure("无法读取本轮最终答复文件。") from None
        if value != terminal.value.strip():
            raise EntryFailure("最终答复文件与本轮回执不符。")
    if execution.entry_output is not None:
        try:
            return compatible_receipt(value, getattr(execution, 'member_registry', None))
        except (TypeError, ValueError, RecursionError):
            raise EntryFailure("分工回复缺失或未通过协议校验。") from None
    if not value:
        raise EntryFailure("未收到本轮答复。")
    execution.c02_isolated = True
    return value


def entry_error(error):
    reason = str(error) if isinstance(error, EntryFailure) else "本轮结构化规划未能正常完成。"
    return reason + "未按此回复派发任务。请核对原请求和已有结果，再安排剩余工作。"
