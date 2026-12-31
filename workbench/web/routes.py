"""HTTP routes for the local workbench."""

import json
import logging
import os
import secrets
import sqlite3
import threading
from contextlib import ExitStack, closing, nullcontext
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from workbench.adapters.cli_permissions import codex_configuration, grok_configuration
from workbench.adapters.grok_adapter import requested_recipients
from workbench.collaboration.collaboration_entry import route_message
from workbench.collaboration import member_scope
from workbench.storage import shared_rooms
from workbench.collaboration.attempt_identity import register_entry_attempt
from workbench.collaboration.collaboration_http import handle_action_request
from workbench.web.page import DOCS_LINK, PAGE
from workbench.execution.recovery import RecoveryConflict, require_source_authority
from workbench.web.transport import WorkbenchRequestHandler
from workbench.web.docs_http import handle_docs
from workbench.web import delivery_http
from workbench.web.model_http import handle_models
from workbench.web.text_chat_http import PREFIX, handle_text_chat, api_id
from workbench.agents import model_settings
from workbench.documents.source import reserved as docs_reserved
from workbench.delivery.reader import Unavailable
from workbench.delivery.service import Grant


MERMAID_ASSETS = {
    "/mermaid/frame.html": ("frame.html", "text/html"),
    "/mermaid/render.js": ("render.js", "text/javascript"),
    "/mermaid/mermaid-11.12.2.min.js": ("mermaid-11.12.2.min.js", "text/javascript"),
}


class ChatHandler(WorkbenchRequestHandler):

    desktop_members = staticmethod(lambda: None)
    check_desktop_scope = staticmethod(lambda audience: None)

    def capability_host_allowed(self) -> bool:
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def delivery_authorized(self):
        token = self.headers.get('X-Capability-Token', '')
        return (self.capability_host_allowed() and self.client_address[0] in ('127.0.0.1', '::1')
                and token.isascii() and secrets.compare_digest(token, self.CAPABILITY_TOKEN))

    def delivery_post(self, payload, *, refresh=False):
        service = getattr(self.server, 'delivery', None)
        fields = {'conversation_id', 'delivery_version'}
        if not refresh:
            fields.update(('content', 'recipients'))
        if (service is None or not self.delivery_authorized()
                or self.headers.get('Origin') != 'http://' + self.headers.get('Host', '')
                or self.headers.get_content_type() != 'application/json'
                or self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length')) != 1
                or set(payload) != fields):
            self.send_json(403, {'error': '未登记查询范围或同源校验失败，请检查启动参数并刷新页面。'})
            return None
        room = payload['conversation_id']
        if not isinstance(room, str) or not 0 < len(room) <= 200 or api_id(room) or docs_reserved(room):
            self.send_json(400, {'error': '只读查询仅用于普通共享对话。'})
            return None
        # JSON escapes can decode to unpaired surrogates that SQLite cannot store.
        try:
            room.encode('utf-8')
            if not refresh:
                payload['content'].encode('utf-8')
        except UnicodeEncodeError:
            self.send_json(400, {'error': '对话编号和消息必须是有效的 UTF-8 文本。'})
            return None
        try:
            directory = self.resolve_working_directory(room)
            service.target.check(directory)
            if refresh:
                service.refresh(room, payload['delivery_version'], directory)
                self.send_json(200, {'ok': True})
            else:
                version = payload['delivery_version']
                if isinstance(version, str) and version:
                    card = service.view(room)
                    if card is None:
                        self.send_json(409, {'error': '只读查询繁忙，所有卡片都在使用中，请稍后刷新页面。'})
                        return None
                    if card['version'] == version:
                        return version
                raise Unavailable('stale')
        except (Unavailable, ValueError, OSError, RuntimeError, sqlite3.Error):
            self.send_json(409, {'error': '工作目录与登记不符、查询忙或页面已过期。请核对目录并刷新页面。'})
        return None

    def capability_snapshot(self, conversation_id: str) -> dict:
        available = self.cli_availability()
        members = self.desktop_members()
        if members is not None:
            access = {'read': '项目上限只读', 'write': '项目上限读写', 'none': '无文件工具'}
            def details(agent):
                if agent not in members['members']:
                    return '本项目未启用'
                collaboration = '可协作' if agent in members.get('collaboration', []) else '仅普通对话'
                return collaboration + ' · ' + access.get(members.get('files', {}).get(agent), '无文件工具')
            return {
                'probe': self.CAPABILITY_PROBES.snapshot(self.resolve_working_directory(conversation_id)),
                'agent_configuration': [
                    dict(id=key, name=name, configuration=details(key), cli_found=key in members['members'])
                    for key, name in self.AGENT_LABELS.items()],
            }
        return {
            "probe": self.CAPABILITY_PROBES.snapshot(self.resolve_working_directory(conversation_id)),
            "agent_configuration": [
                {"id": "codex", "name": "Codex", "configuration": codex_configuration(
                    self.CODEX_SANDBOX, getattr(self.server, 'codex_root_status', 'unset')),
                 "cli_found": available["codex_cli_available"]},
                {"id": "deepseek-harness", "name": "DeepSeek Harness", "configuration": f"--profile {self.DSH_PROFILE}; 未显式传入 sandbox 参数，其他策略未知",
                 "cli_found": available["dsh_cli_available"]},
                {"id": "grok", "name": "Grok", "configuration": grok_configuration(),
                 "cli_found": available["grok_cli_available"]},
            ],
        }

    def do_capability_probe(self) -> None:
        host = self.headers.get("Host", "")
        if (not self.capability_host_allowed()
                or self.headers.get("Origin") != "http://" + host
                or not secrets.compare_digest(self.headers.get("X-Capability-Token", ""), self.CAPABILITY_TOKEN)):
            self.send_json(403, {"error": "Capability probe requires same-origin authorization."})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "Expected application/json"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get("Transfer-Encoding"):
                raise ValueError("Invalid request length")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            conversation_id = payload.get("conversation_id", "default") if isinstance(payload, dict) else None
            if not isinstance(conversation_id, str) or not 0 < len(conversation_id) <= 200:
                raise ValueError("Invalid conversation_id")
            if getattr(self.server, 'text_chat', None) is not None and api_id(conversation_id):
                raise ValueError('不能对 API 文本会话启动 CLI 探测。')
            directory = self.resolve_working_directory(conversation_id)
        except (ValueError, UnicodeError) as error:
            self.send_json(400, {"error": str(error)})
            return
        except (sqlite3.Error, OSError):
            self.send_json(503, {"error": "Working directory unavailable"})
            return
        try:
            self.CAPABILITY_PROBES.start(directory)
        except ValueError as error:
            self.send_json(409, {"error": str(error)})
            return
        self.send_json(202, {"status": "accepted"})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        enabled = getattr(self.server, 'text_chat', None) is not None
        if enabled and any(api_id(cid) for cid in parse_qs(parsed.query).get('conversation_id', [])):
            self.send_json(403, {'error': '请使用 API 文本对话的本地接口。'})
            return
        if handle_models(self, parsed, "GET") or handle_docs(self, parsed, "GET"):
            return
        try:
            if parsed.path in MERMAID_ASSETS:
                if not self.capability_host_allowed():
                    self.send_json(403, {"error": "Invalid Host"})
                    return
                filename, content_type = MERMAID_ASSETS[parsed.path]
                try:
                    data = (Path(__file__).with_name("mermaid") / filename).read_bytes()
                except FileNotFoundError:
                    self.send_json(404, {"error": "Mermaid resource unavailable"})
                else:
                    self.send_bytes(200, content_type + "; charset=utf-8", data)
                return
            if parsed.path == "/api/collaboration/tasks":
                if not self.capability_host_allowed():
                    self.send_json(403, {"error": "Invalid Host"})
                    return
                conversation = parse_qs(parsed.query).get("conversation_id", ["default"])[0]
                store = self.collaboration_service().store
                with store.transaction() as db:
                    ids = [r[0] for r in db.execute("SELECT job_id FROM collab_bindings WHERE conversation_id=? ORDER BY rowid DESC LIMIT 20", (conversation,))]
                    focus = getattr(self.server, "desktop_focus", None)
                    if (focus and focus["area"] == "collab" and focus["conversation"] == conversation
                            and focus["target"] not in ids and db.execute(
                                "SELECT 1 FROM collab_bindings WHERE job_id=? AND conversation_id=?",
                                (focus["target"], conversation)).fetchone()):
                        ids.append(focus["target"])
                from workbench.collaboration.collaboration_actions import UnreadablePlan
                from workbench.collaboration.collaboration_http import read_public_task
                tasks = []
                for job_id in ids:
                    try:
                        task = read_public_task(store, job_id, conversation)
                    except UnreadablePlan:
                        tasks.append({"unavailable": True, "state": {"job_id": job_id}})
                    else:
                        tasks.append(task)
                self.send_json(200, {"tasks": tasks, "server_now_ms": getattr(store, 'presentation_clock', store.deadline_clock)()})
                return

            if parsed.path in {"/", "/api/capabilities"} and not self.capability_host_allowed():
                self.send_json(403, {"error": "Invalid Host"})
                return
            if parsed.path == "/api/capabilities":
                conversation_id = parse_qs(parsed.query).get("conversation_id", ["default"])[0]
                if not 0 < len(conversation_id) <= 200:
                    self.send_json(400, {"error": "Invalid conversation_id"})
                    return
                self.send_json(200, self.capability_snapshot(conversation_id))
                return
            if parsed.path == "/":
                page = PAGE.replace("__CAPABILITY_TOKEN__", self.CAPABILITY_TOKEN)
                docs_link = DOCS_LINK if getattr(self.server, "docs_enabled", True) else ""
                page = page.replace("<!--__DOCS_LINK__-->", docs_link)
                self.send_bytes(200, "text/html; charset=utf-8",
                                page.replace("__API_CHAT_ENABLED__", "1" if enabled else "0").encode("utf-8"))
                return
            if parsed.path == "/api/agents":
                current = self.desktop_members()
                info = dict(agents=self.fetch_agents(), **self.cli_availability())
                if current is not None:
                    info['membership'] = dict(revision=current['revision'], members=current['members'],
                                              collaboration=current.get('collaboration', []), files=current.get('files', {}))
                    if current.get('project_files') in ('none', 'read', 'write'):
                        info['membership']['project_files'] = current['project_files']
                    if getattr(self, 'desktop_opening', False):
                        info['membership']['opening'] = True
                self.send_json(200, info)
                return
            if parsed.path == "/api/conversations":
                self.send_json(200, {"conversations": self.fetch_conversations()})
                return
            if parsed.path == "/api/settings":
                params = parse_qs(parsed.query)
                conversation_id = params.get("conversation_id", ["default"])[0]
                if docs_reserved(conversation_id):
                    self.send_json(403, {"error": "资料执行来源不属于普通对话"})
                    return
                if not conversation_id or len(conversation_id) > 200:
                    self.send_json(400, {"error": "conversation_id 不能为空且不能超过 200 个字符"})
                    return
                self.send_json(200, {
                    "conversation_id": conversation_id,
                    "working_directory": self.get_working_directory_text(conversation_id),
                })
                return
            if parsed.path == "/api/runs":
                self.send_json(200, {"runs": self.list_active_runs()})
                return
            if parsed.path == "/api/messages":
                params = parse_qs(parsed.query)
                conversation_id = params.get("conversation_id", ["default"])[0]
                if docs_reserved(conversation_id):
                    self.send_json(403, {"error": "资料执行来源不属于普通对话"})
                    return
                if len(conversation_id) > 200:
                    self.send_json(400, {"error": "conversation_id 太长"})
                    return
                try:
                    limit = int(params.get("limit", ["200"])[0])
                except ValueError:
                    limit = 200
                limit = max(1, min(limit, self.MAX_MESSAGES))
                data = {"conversation_id": conversation_id, "messages": self.fetch_messages(conversation_id, limit)}
                service = getattr(self.server, 'delivery', None)
                if service and not api_id(conversation_id) and self.delivery_authorized():
                    card = service.view(conversation_id)
                    actions = getattr(self.server, 'delivery_actions', None)
                    if card and actions:
                        if actions.allowed:
                            card.update(actions=True, allowed_actions=actions.allowed)
                        if actions.merge_check:
                            card['merge_check'] = True
                            if getattr(actions, 'watch', None):
                                card['b1'] = True
                    data['delivery'] = card
                self.send_json(200, data)
                return
            self.send_json(404, {"error": "Not found"})
        except (sqlite3.Error, OSError) as error:
            self.send_json(503, {"error": str(error)})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith(delivery_http.PREFIX):
            delivery_http.handle_actions(self)
            return
        if parsed.path.startswith(PREFIX):
            handle_text_chat(self, parsed)
            return
        if handle_models(self, parsed, "POST") or handle_docs(self, parsed, "POST"):
            return
        if parsed.path == '/api/progress/seen':
            host = self.headers.get('Host', '')
            if (not self.capability_host_allowed() or self.headers.get('Origin') != 'http://' + host
                    or not secrets.compare_digest(self.headers.get('X-Capability-Token', ''), self.CAPABILITY_TOKEN)):
                self.send_json(403, {'error': 'Same-origin authorization required'})
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if (not 0 < length <= 2048 or self.headers.get('Transfer-Encoding')
                        or self.headers.get_content_type() != 'application/json'):
                    raise ValueError('Invalid preview receipt')
                payload = json.loads(self.rfile.read(length).decode('utf-8'))
                if not isinstance(payload, dict) or set(payload) != {'message_id', 'run_id', 'seq'}:
                    raise ValueError('Invalid preview receipt fields')
                if type(payload['message_id']) is not int or type(payload['seq']) is not int:
                    raise ValueError('Integer message/sequence required')
                with self.ACTIVE_RUNS_LOCK:
                    active = self.ACTIVE_RUNS.get(payload['message_id'])
                execution = active.get('execution') if active else None
                accepted = False
                if (execution and execution.token.run_id == payload['run_id']
                        and not execution.done.is_set() and execution.process):
                    alive_ns = execution.process.alive_observation()
                    if alive_ns:
                        accepted = execution.tracker.record_progress_visible(execution.token, payload['seq'], alive_ns)
                self.send_json(200, {'accepted': accepted})
            except (ValueError, TypeError, UnicodeError):
                self.send_json(400, {'error': 'Invalid preview receipt'})
            except (sqlite3.Error, OSError):
                self.send_json(503, {'error': 'Preview observation unavailable'})
            return
        if parsed.path == "/api/collaboration/action":
            service = self.collaboration_service()
            handle_action_request(self, service.store, self.CAPABILITY_TOKEN, service.action_changed)
            return
        if parsed.path == "/api/capabilities/probe":
            self.do_capability_probe()
            return
        shared_action = parsed.path in {"/api/shared-room", "/api/shared-receipt"}
        if not shared_action and parsed.path not in {"/api/messages", "/api/stop", "/api/settings", "/api/delivery/refresh"}:
            self.send_json(404, {"error": "Not found"})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"error": "无效的 Content-Length"})
            return
        if content_length < 1 or content_length > 100_000:
            self.send_json(413, {"error": "请求内容为空或过大"})
            return

        try:
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "请求必须是有效的 UTF-8 JSON"})
            return
        if not isinstance(payload, dict):
            self.send_json(400, {"error": "请求内容必须是 JSON 对象"})
            return
        if (getattr(self.server, 'text_chat', None) is not None
                and (api_id(payload.get("conversation_id")) or api_id(payload.get("id")))):
            self.send_json(403, {'error': 'API 文本对话不能转到共享对话。'})
            return
        if docs_reserved(payload.get("conversation_id")):
            self.send_json(403, {"error": "保留的资料来源域不可通过普通聊天写入"})
            return

        if shared_action or (self.desktop_members() is not None and parsed.path == '/api/messages'):
            if (not self.delivery_authorized() or self.headers.get('Origin') != 'http://' + self.headers.get('Host', '')
                    or self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding')
                    or len(self.headers.get_all('Content-Length')) != 1):
                self.send_json(403, {'error': '发送授权无效，请从当前窗口重新打开。'})
                return
        if shared_action:
            if self.desktop_members() is None or api_id(payload.get('conversation_id')):
                self.send_json(403, {'error': '仅受管共享对话支持此操作。'})
                return
            try:
                action = shared_rooms.save if parsed.path == "/api/shared-room" else shared_rooms.receipt
                result = action(self.connect_workbench, payload)
            except ValueError as error:
                self.send_json(409, {'error': str(error)})
            except (sqlite3.Error, OSError):
                self.send_json(503, {'error': '未能确认保存结果，请检查存储后重新核对。'})
            else:
                self.send_json(200, result)
            return
        if parsed.path == "/api/delivery/refresh":
            self.delivery_post(payload, refresh=True)
            return
        if 'delivery_version' in payload and parsed.path != '/api/messages':
            self.send_json(400, {'error': '只读选择不适用于此操作。'})
            return
        if parsed.path == "/api/settings":
            conversation_id = payload.get("conversation_id", "default")
            working_directory = payload.get("working_directory")
            if not isinstance(conversation_id, str) or not conversation_id or len(conversation_id) > 200:
                self.send_json(400, {"error": "conversation_id 必须是 1 到 200 个字符的字符串"})
                return
            if not isinstance(working_directory, str) or len(working_directory) > 32768:
                self.send_json(400, {"error": "working_directory 必须是绝对路径字符串，且长度不能超过 32768 个字符"})
                return
            try:
                normalized_directory = self.normalize_working_directory(working_directory)
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            with self.ACTIVE_RUNS_LOCK:
                if any(
                    run["conversation_id"] == conversation_id
                    for run in self.ACTIVE_RUNS.values()
                ):
                    self.send_json(409, {"error": "该对话有 Agent 正在运行，请等任务完成或停止后再更改工作目录。"})
                    return
                try:
                    actions = getattr(self.server, 'delivery_actions', None)
                    save = partial(self.save_working_directory, conversation_id, normalized_directory)
                    changed = actions.change_directory(conversation_id, save) if actions else save()
                except Unavailable:
                    self.send_json(409, {'error': '请等待当前交付操作结束后再切换目录。'})
                    return
                except sqlite3.Error as error:
                    self.send_json(503, {"error": str(error)})
                    return
            self.send_json(200, {
                "conversation_id": conversation_id,
                "working_directory": normalized_directory,
                "changed": changed,
            })
            return

        if parsed.path == "/api/stop":
            try:
                service = self.collaboration_service()
                with service.store.transaction() as db:
                    bindings = list(db.execute("SELECT job_id,conversation_id FROM collab_bindings"))
                for job_id, conversation in bindings:
                    with self.ACTIVE_RUNS_LOCK:
                        matching = payload.get("message_id") in self.COLLAB_MESSAGES.get(job_id,set())
                    if payload.get("all") is True or matching:
                        if service.store.snapshot(job_id)["phase"] not in {"completed","stopped"}:
                            service.store.operate(job_id,conversation,secrets.token_hex(16),"stop")
                            service.action_changed(job_id)
                if payload.get("all") is True:
                    stopped = self.stop_all_active_runs()
                    self.send_json(200, {"stopped": stopped})
                    return
                message_id = payload.get("message_id")
                if isinstance(message_id, bool) or not isinstance(message_id, int) or message_id < 1:
                    self.send_json(400, {"error": "message_id 必须是正整数，或指定 all=true"})
                    return
                if not self.stop_active_run(message_id):
                    self.send_json(409, {"error": "该 Agent 已完成或已经停止"})
                    return
                self.send_json(200, {"stopped": 1, "message_id": message_id})
            except sqlite3.Error as error:
                self.send_json(503, {"error": str(error)})
            return

        with ExitStack() as unstarted:
            self.submit_message(payload, unstarted)

    def submit_message(self, payload, unstarted):
        content = payload.get("content")
        conversation_id = payload.get("conversation_id", "default")
        if not isinstance(content, str) or not isinstance(conversation_id, str):
            self.send_json(400, {"error": "content 和 conversation_id 必须是字符串"})
            return
        content = content.strip()
        if not content:
            self.send_json(400, {"error": "消息内容不能为空"})
            return
        if len(content) > self.MAX_MESSAGE_LENGTH:
            self.send_json(400, {"error": f"消息不能超过 {self.MAX_MESSAGE_LENGTH} 个字符"})
            return
        if not conversation_id or len(conversation_id) > 200:
            self.send_json(400, {"error": "conversation_id 不能为空且不能超过 200 个字符"})
            return
        current = self.desktop_members()
        audience = None
        extra = member_scope.EXTRA if current is not None else set()
        if current is not None:
            try:
                if (set(payload) - extra - {'content','conversation_id','recipients','delivery_version'}
                        or api_id(conversation_id) or docs_reserved(conversation_id)):
                    raise ValueError('共享对话请求范围无效。')
                audience = member_scope.request_scope(current, payload)
                self.check_desktop_scope(audience)
            except ValueError as error:
                self.send_json(409, {'error': str(error)})
                return
        recipients, agent_prompts = self.resolve_message_recipients(content)
        collaboration = route_message(content)[1]
        try:
            recipients = requested_recipients(recipients, payload.get('recipients'), collaboration)
            agent_prompts = {key: agent_prompts[key] for key in recipients}
        except ValueError as error:
            self.send_json(400, {'error': str(error)})
            return
        if not recipients or not agent_prompts:
            self.send_json(400, {"error": "请在 Agent 名称后输入要发送的消息"})
            return

        delivery = None
        if 'delivery_version' in payload:
            # requested_recipients validated this explicit subset. Routing preserves
            # the original text and every collaboration trigger contains an @.
            if payload.get('recipients') != ['codex'] or '@' in content:
                self.send_json(400, {'error': '本次只读仅单发给 Codex，请移除 @ 提及及广播。'})
                return
            delivery = self.delivery_post({k:v for k,v in payload.items() if k not in extra})
            if not delivery:
                return

        scope = audience.members if audience else recipients
        if "grok" in scope and not self.resolve_grok_command():
            if len(recipients) == 1 or payload.get('recipients') is not None:
                self.send_json(503, {
                    "error": "Grok CLI 不可用，请刷新可用名单后重试；也可设置 GROK_CLI 为 grok.exe 的完整路径。"
                })
                return
            # A missing Grok never blocks a broadcast to the other Agents.
            recipients = [agent_id for agent_id in recipients if agent_id != "grok"]
            agent_prompts.pop("grok", None)

        if "codex" in scope and not self.resolve_codex_command():
            self.send_json(503, {
                "error": "找不到 Codex CLI。请确认已安装 Codex；也可以设置 CODEX_CLI 为 codex.exe 的完整路径。"
            })
            return
        if "deepseek-harness" in scope:
            try:
                if not any(agent["agent_id"] == "deepseek-harness" for agent in self.fetch_agents()):
                    self.send_json(409, {"error": "DeepSeek Harness 尚未登记到 agent_bridge。"})
                    return
            except sqlite3.Error as error:
                self.send_json(503, {"error": str(error)})
                return
            if not self.resolve_dsh_command():
                self.send_json(503, {
                    "error": "找不到 dsh CLI。请在 DeepSeek Harness 桌面端的“Manage dsh Command”中安装命令，重新打开 PowerShell 并重启工作台。"
                })
                return

        coordinator = self.recovery_coordinator() if hasattr(self, 'recovery_coordinator') else None
        if coordinator and coordinator.enabled:
            host = self.headers.get('Host', '')
            if (not self.capability_host_allowed() or self.headers.get('Origin') != 'http://' + host
                    or not secrets.compare_digest(self.headers.get('X-Capability-Token', ''), self.CAPABILITY_TOKEN)):
                self.send_json(403, {'error': '同源授权无效，本次未关闭旧任务。'})
                return
            if (self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding')
                    or set(payload) - extra - {'content', 'conversation_id', 'recipients', 'delivery_version'}):
                self.send_json(400, {'error': 'Invalid new-request fields or encoding'})
                return
        try:
            recoverable = {agent: coordinator.pending_source(agent, conversation_id) for agent in recipients} if coordinator else {}
        except (RecoveryConflict, sqlite3.Error, OSError, RuntimeError) as error:
            self.send_json(503, {'error': str(error)})
            return
        with self.ACTIVE_RUNS_LOCK:
            active_run = next(
                (
                    run for run in self.ACTIVE_RUNS.values()
                    if run["conversation_id"] == conversation_id
                    and run["agent_id"] in scope
                ),
                None,
            )
        # Linearize each submission once, before creating messages or recovering old ownership.
        try:
            model_snapshot = (model_settings.load(self.model_database()) if hasattr(self, 'model_database')
                              else model_settings.defaults())
        except (ValueError, OSError):
            self.send_json(503, {'error': '模型设置不可读取，已停止发送，请检查设置文件。'})
            return
        connection = self.connect_workbench(timeout=10)
        try:
            connection.execute("BEGIN IMMEDIATE")
            if audience:
                try:
                    active_members = self.desktop_members()
                    if member_scope.request_scope(active_members, payload) != audience:
                        raise ValueError('名单已变更，请重新核对。')
                    prior = member_scope.prepare(connection, conversation_id, payload, audience, active_members)
                    if not prior:
                        shared_rooms.admit(connection, conversation_id, payload)
                except ValueError as error:
                    prior = 409, {'error': str(error)}
                if prior:
                    connection.rollback()
                    self.send_json(*prior)
                    return
            recipient_placeholders = ", ".join("?" for _ in scope)
            pending_rows = connection.execute(
                f"""SELECT sender_id,id FROM workbench_messages
                    WHERE conversation_id = ? AND sender_id IN ({recipient_placeholders})
                      AND status = 'pending'
                    """,
                (conversation_id, *scope),
            ).fetchall()
            pending = next((row for row in pending_rows if recoverable.get(row[0]) != row[1]), None)
            if pending:
                connection.rollback()
                label = self.AGENT_LABELS.get(pending[0], "DeepSeek Harness")
                self.send_json(409, {
                    "error": label + " 正在处理这段对话。请等待它完成，或只 @ 另一个 Agent。"
                })
                return
            if active_run:
                connection.rollback()
                label = self.AGENT_LABELS.get(active_run["agent_id"], "DeepSeek Harness")
                self.send_json(409, {"error": label + " 的上一条任务尚未完全结束，请稍后重试。"})
                return

            if delivery:
                state = connection.execute(
                    "SELECT state,fresh_required FROM execution_domains WHERE agent_id='codex' AND conversation_id=?",
                    (conversation_id,)).fetchone()
                if recoverable.get('codex') or (state and tuple(state) != ('idle', 0)):
                    connection.rollback()
                    self.send_json(409, {'error': '请先在普通 Codex 对话处理原任务或恢复会话，再单独查询。'})
                    return
                try:
                    reserved = self.server.delivery.consume(conversation_id, delivery)
                    unstarted.callback(self.server.delivery.release, conversation_id, reserved)
                except Unavailable:
                    connection.rollback()
                    self.send_json(409, {'error': '已有查询或页面已过期，请刷新后重新选择。'})
                    return

            grok_diagnostic = (
                conversation_id == os.environ.get("WORKBENCH_GROK_DIAGNOSTIC_CONVERSATION")
                and payload.get("recipients") == ["grok"]
                and recipients == ["grok"]
                and not collaboration
                and not route_message(agent_prompts["grok"])[1]
                and self.capability_host_allowed()
                and self.client_address[0] in {"127.0.0.1", "::1"}
                and not connection.execute(
                    "SELECT 1 FROM workbench_messages WHERE conversation_id=? LIMIT 1",
                    (conversation_id,),
                ).fetchone()
            )
            created_at = self.utc_now()
            user_recipient_id = "all" if len(recipients) > 1 else recipients[0]
            user_cursor = connection.execute(
                """INSERT INTO workbench_messages
                   (conversation_id, sender_id, recipient_id, content, created_at, status)
                   VALUES (?, 'user', ?, ?, ?, 'completed')""",
                (conversation_id, user_recipient_id, content, created_at),
            )
            assistant_message_ids = {}
            for agent_id in recipients:
                assistant_cursor = connection.execute(
                    """INSERT INTO workbench_messages
                       (conversation_id, sender_id, recipient_id, content, created_at, status)
                       VALUES (?, ?, 'user', '', ?, 'pending')""",
                    (conversation_id, agent_id, created_at),
                )
                assistant_message_ids[agent_id] = assistant_cursor.lastrowid
                if collaboration:
                    register_entry_attempt(connection, assistant_cursor.lastrowid, agent_id,
                                           conversation_id, agent_prompts[agent_id])
            user_message_id = user_cursor.lastrowid
            if audience:
                member_scope.record(connection, conversation_id, payload, audience,
                                    user_message_id, assistant_message_ids, collaboration)
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            self.send_json(503, {"error": str(error)})
            return
        finally:
            connection.close()

        recovery_results = {}
        dispatch_recipients = []
        # Only writers from the very same broadcast may queue behind one another.
        write_turn = threading.Lock() if audience and audience.files_mode == 'write' else None
        for agent_id in recipients:
            message_id = assistant_message_ids[agent_id]
            try:
                recovery_results[agent_id] = coordinator.close_for_request(agent_id, conversation_id, message_id, user_message_id=user_message_id) if coordinator and not delivery else None
                self.register_active_run(message_id, conversation_id, agent_id)
                with self.ACTIVE_RUNS_LOCK:
                    run = self.ACTIVE_RUNS[message_id]
                    if audience:
                        run['member_scope'] = audience
                        run['write_turn'] = write_turn
                    run['model_settings_required'] = True
                    run['model_settings'] = model_settings.validate_snapshot(model_snapshot)
                    if delivery:
                        grant = run['delivery'] = Grant(self.server.delivery, reserved, conversation_id,
                                                        user_message_id, message_id)
                        unstarted.pop_all()
                        unstarted.callback(self.finish_delivery, run, grant)
            except (RecoveryConflict, sqlite3.Error, OSError, RuntimeError, ValueError) as error:
                self.fail_unstarted_request(
                    message_id, (conversation_id, agent_id, 'user', created_at), error,
                    managed_ordinary=audience is not None and not collaboration)
                continue
            dispatch_recipients.append(agent_id)
        if grok_diagnostic and 'grok' in dispatch_recipients:
            with self.ACTIVE_RUNS_LOCK:
                self.ACTIVE_RUNS[assistant_message_ids["grok"]]["grok_diagnostic"] = True

        try:
            self.send_json(202, {
                "conversation_id": conversation_id,
                "user_message_id": user_message_id,
                "assistant_message_ids": assistant_message_ids,
                "recipients": recipients,
                "status": "accepted",
                "recovery": recovery_results,
            })
        finally:
            # These messages are committed; an unavailable ACK must not strand them.
            for agent_id in dispatch_recipients:
                message_id = assistant_message_ids[agent_id]
                try:
                    threading.Thread(
                        target=partial(self.delivery_task, run, grant) if delivery else self.run_agent_task,
                        args=(agent_id, conversation_id, agent_prompts[agent_id], message_id, user_message_id),
                        daemon=True,
                    ).start()
                    if delivery:
                        unstarted.pop_all()  # The worker now owns cleanup, even if the ACK was lost.
                except Exception as error:
                    # No response retry: persist only this fixed, unadmitted source.
                    self.fail_unstarted_request(
                        message_id, (conversation_id, agent_id, 'user', created_at), error,
                        managed_ordinary=audience is not None and not collaboration)

    def delivery_task(self, run, grant, *args):
        try:
            with self.ACTIVE_RUNS_LOCK:
                if self.ACTIVE_RUNS.get(grant.mid) is not run or run.get('delivery') is not grant:
                    return
            self.run_agent_task(*args)
        finally:
            self.finish_delivery(run, grant)

    def finish_delivery(self, run, grant):
        # Dispatch skips an already cancelled message before claiming its run.
        # Stop is irreversible. Never nest the state and registry locks.
        with run['state_lock']:
            claimed = run['claimed'] or run['execution'] is not None
            cancelled = run['cancel_requested']
        with self.ACTIVE_RUNS_LOCK:
            if self.ACTIVE_RUNS.get(grant.mid) is run and run.get('delivery') is grant:
                if claimed:
                    return  # The owning worker still has to finish.
                if cancelled:
                    del self.ACTIVE_RUNS[grant.mid]
        grant.close()

    def fail_unstarted_request(self, message_id, source, error, *, managed_ordinary=False):
        """Close only this committed source if registration/start never admitted it."""
        try:
            with self.ACTIVE_RUNS_LOCK:
                original = self.ACTIVE_RUNS.get(message_id)
            with original['state_lock'] if original else nullcontext():
                if original and (original['claimed'] or original.get('execution')):
                    raise RecoveryConflict('Worker already entered execution')
                with closing(self.connect_workbench(timeout=10)) as db, db:
                    db.execute('BEGIN IMMEDIATE')
                    require_source_authority(db, message_id, mode='admission_failure', source=source)
                    notice = ('本次发送未通过启动检查。请核对成员名单、项目授权和运行状态。工作台未自动重发。'
                              if managed_ordinary else '本次新请求未启动：' + str(error)[:1000])
                    db.execute("UPDATE workbench_messages SET status='failed',content=? WHERE id=? AND status='pending'",
                               (notice, message_id))
            with self.ACTIVE_RUNS_LOCK:
                if original is not None and self.ACTIVE_RUNS.get(message_id) is original:
                    self.ACTIVE_RUNS.pop(message_id)
        except Exception:
            logging.error('Unable to record worker startup failure for message %s', message_id,
                          exc_info=not managed_ordinary)

    def log_message(self, format: str, *args: object) -> None:
        print("[%s] %s" % (self.log_date_time_string(), format % args))
