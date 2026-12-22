"""Single-call, tool-restricted work after C02 approval. No R6 capability changes."""

import hashlib
import json
from pathlib import Path

from workbench.adapters import model_selection
from workbench.agents.model_settings import DEFAULT
from workbench.adapters.parallel_policy import (
    CODEX_01773_CATALOG_SHA256, CODEX_01773_CONFIG, NativeTextPolicy, VERIFIED_BINARIES,
    _codex_fingerprint, _features, _probe, _restricted_catalog, model_arguments,
)


# 0.179.0 has the same pinned bundled and restricted catalogs as 0.177.3.
# This image is admitted only for a new ephemeral session with no project input.
CODEX_01790_SHA256 = "d16db4bf23e2cb0bac36c326dbb3d36a391157c22d8f2fe4e078da11613570ce"
GROK_1077_SHA256 = "6b757512d240a6439535ca75aad039e581d00f17ba8e937112fd0dbaadf1bc81"
EXEC_FLAGS = ("--ignore-user-config", "--ignore-rules", "--no-subagents")


def grok_supported(choice):
    # New R6 versions do not automatically become eligible for corrected work.
    return choice == DEFAULT and VERIFIED_BINARIES["grok"] == GROK_1077_SHA256


def guard_signature(codex_command, grok_command, settings):
    """Local eligibility at reservation and confirmation. No subprocess or model calls."""
    try:
        agents = settings["agents"]
        if agents["codex"] != DEFAULT or not grok_supported(agents["grok"]):
            return None
        identities = []
        for agent, command, required in (("codex", codex_command, CODEX_01790_SHA256),
                                         ("grok", grok_command, GROK_1077_SHA256)):
            if not command or not Path(command).is_absolute():
                return None
            path = Path(command).resolve(strict=True)
            # The model picker caches file hashes by resolved path, length and timestamps.
            if model_selection._digest(path) != required:
                return None
            identities.append((agent, str(path), required))
        return hashlib.sha256(json.dumps(["corrected_text_v1", identities]).encode()).hexdigest()
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None


def minimal_environment(environment, agent):
    allowed = {
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "PROCESSOR_ARCHITECTURE",
        "TMP", "TEMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE",
    }
    if agent == "codex":
        allowed.update(("CODEX_HOME", "OPENAI_API_KEY", "CODEX_API_KEY"))
    else:
        allowed.update(("GROK_HOME", "GROK_CONFIG", "GROK_API_KEY", "XAI_API_KEY"))
    return {k: v for k, v in environment.items() if k.upper() in allowed}


def _metadata_environment(environment, directory):
    # The metadata subcommands lack exec's --ignore-user-config switch.
    env = {k: v for k, v in environment.items() if k.upper() in (
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "PROCESSOR_ARCHITECTURE")}
    env.update(dict.fromkeys(("TMP", "TEMP", "USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA",
                              "CODEX_HOME"), str(directory)))
    return env


class CorrectedCodex(NativeTextPolicy):
    def check_command(self, command):
        index = len(self.args) + 2
        if tuple(command[index:index + len(EXEC_FLAGS)]) != EXEC_FLAGS:
            raise RuntimeError("Missing Codex isolation options")
        super().check_command(command[:index] + command[index + len(EXEC_FLAGS):])
        return hashlib.sha256(json.dumps(command, ensure_ascii=False).encode()).hexdigest()

    def check_files(self):
        if model_selection._digest(self.executable) != CODEX_01790_SHA256:
            raise RuntimeError("Codex changed after selection")
        path = self.catalog_path
        if (path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024
                or hashlib.sha256(path.read_bytes()).hexdigest() != CODEX_01773_CATALOG_SHA256):
            raise RuntimeError("Restricted Codex catalog changed")
        # The ordinary selector revalidates the pinned desktop menu separately.
        # Do not pass an R6 fallback catalog into the desktop picker.

    def check(self):
        self.check_files()
        metadata = _metadata_environment(self.environment, self.catalog_path.parent)
        if _codex_fingerprint(self.executable, self.args, self.cwd, metadata, self.cancelled) != self.fingerprint:
            raise RuntimeError("Restricted Codex settings changed")


def prepare_corrected_codex(executable, cwd, environment, *, policy_dir, model, effort, cancelled):
    if model_selection._digest(executable) != CODEX_01790_SHA256 or dict(model=model, effort=effort) != DEFAULT:
        raise RuntimeError("Unsupported corrected-work Codex configuration")
    executable, cwd = Path(executable).resolve(strict=True), Path(cwd).resolve(strict=True)
    metadata = _metadata_environment(environment, policy_dir)
    model_args = model_arguments("codex", model, effort)
    catalog = _restricted_catalog(executable, cwd, metadata, cancelled, policy_dir, model, effort)
    features = _features(_probe(executable, [*model_args, "features", "list"], cwd, metadata, cancelled))
    args = list(model_args)
    for name, active in sorted(features.items()):
        if active:
            args.extend(("--disable", name))
    for setting in (*CODEX_01773_CONFIG, 'approval_policy="never"', 'web_search="disabled"',
                    'sandbox_mode="read-only"', 'model_catalog_json=' + json.dumps(str(catalog))):
        args.extend(("-c", setting))
    fingerprint = _codex_fingerprint(executable, args, cwd, metadata, cancelled)
    return CorrectedCodex("codex", str(executable), tuple(args), fingerprint, str(cwd),
                          dict(environment), cancelled, model_args, CODEX_01790_SHA256, catalog)
