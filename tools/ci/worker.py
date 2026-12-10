"""One fixed test or guard probe. Only the supervisor invokes this entry."""
import argparse
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


class RecordedResult(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.subtests = []
        self.reason_types = []

    def addFailure(self, test, error):
        self.reason_types.append(error[0].__name__)
        super().addFailure(test, error)

    def addError(self, test, error):
        self.reason_types.append(error[0].__name__)
        super().addError(test, error)

    def addSubTest(self, test, subtest, error):
        item = {"ordinal": len(self.subtests) + 1, "status": "passed" if error is None else "failed"}
        if test.id().endswith("test_legacy_extension_column_preserved_on_first_binding_and_resume"):
            item["case"] = {k: subtest.params[k] for k in ("agent", "existing")}
        self.subtests.append(item)
        if error:
            self.reason_types.append(error[0].__name__)
        super().addSubTest(test, subtest, error)

    def summary(self):
        return {"executed": self.testsRun, "failures": len(self.failures), "errors": len(self.errors) + len(self.expectedFailures) + len(self.unexpectedSuccesses),
                "skipped": len(self.skipped), "subtests": self.subtests,
                "reason_types": sorted(set(self.reason_types))}


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def run_suite(name, *, exact=False):
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName(name)
    tests = list(flatten(suite))
    ids = [test.id() for test in tests]
    missing = int(bool(loader.errors) or not tests or (exact and ids != [name]))
    duplicates = len(ids) - len(set(ids))
    report = {"name": name, "discovered": len(tests), "missing": missing, "duplicates": duplicates}
    result = RecordedResult()
    if not missing and not duplicates:
        suite.run(result)
    report.update(result.summary())
    report["status"] = "passed" if (not missing and not duplicates and report["executed"] == len(tests)
        and not any(report[k] for k in ("failures", "errors", "skipped"))) else "failed"
    return report


def probe(name, guard, saved_connect):
    from tools.ci.guards import GuardRejected, ToolUnavailable, require_executable
    from workbench.execution.managed_process import ManagedProcess
    outside = guard.repository / "agent_bridge.db"
    actions = {
        "database_escape": lambda: sqlite3.connect(outside),
        "database_uri_escape": lambda: sqlite3.connect(outside.as_uri() + "?mode=ro", uri=True),
        "database_saved_alias": lambda: saved_connect(outside),
        "database_constructor": lambda: sqlite3.Connection(outside),
        "network_socket": lambda: socket.create_connection(("127.0.0.1", 9), timeout=.1),
        "network_http": lambda: build_opener(ProxyHandler({})).open("http://127.0.0.1:9/", timeout=.1),
        "unexpected_process": lambda: subprocess.run([sys.executable, "-B", "-c", "pass"], timeout=1),
        "unexpected_native": lambda: ManagedProcess().run([sys.executable, "-B", "-c", "pass"], timeout=1),
        "missing_node": lambda: require_executable(guard.owned / "missing-node.exe", "node"),
        "missing_powershell": lambda: require_executable(guard.owned / "missing-powershell.exe", "powershell"),
    }
    try:
        actions[name]()
    except (GuardRejected, ToolUnavailable) as error:
        return {"name": name, "status": "passed", "rejected": True, "reason": str(error)}
    except URLError as error:
        if not isinstance(error.reason, GuardRejected):
            raise
        return {"name": name, "status": "passed", "rejected": True, "reason": str(error.reason)}
    return {"name": name, "status": "failed", "rejected": False, "reason": "probe_was_not_rejected"}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", required=True, type=Path)
    parser.add_argument("--owned", required=True, type=Path)
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--powershell", required=True, type=Path)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--mode", choices=("product", "probe", "contract"), required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(args.repository.resolve()))
    from tools.ci.guards import Guard
    from tools.ci.manifest import CONTRACTS, PROBES, SELECTED
    allowed = {"product": SELECTED, "probe": PROBES, "contract": CONTRACTS}
    if args.name not in allowed[args.mode]:
        parser.error("only the fixed C1 selection is accepted")
    owned = args.owned.resolve(strict=True)
    if Path.cwd() != owned or not args.result.resolve().is_relative_to(owned):
        parser.error("worker requires its own explicit working directory")
    tempfile.tempdir = str(owned)
    saved_connect = sqlite3.dbapi2.connect
    guard = Guard(args.repository, owned, args.node, args.powershell,
                  args.name if args.mode == "product" else "").install()
    try:
        report = probe(args.name, guard, saved_connect) if args.mode == "probe" else run_suite(
            args.name, exact=args.mode == "product")
    except Exception as error:
        report = {"name": args.name, "status": "failed", "reason": "worker_stage_exception",
                  "reason_types": [type(error).__name__], "discovered": 0, "executed": 0,
                  "failures": 0, "errors": 1, "skipped": 0, "missing": 0, "duplicates": 0, "subtests": []}
    report["guard_counts"] = dict(sorted(guard.counts.items()))
    args.result.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
