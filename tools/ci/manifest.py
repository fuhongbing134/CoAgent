"""The audited C1 product selection; never use discovery in its place."""
VERSION = 1
PREFIX = "tests.unit."
SELECTED = tuple(PREFIX + name for name in (
    "test_collaboration_entry.EntryTests.test_protocol_envelope",
    "test_collaboration_entry.EntryTests.test_invitation_and_questions",
    "test_collaboration_foundation.FoundationTests.test_invalid_graphs",
    "test_collaboration_batches.BatchTests.test_dedup_and_dependency_validation",
    "test_collaboration_batches.BatchTests.test_wait_all_failure_and_late_completion",
    "test_collaboration_lifecycle.LifecycleTests.test_budget_preserves_owner_and_final_slots",
    "test_collaboration_lifecycle.LifecycleTests.test_early_delivery_has_material_and_single_final_call",
    "test_execution_tracking.ExecutionTrackingTests.test_complete_and_repeat",
    "test_execution_tracking.ExecutionTrackingTests.test_unknown_retains_domain_until_confirmed",
    "test_execution_tracking.ExecutionTrackingTests.test_reservation_and_finish_rollback_together",
    "test_execution_recovery.RecoveryTests.test_legacy_extension_column_preserved_on_first_binding_and_resume",
    "test_capabilities.FrontendTests.test_polling_regressions",
    "test_daily_startup.DailyStartupTests.test_existing_database_and_defaults_reach_the_service_command",
    "test_daily_startup.DailyStartupTests.test_missing_database_is_not_created_and_service_is_not_invoked",
    "test_managed_process.ManagedProcessTests.test_stdio_unicode_environment_and_nonzero",
    "test_managed_process.ManagedProcessTests.test_creation_membership_and_suspended_callbacks",
))
PROBES = ("database_escape", "database_uri_escape", "database_saved_alias",
          "database_constructor", "network_socket", "network_http",
          "unexpected_process", "unexpected_native", "missing_node", "missing_powershell")
CONTRACTS = ("tests.unit.test_offline_ci", "tests.unit.test_demo_builder", "tests.unit.test_ci_artifacts")
STDIO_SOURCE = ("import sys,os;print(sys.stdin.read());print(os.environ['JOB_TEST']);"
                "print('err',file=sys.stderr);sys.exit(7)")
WORKER_TIMEOUT = 45
OVERALL_TIMEOUT = 900


def validate_selection(ids=SELECTED):
    if len(ids) != 16 or len(set(ids)) != len(ids) or tuple(ids) != SELECTED:
        raise ValueError("fixed_manifest_mismatch")
    return ids
