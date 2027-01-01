"""Run the fixed C1 checks offline. Never invokes an Agent CLI or the workbench."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY))
from tools.ci.guards import ToolUnavailable, minimal_environment, require_executable
from tools.ci.manifest import CONTRACTS, OVERALL_TIMEOUT, PROBES, SELECTED, VERSION, WORKER_TIMEOUT, validate_selection
from workbench.execution.managed_process import ManagedProcess


class PreparationError(RuntimeError):
    pass


def fresh_output(path):
    path = Path(os.path.abspath(path))
    if path.exists() or path.is_symlink():
        raise ValueError("output_must_be_new")
    if not path.parent.is_dir():
        raise ValueError("output_parent_missing")
    for ancestor in (path.parent, *path.parent.parents):
        if ancestor.is_symlink() or ancestor.is_junction():
            raise ValueError("output_alias_rejected")
    path.mkdir()
    return path


def version_command(command, owned, environment):
    result = ManagedProcess().run(command, cwd=owned, env=environment, timeout=15,
                                  settle_timeout=5, cleanup_timeout=5, capture_limit=65536)
    if result.returncode != 0 or result.outcome != "completed" or result.exit_evidence != "confirmed":
        raise PreparationError("version_or_source_query_failed")
    return result.stdout.decode("utf-8", errors="strict").strip()


def source_identity(repository, owned, environment):
    git = shutil.which("git")
    if not git:
        raise PreparationError("git_unavailable")
    prefix = [str(Path(git).resolve()), "--no-optional-locks", "-C", str(repository)]
    revision = version_command([*prefix, "rev-parse", "HEAD"], owned, environment)
    dirty = version_command([*prefix, "status", "--porcelain", "--untracked-files=normal"], owned, environment)
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        raise PreparationError("source_revision_unavailable")
    files = {repository / "web_chat.py", repository / "start_workbench.ps1",
             repository / "tests/unit/test_frontend.cjs", repository / "tests/unit/test_req024_availability.cjs",
             repository / "tests/fixtures/shared_recipients.json",
             repository / ".github/workflows/offline-ci.yml"}
    for name in SELECTED:
        files.add(repository / (name.rsplit(".", 2)[0].replace(".", "/") + ".py"))
    for directory in ("workbench", "tools/ci", "tools/demo"):
        files.update((repository / directory).rglob("*.py"))
    files.update(repository / (name.replace(".", "/") + ".py") for name in CONTRACTS)
    files.update((repository / "examples/demo").rglob("*.json"))
    files.update((repository / "tools/demo").rglob("*.html"))
    hashes = {path.relative_to(repository).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(files) if path.is_file()}
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    return {"revision": revision, "dirty": bool(dirty), "effective_sources_sha256": digest,
            "effective_files": hashes}


def invoke_worker(repository, owned, node, powershell, mode, name, timeout=WORKER_TIMEOUT):
    owned.mkdir()
    result_path = owned / "worker-result.json"
    environment = minimal_environment(owned, node, powershell)
    command = [sys.executable, "-B", str(repository / "tools/ci/worker.py"),
               "--repository", str(repository), "--owned", str(owned), "--node", str(node),
               "--powershell", str(powershell), "--result", str(result_path),
               "--mode", mode, "--name", name]
    result = ManagedProcess().run(command, cwd=owned, env=environment, timeout=timeout,
        settle_timeout=5, cleanup_timeout=5, capture_limit=256 * 1024)
    record = {"name": name, "status": "failed", "reason": "worker_report_missing"}
    if result_path.is_file() and not result_path.is_symlink() and result_path.stat().st_size <= 256 * 1024:
        try:
            record = json.loads(result_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError):
            record = {"name": name, "status": "failed", "reason": "worker_report_invalid"}
    record["supervision"] = {"outcome": result.outcome, "returncode": result.returncode,
        "exit_evidence": result.exit_evidence, "error_type": result.error_type}
    if (result.outcome != "completed" or result.returncode != 0 or result.exit_evidence != "confirmed"):
        record["status"] = "failed"
        record.setdefault("reason", "worker_execution_or_cleanup_failed")
    return record


def aggregate(records):
    names = [record["name"] for record in records]
    result = {key: sum(record.get(key, 0) for record in records)
              for key in ("discovered", "executed", "failures", "errors", "skipped", "missing", "duplicates")}
    result["duplicates"] += len(names) - len(set(names))
    subtests = [item for record in records for item in record.get("subtests", [])]
    result["subtests"] = {"executed": len(subtests),
        "failures": sum(item["status"] != "passed" for item in subtests)}
    result["status"] = "passed" if (records and all(record["status"] == "passed" for record in records)
        and result["executed"] == result["discovered"] and not any(result[k] for k in
        ("failures", "errors", "skipped", "missing", "duplicates"))) else "failed"
    result["methods"] = records
    return result


def collect_group(repository, private, node, powershell, mode, names, report, started):
    """Persist each completed observation before an exit-uncertainty abort."""
    records = []
    for index, name in enumerate(names):
        remaining = OVERALL_TIMEOUT - (time.monotonic() - started) - 10
        if remaining <= 0:
            record = {"name": name, "status": "failed", "reason": "overall_deadline"}
        else:
            record = invoke_worker(repository, private / f"{mode}-{index}", node, powershell,
                                   mode, name, timeout=min(WORKER_TIMEOUT, remaining))
        records.append(record)
        if mode == "probe":
            report["guards"] = {"status": "passed" if all(p["status"] == "passed" for p in records) else "failed",
                                "probes": records.copy()}
        else:
            report["products" if mode == "product" else "contracts"] = aggregate(records.copy())
        if remaining > 0 and record.get("supervision", {}).get("exit_evidence") != "confirmed":
            report["phases"]["supervision"] = "failed"
            raise PreparationError("worker_exit_unconfirmed")
    if mode == "probe" and report["guards"]["status"] != "passed":
        raise PreparationError("guard_precondition_failed")
    return records


def run_checks(repository, output, node, powershell):
    """Write only the three public artifacts; private fixtures live elsewhere."""
    validate_selection()
    started = time.monotonic()
    output = fresh_output(output)
    report = {"schema_version": 1, "status": "failed", "source": {}, "environment": {
        "windows": platform.version(), "runner_os": os.environ.get("RUNNER_OS", "local"),
        "image_os": os.environ.get("ImageOS", "local"), "image_version": os.environ.get("ImageVersion", "local"),
        "python": platform.python_version(), "node": None, "powershell": None},
        "manifest": {"version": VERSION, "selected_ids": list(SELECTED), "expected": 16},
        "products": aggregate([]), "guards": {"status": "not_run", "probes": []},
        "contracts": aggregate([]), "phases": {}, "supervision": {
            "per_worker_timeout_seconds": WORKER_TIMEOUT, "overall_seconds": OVERALL_TIMEOUT,
            "all_exits_confirmed": False}, "limits": [
            "Static story is synthetic; it is not a model execution or a parallelism benchmark.",
            "Guards cover the fixed audited paths, not hostile native code or a machine firewall.",
            "No real model, account, business service, or business database is used.",
            "A local run does not establish the separate hosted Actions acceptance criterion."]}
    try:
        if os.name != "nt" or platform.python_version() != "3.13.7":
            raise PreparationError("windows_python_3_13_7_required")
        node = require_executable(node, "node")
        powershell = require_executable(powershell, "powershell")
        with tempfile.TemporaryDirectory(prefix="c1-private-") as directory:
            private = Path(directory).resolve()
            environment = minimal_environment(private, node, powershell)
            # Preparation is outside test workers and may query only these trusted tools.
            node_version = version_command([str(node), "--version"], private, environment)
            ps_version = version_command([str(powershell), "-NoProfile", "-NonInteractive", "-Command",
                "$PSVersionTable.PSVersion.ToString()"], private, environment)
            report["environment"].update(node=node_version.removeprefix("v"), powershell=ps_version)
            if node_version != "v22.20.0" or not ps_version.startswith("5.1."):
                raise PreparationError("fixed_tool_versions_required")
            report["source"] = source_identity(repository, private, environment)
            report["phases"]["preparation"] = "passed"
            groups = (("probe", PROBES), ("product", SELECTED), ("contract", CONTRACTS))
            records = {}
            for mode, names in groups:
                records[mode] = collect_group(repository, private, node, powershell, mode, names, report, started)
            report["guards"] = {"status": "passed" if all(p["status"] == "passed" for p in records["probe"]) else "failed",
                                "probes": records["probe"]}
            report["products"] = aggregate(records["product"])
            report["contracts"] = aggregate(records["contract"])
            products = report["products"]
            if (products["discovered"] != 16 or products["executed"] != 16 or
                    products["subtests"]["executed"] < 6 or len(records["product"][10].get("subtests", [])) != 6):
                products["status"] = "failed"
            all_records = [record for group in records.values() for record in group]
            report["supervision"]["all_exits_confirmed"] = all(
                record.get("supervision", {}).get("exit_evidence") == "confirmed" for record in all_records)
            for key in ("guards", "products", "contracts"):
                report["phases"][key] = report[key]["status"]
            from tools.demo.build_demo import build_demo
            build_demo(output / "demo", report["source"]["revision"])
            report["phases"]["demo"] = "passed"
            report["status"] = "passed" if all(value == "passed" for value in report["phases"].values()) and (
                report["supervision"]["all_exits_confirmed"]) else "failed"
    except (Exception, KeyboardInterrupt) as error:
        report["phases"]["runner"] = "failed"
        report["reason"] = type(error).__name__
        if isinstance(error, (PreparationError, ToolUnavailable)):
            report["reason"] = str(error)
    report["duration_seconds"] = round(time.monotonic() - started, 3)
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = ["# C1 offline checks", "", "Status: " + report["status"], "",
        "Source: " + report["source"].get("revision", "unavailable"),
        "Dirty worktree: " + str(report["source"].get("dirty", "unavailable")), "",
        "| Group | Executed | Failures | Errors | Skipped | Status |", "|---|---:|---:|---:|---:|---|"]
    for key in ("products", "contracts"):
        data = report[key]
        summary.append(f"| {key} | {data['executed']} | {data['failures']} | {data['errors']} | {data['skipped']} | {data['status']} |")
    summary.extend(["", "## Selected product methods", "", "| ID | Status | Reason |", "|---|---|---|"])
    for record in report["products"]["methods"]:
        reason = record.get("reason") or ", ".join(record.get("reason_types", [])) or "none"
        summary.append(f"| {record['name']} | {record['status']} | {reason} |")
    summary.extend(["", "Guard probes: " + report["guards"]["status"],
        "Legacy compatibility subTests: " + str(len(next((m.get("subtests", []) for m in report["products"]["methods"]
            if m["name"] == SELECTED[10]), []))), "", "[Self-contained synthetic story](demo/index.html)", "",
        *["- " + text for text in report["limits"]], ""])
    (output / "summary.md").write_text("\n".join(summary), encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="a new directory with an existing parent")
    parser.add_argument("--node", type=Path, default=shutil.which("node") or "missing-node.exe")
    parser.add_argument("--powershell", type=Path, default=shutil.which("powershell.exe") or "missing-powershell.exe")
    args = parser.parse_args(argv)
    try:
        report = run_checks(REPOSITORY, args.output, args.node, args.powershell)
    except (OSError, ValueError) as error:
        print("C1 output rejected: " + type(error).__name__, file=sys.stderr)
        return 2
    print("C1 checks: " + report["status"])
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
