"""C2-only native policy. Evidence is bound to one CLI image and model profile.

The host packet budget excludes native fixed instructions. ManagedProcess is a
lifetime boundary, not an OS-wide read/network sandbox. This policy never falls
back to ordinary workbench permissions or resumes an old CLI session.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil

from workbench.adapters.parallel_policy import _features, _servers
from workbench.execution.managed_process import ManagedProcess
from .common import DocsError, atomic_json, digest, read_json, strict_json

POLICY = "docs_text_v2"
# Official rust-v0.174.0-alpha.17 x86_64 Windows release, stored independently
# of the desktop app so an app update cannot remove the verified runtime.
VERIFIED_SHA256 = "c6daa68b459c8065c5b44209be4cdf3863e4faafa9a82de95e9f46a9cc732b4c"
MODEL = "gpt-6-sol"
# Bound to the exact CLI image and derived single-model catalog below. The
# original image's feature switches alone do not remove additional_tools.
TOOL_PROOF_VERIFIED = True
BUNDLED_MODEL_SHA256 = "d01cf0f69dc52de399e9a4f06f90f9f281a9dca3fa1bcf13434ab0bb33036fb9"
CATALOG_SHA256 = "521a67c8a7a6aa8deafa6392183eb3af2c6bc9d52b90a8fa9d5ed17d2885f783"
DISABLED_FEATURES = ('api_key_cyber_access_programs',
 'api_key_model_discovery',
 'apps',
 'auth_elicitation',
 'bedrock_setup_wizard',
 'browser_annotation_api',
 'browser_use',
 'browser_use_external',
 'browser_use_full_cdp_access',
 'cli_daybreak',
 'code_mode_host',
 'code_mode_host_output_truncation',
 'code_mode_interrupt',
 'collaboration_modes',
 'compaction_image_budget',
 'computer_use',
 'concurrent_reasoning_summaries',
 'content_item_kinds',
 'daemon_auto_start',
 'daemon_updates',
 'deferred_tool_world_state',
 'enable_request_compression',
 'fast_mode',
 'gateway_setup_wizard',
 'gcp_setup_wizard',
 'goals',
 'guardian_approval',
 'guardian_include_additional_context',
 'guardian_reuse_parent_compaction',
 'hooks',
 'image_generation',
 'in_app_browser',
 'in_app_chat',
 'in_app_dictation',
 'in_app_local_automation',
 'in_app_updates',
 'in_app_voice',
 'incremental_tools',
 'incremental_tools_legacy',
 'incremental_tools_legacy_gcp',
 'instant_interrupt',
 'item_ids',
 'mcp_connection_sharing',
 'mcp_lazy_stdio_startup',
 'mcp_oauth_refresh_coordination',
 'mcp_shared_repl_cwd',
 'mentions_v2',
 'multi_agent',
 'plugin_sharing',
 'plugins',
 'prediction_preserve_parent_tools',
 'realtime_conversation',
 'reasoning_effort_override',
 'remote_plugin',
 'resize_all_images',
 'retain_client_tool_outputs',
 'secret_auth_storage',
 'shell_snapshot',
 'shell_tool',
 'skill_mcp_dependency_install',
 'sleep_tool',
 'sqlite',
 'steer',
 'system_proxy_fallback',
 'terminal_resize_reflow',
 'tool_call_mcp_elicitation',
 'tool_search_always_defer_mcp_tools',
 'tool_suggest',
 'tui_app_server',
 'tui_workspace',
 'ultrafast_mode',
 'unbounded_connection_retries',
 'unified_exec',
 'unified_exec_tty',
 'unified_image_budget',
 'untrusted_as_tool_output',
 'view_image',
 'workspace_dependencies',
 'worktrees',
 'write_stdin_approval')
REMAINING_FEATURES = frozenset({"daemon_updates", "item_ids", "realtime_conversation", "resize_all_images",
    "terminal_resize_reflow", "tool_search_always_defer_mcp_tools", "tui_app_server", "unified_exec", "worktrees"})
CONFIG = (
    'project_doc_max_bytes=0', 'skills.include_instructions=false', 'developer_instructions=""',
    'web_search="disabled"', 'approval_policy="never"', 'sandbox_mode="read-only"',
    'analytics.enabled=false', 'notify=[]', 'model_provider="openai"',
    'features.multi_agent_v2={enabled=false,disable_native_tools=true}',
    'agents.enabled=false', 'tools.experimental_request_user_input.enabled=false',
    'tools.update_plan.enabled=false',
)


def native_environment(environment):
    result = {}
    for key, value in environment.items():
        upper = key.upper()
        if upper.startswith(("GIT_", "OPENAI_")) or (upper.startswith("CODEX_") and upper != "CODEX_HOME"):
            continue
        if any(part in upper for part in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            continue
        result[key] = value
    return result


def check_image(executable):
    path = Path(executable).resolve(strict=True)
    if not path.is_file():
        raise DocsError("generation_unavailable", "未找到受支持的Codex原生程序", 503)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != VERIFIED_SHA256:
            raise DocsError("generation_unavailable", "Codex版本尚无匹配的资料问答权限证据，未启动生成", 503)
    return str(path)


def check_tool_proof():
    if not TOOL_PROOF_VERIFIED:
        raise DocsError("generation_unavailable", "当前Codex策略仍暴露原生工具，资料问答生成暂不可用；未发送问题或资料", 503)


def check_global_instructions(environment):
    home = Path(environment.get("USERPROFILE", str(Path.home())))
    codex_home = Path(environment.get("CODEX_HOME", str(home / ".codex")))
    for name in ("AGENTS.md", "AGENTS.override.md"):
        path = codex_home / name
        if path.exists() or path.is_symlink():
            raise DocsError("generation_unavailable", "Codex全局指令存在；当前C2策略无法排除它，未启动生成", 503)


class NativePolicy:
    def __init__(self, executable, cwd, environment, cancelled):
        check_tool_proof()
        if os.name != "nt":
            raise DocsError("generation_unavailable", "资料问答原生生成当前要求Windows Job执行", 503)
        self.executable = check_image(executable)
        self.cwd = str(Path(cwd).resolve(strict=True))
        self.environment = native_environment(environment)
        self.cancelled = cancelled
        check_global_instructions(self.environment)
        self.args = [arg for feature in DISABLED_FEATURES for arg in ("--disable", feature)]
        self.args += [arg for item in CONFIG for arg in ("-c", item)]
        # exec ignores config.toml; its metadata subcommands have no equivalent
        # flag. Probe them in an owned empty home, retaining normal native
        # authentication only for the actual exec invocation.
        self.metadata_home = Path(self.cwd) / "policy-metadata-home"
        self.metadata_home.mkdir()
        bundled = strict_json(self._probe(["debug", "models", "--bundled"]))
        selected = [model for model in bundled["models"] if model.get("slug") == MODEL]
        if len(selected) != 1 or digest(selected[0]) != BUNDLED_MODEL_SHA256:
            raise DocsError("generation_unavailable", "Codex内置模型定义与已核版本不一致，未启动生成", 503)
        model = selected[0]
        model.update(tool_mode="direct", multi_agent_version="disabled", supports_search_tool=False,
                     experimental_supported_tools=[], apply_patch_tool_type=None)
        catalog = {"models": [model]}
        if digest(catalog) != CATALOG_SHA256:
            raise DocsError("policy_changed", "资料模型目录与已核无工具定义不一致", 503)
        self.catalog_path = Path(self.cwd) / "model-catalog.json"
        atomic_json(self.catalog_path, catalog)
        self.args += ["-c", "model_catalog_json=" + json.dumps(str(self.catalog_path))]
        servers = _servers(self._probe([*self.args, "mcp", "list", "--json"]))
        if any(not name.replace("_", "").replace("-", "").isalnum() for name in servers):
            raise DocsError("generation_unavailable", "Codex扩展配置名称无法安全固定", 503)
        self.args += [arg for name in sorted(servers) for arg in ("-c", f"mcp_servers.{name}.enabled=false")]
        self.fingerprint = self.check()

    def _probe(self, args):
        environment = dict(self.environment, CODEX_HOME=str(self.metadata_home))
        result = ManagedProcess().run([self.executable, *args], cwd=self.cwd, env=environment,
                                      timeout=10, capture_limit=1024 * 1024, cancelled=self.cancelled.is_set)
        if result.outcome != "completed" or result.returncode != 0 or not result.dispatch_allowed:
            raise DocsError("generation_unavailable", "无法核验Codex有效限制，未启动生成", 503)
        return result.stdout.decode("utf-8", errors="strict")

    def check(self):
        check_tool_proof()
        check_image(self.executable)
        check_global_instructions(self.environment)
        if digest(read_json(self.catalog_path, max_bytes=262144)) != CATALOG_SHA256:
            raise DocsError("policy_changed", "资料模型目录已变化，未启动生成", 503)
        features = _features(self._probe([*self.args, "features", "list"]))
        servers = _servers(self._probe([*self.args, "mcp", "list", "--json"]))
        if (any(enabled and name not in REMAINING_FEATURES for name, enabled in features.items())
                or any(servers.values())):
            raise DocsError("policy_changed", "Codex有效工具限制不匹配，未启动生成", 503)
        fingerprint = digest({"image": VERIFIED_SHA256, "model": MODEL, "features": features,
                              "catalog": CATALOG_SHA256, "servers": servers, "args": self.args})
        if hasattr(self, "fingerprint") and fingerprint != self.fingerprint:
            raise DocsError("policy_changed", "Codex限制在准备后发生变化，未启动生成", 503)
        return fingerprint

    def command(self, output_path, schema_path=None):
        output = Path(output_path)
        if not output.is_absolute() or output.parent != Path(self.cwd):
            raise DocsError("policy_changed", "输出位置不在本次原生临时目录", 503)
        self.check()
        schema_args = []
        if schema_path is not None:
            schema = Path(schema_path)
            if not schema.is_absolute() or schema.parent != Path(self.cwd) or not schema.is_file():
                raise DocsError("policy_changed", "结果结构文件不属于本次原生目录", 503)
            schema_args = ["--output-schema", str(schema)]
        return [self.executable, *self.args, "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral",
                "--skip-git-repo-check", "--sandbox", "read-only", "--cd", self.cwd, "--json",
                "--model", MODEL, *schema_args, "--output-last-message", str(output), "-"]


def availability(executable=None, environment=None):
    try:
        check_tool_proof()
        selected = executable or shutil.which("codex")
        if not selected or os.name != "nt":
            raise DocsError("generation_unavailable", "尚无可用的Windows Codex原生程序", 503)
        check_image(selected)
        check_global_instructions(environment or os.environ)
        return {"available": True, "reason": "版本策略可用；正式调用前仍复核权限、准入和账号结果", "policy": POLICY, "model": MODEL}
    except DocsError as error:
        return {"available": False, "reason": str(error), "policy": POLICY, "model": MODEL}
    except (OSError, RuntimeError, ValueError):
        # System diagnostics may contain local filenames. Only publish policy messages.
        return {"available": False, "reason": "无法读取资料程序或配置", "policy": POLICY, "model": MODEL}
