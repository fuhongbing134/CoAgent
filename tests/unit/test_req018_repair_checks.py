"""B1 static repro and review scope. No checked-out script is run."""
from types import SimpleNamespace
import unittest

from workbench.delivery import repair_checks as checks
from workbench.delivery.reader import Unavailable

PATH = 'workbench/mathx.py'
PATHS = (PATH,)
OTHER = 'workbench/more.py'
TEST = 'tests/test_mathx.py'
DOC = 'docs/mathx.md'
ADD = 'def add(a,b): return a + b\n'
BASE = ADD + 'value = add(1, 0)\n'
HEAD = ADD + 'value = add(1)\n'
FIXED = ADD + 'value = add(1, 2)\n'
FIX = {PATH: FIXED}


def snapshot(head=HEAD, base=BASE):
    return SimpleNamespace(files={PATH: head}, base={PATH: base}, eligible=[PATH])


class StaticChecks(unittest.TestCase):
    def test_local_parameter_cause_is_stable_and_diagnostic_never_contains_source(self):
        source = snapshot()
        key = checks.diagnose(source, {}, PATHS)
        self.assertRegex(key, r'^[0-9a-f]{64}$')
        self.assertEqual(key, checks.diagnose(snapshot('\n' + HEAD), {}, PATHS))
        still_bad = {PATH: ADD + 'value = add("private string")\n'}
        self.assertEqual(key, checks.diagnose(source, still_bad, PATHS))
        self.assertEqual(checks.hint(source, still_bad, PATHS), 'Python 直接调用参数不匹配 · workbench/mathx.py · 第 2 行')
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            checks.candidate(source, still_bad, PATHS)
        self.assertIsNone(checks.diagnose(source, FIX, PATHS))
        with self.assertRaises(Unavailable):
            checks.hint(source, FIX, PATHS)

    def test_cumulative_review_and_local_write_diff_are_distinct_and_complete(self):
        source = snapshot()
        source.base.update({TEST: 'value = 1\n', DOC: 'introduction'})
        source.files.update({TEST: 'value = 2\n', DOC: 'new notes'})
        review = checks.candidate(source, FIX, PATHS)
        for row in ('--- a/' + TEST, '+++ b/' + DOC, '--- a/' + PATH, '-value = add(1, 0)',
                    '+value = add(1, 2)', '-introduction\n\\ No newline at end of file\n+new notes'):
            self.assertIn(row, review)
        self.assertNotIn('-value = add(1)\n', review)
        write = checks.changes(source, FIX)
        self.assertIn('-value = add(1)\n', write)
        self.assertIn('+value = add(1, 2)\n', write)
        for excluded in (DOC, TEST, 'value = add(1, 0)'):
            self.assertNotIn(excluded, write)
        self.assertEqual(checks.candidate(snapshot(), {PATH: BASE}, PATHS), '候选与目标基线文件内容一致。')

    def test_compilation_catches_syntax_and_context_errors_without_running_code(self):
        # Executing either source or its default argument would fail this test.
        prefix = 'raise RuntimeError("must not run")\n'
        valid = prefix + 'def f(a=missing()):\n    return a\n'
        broken = valid.replace('):', ')')
        source = snapshot(broken, valid)
        self.assertTrue(checks.diagnose(source, {}, PATHS))
        self.assertEqual(checks.hint(source, {}, PATHS), 'Python 编译错误 · workbench/mathx.py · 第 2 行')
        self.assertIsNone(checks.diagnose(source, {PATH: valid}, PATHS))
        self.assertTrue(checks.diagnose(snapshot('return 3\n'), {}, PATHS))
        missing = snapshot(FIXED.replace('2)', '2'))
        self.assertIsNone(checks.diagnose(missing, FIX, PATHS))

    def test_static_binding_respects_defaults_names_variadics_and_positional_only(self):
        source = 'def f(a, /, b=1, *args, flag, **rest): return a\n'
        for call in ('f(1, flag=True)', 'f(1, 2, 3, flag=False, extra=4)'):
            with self.subTest(call=call):
                self.assertIsNone(checks.diagnose(snapshot(source + call), {}, PATHS))
        for call in ('f(1)', 'f(a=1, flag=True)', 'f(1, 2, b=3, flag=False)'):
            with self.subTest(call=call):
                self.assertTrue(checks.diagnose(snapshot(source + call), {}, PATHS))

    def test_dynamic_binding_and_indirect_calls_are_not_claimed_as_reproduced(self):
        for head in ('@decorator\n' + HEAD, ADD + 'add = other\nadd(1)', ADD + 'add(*values)',
                     ADD + 'add(1, **kw)', ADD + 'object.add(1)', ADD + 'def g(add): return add(1)'):
            with self.subTest(head=head):
                self.assertIsNone(checks.diagnose(snapshot(head), {}, PATHS))

    def test_direct_call_requires_safe_prefix_and_result_target(self):
        for prefix in ('x, y = 1\n', '[x] = 2\n', 'missing.field = 1\n', 'missing[0] = 1\n',
                       'x = missing.attr = 1\n', 'x: Missing = 1\n', 'import unavailable\n',
                       'from unavailable import item\n', 'def earlier(x=missing()): pass\n'):
            source = snapshot(prefix + HEAD)
            with self.subTest(prefix=prefix), self.assertRaisesRegex(Unavailable, '^diagnosis$'):
                checks.diagnose(source, {}, PATHS)
            with self.subTest(candidate=prefix), self.assertRaisesRegex(Unavailable, '^diagnosis$'):
                checks.candidate(source, {PATH: prefix + FIXED}, PATHS)
        for target in ('x, y', 'obj.attr', 'items[0]', 'result: Missing'):
            with self.subTest(target=target), self.assertRaisesRegex(Unavailable, '^diagnosis$'):
                checks.issue_path(snapshot(HEAD.replace('value', target)), PATHS)
        prefix = '"module"\nx = y = 1\ndef earlier(a=2): return a\n'
        self.assertEqual(checks.issue_path(snapshot(prefix + HEAD), PATHS), PATH)
        self.assertEqual(checks.issue_path(snapshot(ADD + 'add(1)\n'), PATHS), PATH)

    def test_retry_requires_the_same_line_and_rule(self):
        self.assertEqual(checks.issue_path(snapshot(), PATHS, {PATH: HEAD.replace('add(1)', 'add(2)')}), PATH)
        for broken, edited in (('def f()\n    pass\nvalue = (1\n', 'def f():\n    pass\nvalue = (1\n'),
                               (ADD + 'value = add(1\n', HEAD)):
            source = snapshot(broken)
            self.assertEqual(checks.issue_path(source, PATHS), PATH)
            self.assertTrue(checks.diagnose(source, {PATH: edited}, PATHS))
            with self.subTest(broken=broken), self.assertRaisesRegex(Unavailable, '^diagnosis$'):
                checks.issue_path(source, PATHS, {PATH: edited})

    def test_reject_unselected_or_ambiguous_issue_and_preexisting_baseline_failure(self):
        source = snapshot()
        source.files[OTHER] = HEAD
        source.base[OTHER] = BASE
        source.eligible.append(OTHER)
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            checks.diagnose(source, {}, (PATH, OTHER))
        source.files[PATH] = BASE
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            checks.diagnose(source, {}, PATHS)
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            checks.diagnose(snapshot(HEAD, HEAD), {}, PATHS)
        source = snapshot(BASE)
        source.base[TEST], source.files[TEST] = BASE, 'broken = \n'
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            checks.diagnose(source, {}, PATHS)

    def test_reject_non_selected_or_non_local_edits_even_when_they_compile(self):
        source = snapshot()
        source.files[OTHER], source.base[OTHER] = 'x = 1\n', 'x = 0\n'
        source.eligible.append(OTHER)
        for edits in ({}, {OTHER: FIXED}, {TEST: FIXED}, {**FIX, OTHER: 'x = 2\n'}, {PATH: HEAD},
                      {PATH: FIXED.replace('a + b', '1')}, {PATH: FIXED + 'new_call()\n'},
                      {PATH: FIXED.replace('\n', '\r\n')}, {PATH: ADD}, {PATH: ADD + '\n'}):
            with self.subTest(paths=list(edits)), self.assertRaises(Unavailable):
                checks.candidate(source, edits, PATHS)
        for paths in ((), (PATH, PATH), (TEST,)):
            with self.subTest(paths=paths), self.assertRaises(Unavailable):
                checks.diagnose(source, {}, paths)
        with self.assertRaisesRegex(Unavailable, 'selection'):
            checks.candidate(snapshot(BASE), FIX, PATHS)

    def test_reject_statement_replacement_test_suppression_or_nested_execution(self):
        for line in ('pass', 'value = 1', 'value = other(1, 2)', 'value = add(1, 2) # noqa',
                     'value = add(1, 2); evil()', 'value = add(1, evil())', 'value = add(*(1, 2))',
                     'value = add(1, 2) or evil()', 'value = add(1, f"{evil()}")',
                     'override = add(1, 2)', 'value = add(1, 2)\x00'):
            for inspect in (checks.diagnose, checks.candidate):
                with self.subTest(check=inspect.__name__, line=line), self.assertRaises(Unavailable):
                    inspect(snapshot(), {PATH: ADD + line + '\n'}, PATHS)
        with self.assertRaisesRegex(Unavailable, 'unsafe_path'):
            checks.candidate(snapshot(ADD + 'value = add(side_effect())\n'), FIX, PATHS)
        with self.assertRaisesRegex(Unavailable, 'unsafe_path'):
            checks.candidate(snapshot('value = add(1,\n'), {PATH: 'value = evil()\n'}, PATHS)
        with self.assertRaisesRegex(Unavailable, 'unsafe_path'):
            checks.candidate(snapshot('assert False)\n'), {PATH: 'assert False\n'}, PATHS)

    def test_sensitive_or_oversized_output_and_cumulative_diff_are_blocked(self):
        with self.assertRaisesRegex(Unavailable, 'sensitive'):
            checks.candidate(snapshot(), {PATH: ADD + 'value = add(1, "ghp_' + 'x' * 32 + '")\n'}, PATHS)
        with self.assertRaisesRegex(Unavailable, 'too_large'):
            checks.candidate(snapshot(), {PATH: ADD + 'value = add(1, "' + 'x' * 49152 + '")\n'}, PATHS)
        source = snapshot()
        for n in range(2):
            path = f'docs/large{n}.md'
            source.base[path] = 'a' * 40000
            source.files[path] = 'b' * 40000
        with self.assertRaisesRegex(Unavailable, 'too_large'):
            checks.candidate(source, FIX, PATHS)

    def test_review_and_write_diffs_do_not_echo_sensitive_context(self):
        source = snapshot()
        source.files[DOC] = source.base[DOC] = 'password: "!?"\nold title\n'
        with self.assertRaisesRegex(Unavailable, '^sensitive$'):
            checks.changes(source, {DOC: 'password: "!?"\nnew title\n'})
        source.files[DOC] = 'new title\n'
        with self.assertRaisesRegex(Unavailable, '^sensitive$'):
            checks.candidate(source, FIX, PATHS)


class DispatchChecks(unittest.TestCase):
    """Exercise real diagnosis and the worker boundary with a temporary journal."""
    marker = '!fixture@123'

    def setUp(self):
        from tests.unit import test_req018_watch as flow

        self.path = flow.P
        self.case = flow.WatchFlow()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def stopped(self, rounds, message):
        case = self.case
        plan = case.send('watch-plan', number=24)
        case.send('watch-start', plan_id=plan['plan_id'], paths=[self.path], reviewer='grok', writeback=True)
        state = case.wait('stopped')
        self.assertIn(message, state['message'])
        self.assertEqual(state['rounds'], rounds)
        self.assertEqual(case.agent.fix.call_count, rounds)
        case.agent.review.assert_not_called()
        case.apply.assert_not_called()
        self.assertNotIn(self.marker, repr((case.agent.mock_calls, state, case.send('watch-status'))))
        self.assertNotIn(self.marker.encode(), case.actions.journal.path.read_bytes())

    def test_unreachable_direct_call_does_not_start_repair(self):
        self.case.snapshot.files[self.path] = 'x, y = 1\n' + self.case.snapshot.files[self.path]
        self.stopped(0, '未在试合版本复现')

    def test_plan_explains_blocked_capture_and_cannot_start(self):
        for reason, text in (('loose_ref', '独立引用文件'), ('sensitive', '凭据')):
            with self.subTest(reason=reason):
                self.case.capture.side_effect = Unavailable(reason)
                plan = self.case.send('watch-plan', number=24)
                self.assertIn(text, plan['reason'])
                self.assertEqual((plan['files'], plan['review_files']), ([], []))
                with self.assertRaisesRegex(Unavailable, '^stale$'):
                    self.case.send('watch-start', plan_id=plan['plan_id'], paths=[self.path],
                                   reviewer='grok', writeback=True)
        self.case.agent.fix.assert_not_called()
        self.case.agent.review.assert_not_called()
        self.case.apply.assert_not_called()

    def test_current_source_cannot_send_a_typed_credential(self):
        self.case.snapshot.files[self.path] += f'API_KEY: str = "{self.marker}"\n'
        self.stopped(0, '凭据')

    def test_connection_string_with_user_info_in_old_source(self):
        self.case.snapshot.base[self.path] += f'uri = "postgresql+driver://user:{self.marker}@host/demo"\n'
        self.stopped(0, '凭据')

    def test_baseline_only_credential_blocks_dispatch(self):
        self.case.snapshot.base[self.path] += f'password = "{self.marker}"\n'
        self.stopped(0, '凭据')

    def test_environment_suffix_is_not_a_different_credential_class(self):
        self.case.snapshot.files[self.path] += f'API_KEY_PROD = "{self.marker}"\n'
        self.stopped(0, '凭据')

    def test_unpacking_cannot_hide_named_credential(self):
        self.case.snapshot.files[self.path] += f'PASSWORD, USER = "{self.marker}", "demo"\n'
        self.stopped(0, '凭据')

    def test_baseline_environment_fallback_never_leaves_host(self):
        self.case.snapshot.base[self.path] += f'api = os.getenv("API_KEY", "{self.marker}")\n'
        self.stopped(0, '凭据')

    def test_cookie_header_in_current_source_never_reaches_repair(self):
        self.case.snapshot.files[self.path] += 'headers = {"Cookie": "lang=' + self.marker + '"}\n'
        self.stopped(0, '凭据')

    def test_old_session_header_never_reaches_reviewer(self):
        self.case.snapshot.base[self.path] += 'headers = {"Set-Cookie": "id=' + self.marker + '"}\n'
        self.stopped(0, '凭据')

    def test_authorization_value_without_field_name_stays_local(self):
        self.marker = 'ab01' * 16
        self.case.snapshot.files[self.path] += f'opaque = "{self.marker}"\n'
        self.stopped(0, '凭据')

    def test_candidate_credential_blocks_retry_and_review(self):
        def fix(*args):
            edited = self.case.fix(*args)[self.path]
            return {self.path: edited.replace('add(1, 2)', f'add(1, "password={self.marker}")')}

        self.case.agent.fix.side_effect = fix
        self.stopped(1, '候选')

    def test_reviewer_rechecks_unchanged_material_even_outside_the_diff(self):
        source = self.case.snapshot
        source.base[DOC] = 'old title\n'
        source.files[DOC] = 'new title\n'

        def fix(*args):
            # The capture fixture returns one mutable snapshot. Inject a new
            # secret after the first screen outside both diff context windows.
            prefix = f'api_key: "{self.marker}"\n' + 'context\n' * 10
            source.files[DOC] = prefix + source.files[DOC]
            source.base[DOC] = prefix + source.base[DOC]
            return self.case.fix(*args)

        self.case.agent.fix.side_effect = fix
        self.stopped(1, '凭据')
