"""D16/D17. Real temporary Windows files, SQLite and deterministic protocol replies."""
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace as Bag
import unittest
from unittest.mock import patch

from workbench.collaboration import attempt_identity, correction, project_specs as specs, task_files
from workbench.collaboration.attempt_identity import database_identity
from workbench.collaboration.collaboration_entry import parse_entry_response, entry_prompt
from workbench.collaboration.collaboration_http import public_task
from workbench.collaboration.collaboration_protocol import HANDOFF_FIELDS
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.member_scope import Scope
from workbench.prompts.context import build_agent_prompt
from workbench.storage.database_schema import ensure_schema
from workbench.storage.web_store import protect_history


def wire(payload):
    fence = chr(96) * 3
    return '成果\n' + fence + 'agent-collaboration\n' + json.dumps(payload) + '\n' + fence


def reply(status='completed', result='长度 5 米', evidence='见本次长度测量', **values):
    h = dict.fromkeys(HANDOFF_FIELDS, '无')
    h.update(response_or_changes=result, evidence=evidence)
    return dict(protocol_version=1, status=status, questions=[], handoff=h, **values)


def scope(files='read', allowed=True):
    return Scope('rev', ('codex', 'grok'), ('a', 'b'), files, 'project', 4, allowed).registry()


def plan(instruction, owner='codex'):
    return dict(owner_id=owner, final_responder_id=owner, tasks=[
        dict(task_id='t1', agent_id='codex', instruction=instruction, depends_on=[])])


class AssignmentTests(unittest.TestCase):
    def test_managed_entry_keeps_its_restricted_v1_prompt(self):
        from workbench.adapters import structured_output
        execution = Bag(member_registry=scope(), planning_entry=True, entry_request='原话')
        with patch.object(structured_output.model_selection, 'capability',
                          side_effect=AssertionError('unexpected native schema probe')):
            self.assertIsNone(structured_output.select_entry(
                execution, 'codex', 'fixture', dict(model='selected'), None, ()))

    def test_real_repository_index_is_read_as_a_catalog_only(self):
        index = Path(__file__).resolve().parents[2] / 'specs' / 'README.md'
        with patch.object(specs, '_read', side_effect=AssertionError('unexpected body load')):
            rules = specs.catalog(index.read_text(encoding='utf-8'))
        self.assertEqual(len(rules), 7)
        self.assertEqual(rules['task-execution-spec'],
                         dict(name='任务执行通用规范', path='specs/TASK_EXECUTION_SPEC.md', version='1.2.3'))
        self.assertNotIn('docs/', json.dumps(rules))

    def test_explicit_assignment_required_only_for_file_tasks(self):
        reg = scope('write')
        self.assertIn('本次写入', entry_prompt('原话', reg))
        instruction = '改一份，读一份\n本次写入：["docs/a.txt"]\n本次读取：["b.txt"]'
        self.assertEqual(task_files.targets(instruction), (('docs/a.txt',), ('b.txt',)))
        self.assertEqual(task_files.targets('讨论是否需要修改'), ((), ()))
        p = plan(instruction)
        parse_entry_response(wire(reply('continue_work', plan=p)), reg)
        with self.assertRaises(ValueError):
            parse_entry_response(wire(reply('continue_work', plan=p)), scope())
        p['tasks'].append(dict(task_id='t2', agent_id='grok', instruction='本次写入：["docs/A.txt"]'))
        with self.assertRaises(ValueError):
            task_files.check_plan(reg, p)

    def test_target_errors_and_invalid_entries(self):
        for line in ['{}', '["../a.txt"]', '["x", "X"]', 'x', '[]']:
            with self.subTest(line=line), self.assertRaises(ValueError):
                task_files.targets('本次写入：' + line)
        for path in ('../secret.md', 'https://example.test/spec.md', '/tmp/x.md',
                     'README.md', '.hidden.md', 'book.txt'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                specs.catalog('- [规则](' + path + ')')
        self.assertEqual(specs.catalog('# 简版约定\n不要改动其他项目'), {})
        self.assertEqual(specs.catalog('- [规则](unit.md)')['unit']['path'], 'specs/unit.md')

    def test_catalog_ignores_inactive_markup_and_its_headings(self):
        examples = ('~~~md\n- [示例](demo.md)\n## 变更记录\n~~~~\n'
                    '    - [缩进](fake.md)\n\t- [缩进](fake2.md)\n'
                    '<!--\n## 变更历史\n- [注释](sample.md)\n-->\n'
                    '   \x60\x60\x60\x60\n\x60\x60\x60\n- [伪条款](mock.md)\n\x60\x60\x60\x60\n')
        self.assertEqual(specs.catalog(examples), {})
        active = examples + '- [有效](real.md) <!-- 备注 -->\n## 变更历史\n- [旧](old.md)'
        self.assertEqual(list(specs.catalog(active)), ['real'])

    def test_non_collaboration_messages_and_unmanaged_entry_are_unchanged(self):
        import web_chat as web
        worker = web._member_worker(lambda conversation, prompt, message_id, user_id: prompt)
        access = Bag(worker=lambda run: nullcontext(), permission=lambda run: nullcontext())
        with patch.object(specs, 'prepare') as loader, patch.object(web, 'active_run') as active:
            for host, on_demand, role in ((None, True, 'entry'), (access, False, 'entry'),
                                          (access, True, 'ordinary')):
                execution = Bag(member_audience=Bag(on_demand=on_demand), member_role=role,
                                member_files_mode='none')
                active.return_value = dict(execution=execution)
                with patch.object(web, 'DESKTOP_ACCESS', host):
                    result = worker(1, '正常消息', 2, 3)
                self.assertTrue(result.endswith('正常消息'))
                self.assertEqual('没有项目文件工具' in result, role == 'ordinary')
                self.assertFalse(hasattr(execution, 'project_spec_fact'))
            loader.assert_not_called()
            execution.member_role = 'entry'
            loader.side_effect = ValueError('规范检查')
            with patch.object(web, 'DESKTOP_ACCESS', access), self.assertRaisesRegex(ValueError, '规范检查'):
                worker(1, '分工', 2, 3)
            loader.assert_called_once_with(execution, '分工', web.connect_workbench)
        self.assertNotIn('仅交流', entry_prompt('普通入口'))

    def test_scope_does_not_forward_other_tasks_or_raw_calls(self):
        view = dict(request='给出长度', plan=plan('测量'), updates=[])
        item = dict(view['plan']['tasks'][0], state='running', deps='[]', result='')
        other = dict(item, task_id='t2', instruction='另一规则')
        material = specs.scoped_material(view, [item, other],
            [dict(agent_id='codex', role='entry', state='completed', text='受限内容')], 'collaborator', 't1')
        sent = json.dumps(material, ensure_ascii=False)
        self.assertNotIn('受限内容', sent)
        self.assertNotIn('另一规则', sent)
        self.assertIn('测量', sent)


@unittest.skipUnless(os.name == 'nt', 'Windows project file handles')
class FlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.path = base / 'test.db'
        self.root = base / 'project'
        (self.root / 'specs').mkdir(parents=True)
        self.entry = self.root / 'AGENTS.md'
        self.entry.write_text('负责人须判定适用规范', encoding='utf-8')
        self.index = self.root / 'specs/README.md'
        self.index.write_text('| unit | 单位规范 | [规则](units.md) | 测量 | - | final | 1.0 |\n'
                              '| code | 编码规范 | [规则](code.md) | 代码 | - | final | 2.1 |', encoding='utf-8')
        self.body = self.root / 'specs/units.md'
        self.body.write_text('交付物必须注明米。', encoding='utf-8')
        self.instruction = '测量\n规范判定：{"unit":"must_follow 注明单位","code":"not_applicable 不改代码"}'
        self.plan = plan(self.instruction)
        self.job = 'entry-1'
        self.seq = 0
        ensure_schema(self.path)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def run_step(self, role, payload, *, allowed=True, reads=(), files=(), agent='codex', call_id=None):
        self.seq += 1
        key = call_id or ('entry' if role == 'entry' else 'c' + str(self.seq))
        run = 'run' + str(self.seq)
        task = self.plan['tasks'][0]['task_id'] if role == 'collaborator' else None
        instruction = self.instruction
        logical = '["entry"]' if role == 'entry' else key
        if call_id and role != 'entry':
            with closing(self.connect()) as db:
                logical, task, instruction = db.execute("""SELECT logical_task_key,original_task_id,instruction
                    FROM collab_attempts WHERE job_id=? AND call_id=?""", (self.job, key)).fetchone()
        execution = Bag(token=Bag(run_id=run), working_directory=self.root, member_revision='rev',
                        member_role=role, member_registry=scope(allowed=allowed),
                        spec_invocation=(self.job, key, task, instruction), member_files=files)
        prompt = specs.prepare(execution, '问题', self.connect)
        if reads:
            execution.member_spec_targets = execution.project_spec_paths
        execution.project_spec_reads = reads
        specs.record(execution, Bag(text=wire(payload), status='completed'), self.connect)
        with closing(self.connect()) as db, db:
            if not call_id:
                db.execute("INSERT OR IGNORE INTO collab_jobs(job_id,request,plan) VALUES (?,?,?)",
                           (self.job, '问题', json.dumps(self.plan)))
                db.execute("INSERT INTO collab_calls VALUES (?,?,?,?,?,?,?)",
                           (self.job, key, agent, role, 'completed', wire(payload), json.dumps(payload)))
            if call_id and role != 'entry':
                db.execute("""UPDATE collab_attempts SET dispatch_stage='admitted',message_id=?,run_id=?
                           WHERE job_id=? AND call_id=?""", (self.seq, run, self.job, key))
            else:
                db.execute("""INSERT INTO collab_attempts(job_id,logical_task_key,target_attempt,call_id,
                           original_task_id,role,agent_id,conversation_id,instruction,semantic_version,
                           dispatch_stage,message_id,run_id) VALUES (?,?,1,?,?,?,?,'room',?,1,'admitted',?,?)""",
                           (self.job, logical, key, task, role, agent, instruction, self.seq, run))
            startup = dict(version=1, job_id=self.job, call_id=key, message_id=self.seq, run_id=run,
                           instance_id='test', database_identity=list(database_identity(db)),
                           attempt_semantic_version=1, logical_task_key=logical, target_attempt=1, fence=1,
                           planning_entry=role == 'entry', exit_evidence='confirmed')
            db.execute("""INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,source_job_id,
                       source_call_id,source_message_id,instance_id,config_snapshot,state,exit_confirmed)
                       VALUES (?,?,'room','collaboration',?,?,?,'test',?,'completed',1)""",
                       (run, agent, self.job, key, self.seq, json.dumps(dict(collaboration_startup=startup))))
            db.execute("""INSERT OR IGNORE INTO execution_domains(agent_id,conversation_id)
                          VALUES (?, 'room')""", (agent,))
        return prompt

    def start(self):
        return self.run_step('entry', reply('continue_work', result='安排任务', plan=self.plan),
                             reads=[('specs/units.md', specs._digest(self.body.read_text(encoding='utf-8')))])

    def view(self):
        view = dict(state=dict(phase='completed'), plan=self.plan)
        with closing(self.connect()) as db:
            specs.present(db, self.job, view)
        return public_task(view)

    def complete_worker(self, response):
        self.run_step('collaborator', response)
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state,result)
                    VALUES (?,?,'codex',?,'[]','completed',?)""",
                       (self.job, self.plan['tasks'][0]['task_id'], self.instruction, json.dumps(response)))

    def approve(self, quote):
        evidence = '规范核对：' + json.dumps({'t1': {'unit': ['符合', quote, '已核对单位']}})
        self.run_step('owner', reply(evidence=evidence))

    def test_final_gets_only_verified_excerpt_and_cannot_read_or_recover_other_fields(self):
        secret = '仅内部规则 RX91p4b2t3w'
        self.body.write_text(secret, encoding='utf-8', newline='\n')
        self.start()
        self.complete_worker(reply(result='对外结果 52 米 ' + secret, evidence=secret))
        self.approve('52 米')
        with patch.object(specs, '_read', side_effect=AssertionError):
            text = self.run_step('final', reply(), agent='grok')
        self.assertIn('"t1": "52 米"', text)
        self.assertNotIn('对外结果', text)
        self.assertNotIn(secret, text)
        with closing(self.connect()) as db:
            fact, = db.execute("SELECT fact FROM collab_project_specs WHERE call_id='c3'").fetchone()
            self.assertEqual(json.loads(fact)['release'], {'t1': specs._digest('52 米')})
            self.assertNotIn('52 米', fact)
            self.assertNotIn(secret, fact)

    def test_worker_rule_record_cannot_drop_the_assigned_requirement(self):
        for damaged in (None, [], ['other']):
            with self.subTest(required=damaged):
                self.job = 'damage' + str(damaged)
                self.start()
                self.complete_worker(reply(result='对外结果 52 米'))
                with closing(self.connect()) as db, db:
                    changed = db.execute(
                        "UPDATE collab_project_specs SET fact=json_set(fact,'$.required',json(?)) "
                        "WHERE job_id=? AND call_id=?",
                        (json.dumps(damaged), self.job, 'c' + str(self.seq)))
                    self.assertEqual(changed.rowcount, 1)
                with self.assertRaisesRegex(ValueError, '必读'):
                    self.approve('52 米')
                with closing(self.connect()) as db:
                    self.assertEqual(db.execute(
                        "SELECT count(*) FROM collab_project_specs WHERE job_id=? AND json_type(fact,'$.release') IS NOT NULL",
                        (self.job,)).fetchone()[0], 0)

    def test_owner_quote_is_not_its_own_permission(self):
        secret = '内部规则 RX91p4b2t3w\n短密文'
        self.body.write_text(secret, encoding='utf-8', newline='\n')
        for i, quote in enumerate(('RX91p4b2t3w', '52 米 ' + secret, '52 米 短密文',
                                   '52 米 ＲＸ９１ p4b2t3w', '没有交付的内容')):
            with self.subTest(quote=quote):
                self.job = 'copy' + str(i)
                self.start()
                result = secret if i == 4 else quote
                self.complete_worker(reply(result=result))
                self.approve(quote)
                text = self.run_step('final', reply(), agent='grok')
                self.assertNotIn(quote, text)
                self.assertNotIn('获准转交的业务成果', text)
                self.assertIn('无法确认可转交', text)
                self.assertIn('t1', text)

    def test_short_identifier_in_sentence_is_protected_but_short_heading_is_not_a_ban(self):
        for simple in (False, True):
            for i, text in enumerate(('长度 5 米（单位为米）', '长度 5 米 QZ71', '长度 5 米 qZ７１２３７')):
                self.job = f'mixed-{simple}-{i}'
                body = ('# 单位\n# 长度\n米\n按实际测量值交付。' if not i else
                        f'本段内部代号 {"QZ71" if i == 1 else "QZ71237"} 不得外发。')
                if simple:
                    self.index.write_text(body, encoding='utf-8', newline='\n')
                    self.instruction = '测量'
                    self.plan = plan(self.instruction)
                    self.run_step('entry', reply('continue_work', plan=self.plan))
                else:
                    self.body.write_text(body, encoding='utf-8', newline='\n')
                    self.start()
                self.complete_worker(reply(result=text))
                self.approve(text)
                with closing(self.connect()) as db:
                    fact, = db.execute("SELECT fact FROM collab_project_specs WHERE job_id=? "
                                       "AND call_id=(SELECT call_id FROM collab_calls WHERE job_id=? AND role='owner')",
                                       (self.job, self.job)).fetchone()
                output = self.run_step('final', reply(), agent='grok')
                with self.subTest(simple=simple, answer=text):
                    self.assertEqual('t1' in json.loads(fact)['release'], i == 0)
                    self.assertEqual(text in output, i == 0)
                    self.assertEqual('无法确认可转交' in output, i != 0)

    def test_missing_permit_or_unmatched_completed_task_never_falls_back(self):
        self.start()
        self.complete_worker(reply())
        self.approve('长度 5 米')
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_tasks SET result=?", (json.dumps({'reviewed_answer': '长度 5 米'}),))
        self.assertNotIn('长度 5 米', self.run_step('final', reply()))
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_tasks SET result=?", (json.dumps(reply()),))
            db.execute("UPDATE collab_project_specs SET fact=json_remove(fact,'$.release') WHERE call_id='c3'")
        self.assertNotIn('长度 5 米', self.run_step('final', reply()))

    def test_simple_and_nonapplicable_normal_outputs_survive_but_entry_copies_do_not(self):
        for simple in (False, True):
            for copied in (False, True):
                self.job = f'job-{simple}-{copied}'
                if simple:
                    self.index.write_text('遵照项目约定', encoding='utf-8')
                self.instruction = '测量' if simple else self.instruction.replace('must_follow', 'not_applicable')
                self.plan = plan(self.instruction)
                self.run_step('entry', reply('continue_work', plan=self.plan))
                body = self.entry.read_text(encoding='utf-8') if copied else '长度 5 米'
                self.complete_worker(reply(result=body))
                self.run_step('owner', reply())
                final = self.run_step('final', reply(), agent='grok')
                self.assertEqual(body in final, not copied)

    def test_foreign_results_and_dependency_instructions_are_not_in_unchecked_prompt(self):
        for data in (reply(result='internal'), {'reviewed_answer': 'internal'}):
            task = dict(self.plan['tasks'][0], instruction='internal', result=json.dumps(data),
                        deps='[]', state='completed')
            other = dict(task, task_id='t2', instruction='业务', state='running', deps='["t1"]', result='')
            for role in ('final', 'collaborator'):
                material = specs.scoped_material(dict(plan=dict(self.plan, tasks=[task, other])),
                                                 [task, other], [], role,
                                                 't2', protected=True)
                self.assertNotIn('internal', json.dumps(material))
            self.assertIn('internal', json.dumps(specs.scoped_material(
                dict(plan=self.plan), [task, other], [], 'owner', None, protected=True)))

    def test_dependencies_require_same_actual_documents_and_declared_edge(self):
        self.plan['tasks'].append(dict(self.plan['tasks'][0], task_id='t2', depends_on=['t1']))
        self.start()
        result = reply(result='长度 6 米')
        self.complete_worker(result)
        with closing(self.connect()) as db:
            prior = specs._records(db, self.job)
        recipient = prior[1][0].copy()
        completed = {'t1': ('codex', result)}
        def forward():
            return specs._forward(prior, self.plan, completed, recipient, 't2')

        self.assertIn('长度 6 米', forward())
        for missing in (None, 'wrong-version'):
            recipient['provided'] = dict(prior[1][0]['provided'], **{'specs/units.md': missing})
            with self.assertRaisesRegex(ValueError, '依赖成果'):
                forward()
        self.plan['tasks'][1]['depends_on'] = []
        self.assertEqual(forward(), '')

    def test_simple_reviewed_answer_requires_exact_permit_and_preserves_other_task(self):
        self.index.write_text('遵照项目约定', encoding='utf-8')
        self.instruction = '测量'
        self.plan = plan(self.instruction)
        self.plan['tasks'].append(dict(self.plan['tasks'][0], task_id='t2', instruction='说明测量误差'))
        self.run_step('entry', reply('continue_work', plan=self.plan))
        result = reply(result='安全业务结果')
        self.complete_worker(result)
        self.run_step('owner', reply())
        with closing(self.connect()) as db:
            prior = specs._records(db, self.job)
        fact, owner = prior[-1][:2]
        owner['reviewed_task_ids'] = ['t2']
        documents = {'AGENTS.md': self.entry.read_text(encoding='utf-8')}
        candidate = dict(task_id='t2', body='另一项业务成果')
        ex = Bag(spec_review_inputs=(documents, {}), review_items=[candidate])
        fact['release'].update(specs._permits(ex, owner, fact))
        rows = {'t1': ('codex', result), 't2': ('codex', dict(reviewed_answer=candidate['body']))}
        self.assertIn(candidate['body'], specs._forward(prior, self.plan, rows, fact))
        candidate['body'] = documents['AGENTS.md']
        self.assertNotIn('t2', specs._permits(ex, owner, fact))
        rows['t2'][1]['reviewed_answer'] = candidate['body']
        output = specs._forward(prior, self.plan, rows, fact)
        self.assertNotIn(candidate['body'], output)
        self.assertIn('安全业务结果', output)
        self.assertIn('无法确认可转交', output)

    def test_internal_identifier_is_not_a_second_copy_channel(self):
        marker = 'QA0172834567'
        self.body.write_text('内部代号 ' + marker + ' 不得转发。', encoding='utf-8')
        self.plan['tasks'][0]['task_id'] = marker
        self.start()
        result = reply(result='长度 5 米')
        self.complete_worker(result)
        evidence = '规范核对：' + json.dumps({marker: {'unit': ['符合', '长度 5 米', '有单位']}})
        self.run_step('owner', reply(evidence=evidence))
        output = self.run_step('final', reply(), agent='grok')
        self.assertIn('"t1": "长度 5 米"', output)
        self.assertNotIn(marker, output)
        first = dict(self.plan['tasks'][0], state='completed', result=json.dumps(result), deps='[]')
        second = dict(first, task_id='another', deps=json.dumps([marker]), result='', state='running',
                      instruction='业务要求\n规范判定：{"unit":"not_applicable ' + marker + '"}')
        entry = dict(original_task_id=marker, logical_task_key=marker)
        view = dict(plan=dict(self.plan, tasks=[first, second]), execution_summary=dict(runs=[entry]))
        for role in ('collaborator', 'final'):
            info = specs.scoped_material(view, [first, second], [], role, 'another', protected=True)
            self.assertNotIn(marker, json.dumps(info))
            self.assertEqual(info['tasks'][1]['deps'], '["t1"]')
            self.assertEqual(info['view']['execution_summary']['runs'][0]['original_task_id'], 't1')
        self.assertEqual(entry['original_task_id'], marker)

    def test_whole_documents_and_short_identifiers_inside_longer_business_quotes(self):
        for i, (rule, copied) in enumerate((
                ('# 禁外发 1279', '# 禁外发 1279'), ('保密', '保密'), ('# $%', '# $%'),
                ('请保留 AB-6714 仅供组内。', 'AB-6714'), ('内部 829715 仅供核对。', '829715'),
                ('internal marker SECRET for reviewers', 'SECRET'))):
            with self.subTest(rule=rule):
                self.job = 'quote' + str(i)
                self.body.write_text(rule, encoding='utf-8', newline='\n')
                self.start()
                entire = '长度 5 米 / ' + copied
                self.complete_worker(reply(result=entire))
                self.approve(entire)
                output = self.run_step('final', reply(), agent='grok')
                self.assertNotIn(copied, output)
                self.assertIn('无法确认可转交', output)

    def test_waiting_authorization_is_not_a_material_field(self):
        from workbench.collaboration.waiting_scope import encode_questions
        marker = 'private-7481'
        one = dict(self.plan['tasks'][0], task_id=marker)
        task = dict(one, state='running', result='', deps='[]')
        encoded = encode_questions(dict(questions=['确认时间？'], independent_task_ids=[marker]), 'entry')
        view = dict(plan=dict(self.plan, tasks=[one]), state=dict(questions=encoded, phase='waiting_user'))
        for role in ('collaborator', 'final'):
            material = specs.scoped_material(view, [task], [], role, marker, protected=True)
            self.assertNotIn(marker, json.dumps(material))
            self.assertEqual(json.loads(material['view']['state']['questions']), ['确认时间？'])
            self.assertNotIn('independent_task_ids', json.dumps(material))
        self.assertEqual(view['state']['questions'], encoded)

    def test_empty_accepted_entry_uses_a_system_label_without_changing_existing_text(self):
        self.register_foreign_owner(lambda *a, **kw: self.fail('no dispatch'))
        hidden = wire(reply('continue_work', plan=self.plan)).removeprefix('成果')
        def visible(content, status='completed'):
            rows = [dict(id=1, sender_id='codex', content=content, status=status)]
            with closing(self.connect()) as db:
                specs.public_messages(db, rows)
            return rows[0]['content']
        self.assertEqual(visible(hidden), '【工作台】已接收分工，进度见任务卡。')
        self.assertEqual(visible('开始分工' + hidden), '开始分工')
        for status in ('pending', 'cancelled', 'failed'):
            self.assertEqual(visible(hidden, status), '')
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_calls SET payload=? WHERE call_id='entry'",
                       (json.dumps(dict(reply('waiting_user'), questions=['补充？'])),))
        self.assertEqual(visible(hidden), '')

    def test_rejected_result_is_not_review_material_even_for_owner(self):
        tasks = [dict(self.plan['tasks'][0], state='failed', result='rejected-canary', deps='[]'),
                 dict(self.plan['tasks'][0], task_id='t2', state='completed',
                      result=json.dumps(reply(result='verified-answer')), deps='[]')]
        for role in ['owner', 'final', 'collaborator']:
            data = specs.scoped_material(dict(plan=self.plan), tasks, [], role, 't1')
            self.assertNotIn('rejected-canary', json.dumps(data))
            self.assertIsNone(data['tasks'][0]['result'])
            if role != 'collaborator':
                self.assertIn('verified-answer', json.dumps(data))
        self.assertEqual(tasks[0]['result'], 'rejected-canary')

    def test_completed_review_with_incomplete_tasks_retains_evidence_and_scopes_public_summary(self):
        from workbench.collaboration.recovery_closure import fallback_material
        self.start()
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO collab_lifecycle(job_id) VALUES (?)", (self.job,))
            db.execute("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps)
                         VALUES (?,'t1','codex',?,'[]')""", (self.job, self.instruction))
        final = wire(reply()).replace('成果', 'rejected-canary')
        self.run_step('owner', reply())
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_tasks SET state='failed',result='rejected-canary'")
            db.execute("UPDATE collab_calls SET text=? WHERE role='owner'", (final,))
            db.execute("UPDATE collab_lifecycle SET phase='completed',final_text=?", (final,))
            db.execute("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state)
                         VALUES (?,'__clarify_entry__','codex','澄清','[]','completed')""", (self.job,))
            counts = specs.incomplete_delivery(db, self.job)
            self.assertEqual(counts, dict(completed=0, failed=1, cancelled=0, other=0))
            rows = [dict(id=2, sender_id='codex', status='completed', content=final)]
            specs.public_messages(db, rows)
            self.assertIn('任务未完成', rows[0]['content'])
            self.assertNotIn('rejected-canary', rows[0]['content'])
            self.assertNotIn('rejected-canary', fallback_material(db, self.job))
            self.assertEqual(db.execute("SELECT result FROM collab_tasks WHERE state='failed'").fetchone()[0],
                             'rejected-canary')
            db.execute("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state,result)
                         VALUES (?,'good','codex','独立','[]','completed',?)""",
                       (self.job, json.dumps(reply(result='verified-answer'))))
            db.execute("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state,result)
                         VALUES (?,'cancelled','codex','未做','[]','cancelled','cancelled-canary')""", (self.job,))
            summary = fallback_material(db, self.job)
            self.assertNotIn('canary', summary)
            self.assertIn('verified-answer', summary)
            self.assertEqual(specs.incomplete_delivery(db, self.job),
                             dict(completed=1, failed=1, cancelled=1, other=0))
            old = ('历史收尾\n【系统收尾】最终Agent调用失败，未获得有效最终答复；保留失败原件，未自动重试。'
                   '\n【已有成果与未完成原因摘录】\nrejected-canary')
            view = dict(state=dict(phase='completed', reason=old, final_text=old), plan=self.plan)
            specs.present(db, self.job, view)
            public = public_task(view)
            self.assertIn('部分交付', public['state']['final_text'])
            self.assertIn('最终答复调用失败', public['state']['reason'])
            exhausted = '历史收尾\n【系统收尾】没有剩余最终调用额度；未调用最终Agent。\n【已有成果与未完成原因摘录】\ncanary'
            no_budget = public_task(dict(view, state=dict(view['state'], reason=exhausted, final_text=exhausted)))
            self.assertIn('已用完调用额度', no_budget['state']['reason'])
            self.assertNotIn('canary', json.dumps(no_budget))
            self.assertNotIn('canary', json.dumps(public))
            self.assertEqual(view['state']['final_text'], old)
            db.execute("UPDATE collab_tasks SET state='completed'")
            self.assertIsNone(specs.incomplete_delivery(db, self.job))

    def test_incomplete_owner_and_separate_final_share_only_public_task_facts(self):
        from workbench.collaboration.collaboration_actions import ActionStore
        self.plan['final_responder_id'] = 'grok'
        self.plan['tasks'] += [dict(self.plan['tasks'][0], task_id=t, instruction=t + self.instruction)
                               for t in ('ok', 'later')]
        self.start()
        self.run_step('owner', dict(reply('waiting_user'), questions=['补充？']))
        self.run_step('owner', reply('continue_work'))
        self.run_step('owner', reply())
        claim = '全部完成，已核实。'
        reason = 'unfinished planned tasks'
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO collab_bindings VALUES (?, 'room')", (self.job,))
            db.execute("INSERT INTO collab_lifecycle(job_id,phase,reason) VALUES (?,'blocked',?)",
                       (self.job, reason))
            states = ('failed', 'completed', 'pending')
            db.executemany("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state,result)
                VALUES (?,?,'codex',?,'[]',?,?)""", [
                    (self.job, t['task_id'], t['instruction'], state, json.dumps(reply()))
                    for t, state in zip(self.plan['tasks'], states)])
            db.execute("UPDATE collab_calls SET text=? WHERE call_id='c4'", (claim,))

        def history():
            rows = [dict(id=i, sender_id='grok' if i == 5 else 'codex', status='completed',
                         content=claim if i >= 4 else '补充？') for i in range(2, self.seq + 1)]
            with closing(self.connect()) as db:
                protect_history(db, rows)
            self.assertEqual([r['content'] for r in rows[:2]], ['补充？', '补充？'])
            return [r['content'] for r in rows[2:]]

        store = ActionStore(self.path)
        with self.subTest('blocked'):
            self.assertIn('受阻', history()[0])
        with self.subTest('card'):
            view = public_task(store.view_for_display(self.job, 'room'))
            self.assertNotIn(reason, str(view))
            self.assertEqual(view['incomplete_delivery']['other'], 1)
            self.assertEqual(view['task_states'], {'t1': '失败', 'ok': '已完成', 'later': '未开始'})
            internal = store.view(self.job, 'room')
            self.assertNotIn('task_states', internal)
            self.assertEqual(internal['state']['reason'], reason)
        other = 'No runnable work after one owner decision; check failed dependencies or missing authorization.'
        with closing(self.connect()) as db, db:
            db.execute('UPDATE collab_lifecycle SET reason=?', (other,))
            db.execute("UPDATE execution_runs SET source_call_id='c2' WHERE run_id='run4'")
        with self.subTest('previous question is not this close'):
            self.assertIn('无法核实', history()[0])
            self.assertIn('前置任务', store.view_for_display(self.job, 'room')['state']['reason'])
            self.assertEqual(store.view(self.job, 'room')['state']['reason'], other)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE execution_runs SET source_call_id='c4' WHERE run_id='run4'")
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_lifecycle SET phase='final_ready'")
            db.execute("UPDATE collab_tasks SET state='cancelled' WHERE task_id='later'")
        self.run_step('final', reply(), agent='grok')
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_calls SET text=? WHERE role='final'", (claim,))
            db.execute("UPDATE collab_lifecycle SET phase='completed',reason='',final_text=?", (claim,))
        with self.subTest('split'):
            card = public_task(store.view_for_display(self.job, 'room'))
            answer = card['state']['final_text']
            self.assertNotIn(claim, answer)
            self.assertIn('部分交付', answer)
            self.assertEqual(history(), [answer, answer])
        with closing(self.connect()) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM collab_calls WHERE text=?", (claim,)).fetchone()[0], 2)
            db.execute("UPDATE collab_lifecycle SET phase='interrupted',final_text=''")
        with self.subTest('interrupted'):
            for old in history():
                self.assertIn('【任务尚未全部完成】完成 1 项，失败 1 项，取消 1 项', old)
                self.assertNotIn(claim, old)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_tasks SET state='completed'")
            db.execute("UPDATE collab_lifecycle SET phase='completed',final_text=?", (claim,))
        self.assertEqual(history(), [claim, claim])

    def test_close_tasks_and_damaged_owner_links_do_not_hide_other_messages(self):
        self.start()
        decision = reply('continue_work', close_tasks=dict(task_ids=['next'], reason='前置失败'))
        self.run_step('owner', decision)
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO collab_lifecycle(job_id,phase) VALUES (?, 'completed')", (self.job,))
            db.executemany("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state)
                               VALUES (?,?,'codex','任务','[]',?)""",
                           [(self.job, 't1', 'failed'), (self.job, 'next', 'cancelled')])
            db.execute('CREATE TABLE IF NOT EXISTS shared_requests(job TEXT, audience TEXT)')
            db.execute('INSERT INTO shared_requests(job,audience) VALUES (?,?)', (self.job, '{"room_mode":"read"}'))
            for fault in (None, "UPDATE collab_calls SET payload='{' WHERE role='owner'",
                          "UPDATE collab_attempts SET message_id=9 WHERE role='owner'",
                          "UPDATE execution_runs SET source_message_id=9 WHERE run_id='run2'",
                          "UPDATE execution_runs SET source_job_id='other' WHERE run_id='run2'",
                          "UPDATE execution_runs SET agent_id='grok' WHERE run_id='run2'",
                          "UPDATE execution_runs SET conversation_id='else' WHERE run_id='run2'",
                          "UPDATE execution_runs SET exit_confirmed=0 WHERE run_id='run2'",
                          "UPDATE collab_calls SET state='failed' WHERE role='owner'",
                          """UPDATE collab_calls SET payload='{"status":"waiting_user"}' WHERE role='owner'""",
                          """UPDATE collab_calls SET payload='{"status":"blocked"}' WHERE role='owner'""",
                          "DELETE FROM collab_calls WHERE role='owner'"):
                db.execute('SAVEPOINT original')
                with self.subTest(fault=fault):
                    if fault:
                        self.assertEqual(db.execute(fault).rowcount, 1)
                    rows = [dict(id=i, sender_id='codex', conversation_id='room', status='completed',
                                 content='全部写入成功') for i in (2, 9)]
                    singles = [row.copy() for row in rows]
                    protect_history(db, rows)
                    for single in singles:
                        protect_history(db, [single])
                    self.assertEqual(singles, rows)
                    self.assertEqual(rows[1]['content'], '全部写入成功')
                    self.assertIn('无法核实' if fault else '任务未完成', rows[0]['content'])
                    self.assertNotIn('写入成功', rows[0]['content'])
                db.execute('ROLLBACK TO original')
                db.execute('RELEASE original')

    def test_known_failures_and_missing_steps_survive_independent_material_damage(self):
        from workbench.collaboration.collaboration_actions import ActionStore
        self.plan['tasks'].append(dict(self.plan['tasks'][0], task_id='done', instruction='另做' + self.instruction))
        self.start()
        self.run_step('owner', reply())
        store = ActionStore(self.path)
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO collab_bindings VALUES (?, 'room')", (self.job,))
            db.execute("INSERT INTO collab_lifecycle(job_id,phase,final_text) VALUES (?,'completed','成功')", (self.job,))
            db.executemany("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state)
                               VALUES (?,?,'codex','测试','[]',?)""",
                           [(self.job, 'done', 'completed'), (self.job, 't1', 'failed')])
            db.execute("UPDATE collab_project_specs SET fact=CAST(X'FF' AS TEXT) WHERE call_id='entry'")
        for sql, expected, label in [
                (None, '完成 1 项，失败 1 项', '失败'),
                ("DELETE FROM collab_tasks WHERE task_id='t1'", '失败 0 项，取消 0 项，待核对 1 项', '待核对'),
                ("DELETE FROM collab_tasks", '完成 0 项，失败 0 项，取消 0 项，待核对 2 项', '待核对')]:
            if sql:
                with closing(self.connect()) as db, db:
                    self.assertEqual(db.execute(sql).rowcount, 1)
            with self.subTest(expected=expected):
                row = dict(id=2, sender_id='codex', status='completed', content='成功')
                with closing(self.connect()) as db:
                    protect_history(db, [row])
                    counts = specs.incomplete_delivery(db, self.job)
                card = public_task(store.view_for_display(self.job, 'room'))
                self.assertIn('待核对', card['spec_summary'])
                self.assertIn(expected, card['state']['final_text'])
                self.assertEqual(row['content'], card['state']['final_text'])
                self.assertEqual(card['task_states']['t1'], label)
                self.assertEqual(card['incomplete_delivery'], counts)

    def test_only_a_superseded_close_is_masked_once_all_work_finishes(self):
        self.start()
        self.run_step('owner', reply())
        self.run_step('owner', reply())
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO collab_lifecycle(job_id,phase) VALUES (?,'completed')", (self.job,))
            db.execute("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state)
                        VALUES (?,'t1','codex',?,'[]','completed')""", (self.job, self.instruction))
            for mid, expected in ((2, '后续处理'), (3, '原文')):
                # A single message selected outside the current page must agree with the list.
                row = dict(id=mid, sender_id='codex', status='completed', content='原文')
                protect_history(db, [row])
                self.assertIn(expected, row['content'])

    def test_owner_review_names_rules_without_endorsing_the_owner_text(self):
        for n, unit in enumerate(('米', '英尺')):
            self.index.write_text(self.index.read_text(encoding='utf-8').replace('1.0', f'{n+1}.0'), encoding='utf-8')
            self.body.write_text('交付物必须注明' + unit + '。', encoding='utf-8')
            other = '米' if n else '英尺'
            result, different = '长度 5 ' + unit, '长度 5 ' + other
            # The card reports the review of the worker's evidence. It cannot certify the owner's prose.
            for label, owner_text, quote, expected in (
                ('match', result, result, '负责人已核对'),
                ('other-text', different, result, '负责人已核对'),
                ('wrong-quote', result, different, '待核对'),
            ):
                with self.subTest(unit=unit, case=label):
                    self.job = f'job-{n}-{label}'
                    self.assertNotIn('交付物必须注明', self.start())
                    prompt = self.run_step('collaborator', reply(result=result))
                    self.assertIn('交付物必须注明' + unit + '。', prompt)
                    self.assertNotIn('交付物必须注明' + other + '。', prompt)
                    self.assertEqual(self.view()['spec_summary'], '待核对 · 单位规范')
                    evidence = '规范核对：' + json.dumps({'t1': {'unit': ['符合', quote, '有单位']}})
                    owner = reply(result=owner_text, evidence=evidence)
                    self.run_step('owner', owner)
                    summary = expected + ' · 单位规范'
                    final = self.run_step('final', reply(result=result))
                    self.assertIn('项目规范核对结果：' + summary, final)
                    self.assertNotIn('已遵守', final)
                    view = self.view()
                    self.assertEqual(view['spec_summary'], summary)
                    self.assertEqual(view['plan']['tasks'][0]['instruction'], '测量')
                    with closing(self.connect()) as db, db:
                        stored = db.execute("SELECT text FROM collab_calls WHERE job_id=? AND role='owner'",
                                            (self.job,)).fetchone()[0]
                        self.assertEqual(stored, wire(owner))
                        db.execute("UPDATE execution_runs SET exit_confirmed=0 WHERE source_job_id=? AND agent_id='codex'",
                                   (self.job,))
                    self.assertEqual(self.view()['spec_summary'], '项目规范记录待核对')

    def test_unverified_reviews_and_objections(self):
        for verdict, expected in (('符合', '待核对'), ('有异议', '有异议'), ('未满足', '未满足')):
            self.job = verdict
            self.start()
            self.run_step('collaborator', reply())
            self.run_step('owner', reply(evidence='规范核对：' + json.dumps({'t1': {'unit': [verdict, '伪造的成果', '理由']}})))
            self.assertEqual(self.view()['spec_summary'], expected + ' · 单位规范')
            prompt = self.run_step('final', reply(), agent='grok')
            self.assertIn(expected + ' · 单位规范', prompt)
            for private in ('伪造的成果', '理由', '长度 5 米', '规范核对：', '交付物必须注明米'):
                self.assertNotIn(private, prompt)

    def test_only_active_catalog_entries_are_offered_for_reading(self):
        self.index.write_text('~~~\n- [示例](demo.md)\n~~~\n<!--\n- [注释](fake.md)\n-->\n'
                              '- [单位](units.md)\n', encoding='utf-8')
        execution = Bag(working_directory=self.root, member_revision='rev',
                        member_role='entry', member_registry=scope(),
                        spec_invocation=(self.job, 'entry', None, '测量'))
        specs.prepare(execution, '测量', self.connect)
        self.assertEqual(execution.project_spec_paths, ('specs/units.md',))
        execution.member_spec_targets = execution.project_spec_paths
        execution.project_spec_reads = (('specs/demo.md', 'a' * 64),)
        with self.assertRaisesRegex(ValueError, '已变化'):
            specs.record(execution, Bag(), self.connect)

    def test_reading_rule_does_not_count_as_business_read(self):
        self.instruction += '\n本次读取：["specs/units.md"]'
        self.plan = plan(self.instruction)
        old = specs._digest(self.body.read_text(encoding='utf-8'))
        receipt = dict(operation='read_file', path='specs/units.md', status='read', before=old, after=old)
        for files, verdict in (([], '待核对'), ([receipt], '负责人已核对')):
            self.job = verdict
            self.start()
            self.run_step('collaborator', reply(), files=files)
            self.run_step('owner', reply(evidence='规范核对：{"t1":{"unit":["符合","长度 5 米","有单位"]}}'))
            self.assertEqual(self.view()['spec_summary'], verdict + ' · 单位规范')
            self.assertEqual(self.view()['file_notice'], '')

    def test_terminal_notice_tracks_actual_writes_and_missing_records(self):
        self.instruction += '\n本次写入：["out.md"]'
        self.plan = plan(self.instruction)
        receipt = dict(operation='create_file', path='out.md', status='created', before=None, after='a' * 64)
        same = dict(receipt, operation='edit_file', status='unchanged', before='a' * 64)
        for index, (files, expected) in enumerate([
                ([], ''), ([same], ''), ([receipt], '实际改动未自动回退。'),
                ([{'status': 'unknown'}], '文件写入结果待核对。')]):
            self.job = 'writing-' + str(index)
            with patch(__name__ + '.scope', return_value=scope('write')):
                self.start()
                self.run_step('collaborator', reply(), files=files)
            self.assertEqual(self.view()['file_notice'], expected)
            with closing(self.connect()) as db:
                blocked = dict(state=dict(phase='blocked'), plan=self.plan)
                specs.present(db, self.job, blocked, for_display=True)
                self.assertEqual(blocked['file_notice'], expected)
            with closing(self.connect()) as db, db:
                db.execute("DELETE FROM collab_project_specs WHERE job_id=? AND call_id!='entry'", (self.job,))
            self.assertEqual(self.view()['file_notice'], '文件写入结果待核对。')

    def test_changed_rules_do_not_authorize_old_task(self):
        self.start()
        self.body.write_text('新约定', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.run_step('collaborator', reply())
        with self.assertRaises(ValueError):
            self.run_step('final', reply(), allowed=False)

    def test_different_owner_must_review_before_work(self):
        self.plan['owner_id'] = 'grok'
        self.start()
        with self.assertRaisesRegex(ValueError, '指定负责人'):
            self.run_step('collaborator', reply())
        self.run_step('owner', reply('continue_work', evidence='规范确认：通过'), agent='grok')
        self.assertIn('必须注明米', self.run_step('collaborator', reply()))

    def test_owner_review_independent_of_wording_and_skipped_for_simple_projects(self):
        self.plan['owner_id'] = 'grok'
        for n, text in enumerate(('负责人须先\n判定适用规范', 'The owner must review before delegation.')):
            self.job = 'wording-' + str(n)
            self.entry.write_text(text, encoding='utf-8')
            self.start()
            with self.assertRaisesRegex(ValueError, '指定负责人'):
                self.run_step('collaborator', reply())
        self.index.write_text('简版约定', encoding='utf-8')
        self.instruction = '算出答案'
        self.plan = plan(self.instruction, 'grok')
        self.job = 'simple'
        self.run_step('entry', reply('continue_work', plan=self.plan))
        self.run_step('collaborator', reply())
        self.run_step('owner', reply(), agent='grok')
        self.assertEqual(self.view()['spec_summary'], '')

    def register_foreign_owner(self, invoke):
        self.plan = plan(self.instruction, 'grok')
        self.plan['tasks'][0]['agent_id'] = 'grok'
        self.plan['final_responder_id'] = 'codex'
        entry = reply('continue_work', plan=self.plan)
        self.run_step('entry', entry, call_id='entry',
                      reads=[('specs/units.md', specs._digest(self.body.read_text(encoding='utf-8')))])
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,
                content,created_at,status) VALUES ('room','codex','user',?,'now','completed')""", (wire(entry),))
        service = CollaborationService(self.path, invoke, lambda job: True)
        service.registry_for_job = lambda job: scope()
        service.register_entry(self.job, 'room', 'codex', '测量', entry, wire(entry), entry_message_id=1)
        return service

    def test_owner_review_does_not_start_business_without_budget(self):
        service = self.register_foreign_owner(lambda *a, **kw: self.fail('unauthorized invocation'))
        with closing(self.connect()) as db, db:
            db.execute('UPDATE collab_lifecycle SET round_limit=used+3 WHERE job_id=?', (self.job,))
        service.drive(self.job)
        view = service.material(self.job)[0]
        self.assertEqual(view['state']['phase'], 'blocked')
        self.assertIn('额度不足', view['state']['reason'])

    def test_scheduler_reserves_owner_review_before_worker_and_separate_final(self):
        roles = []
        def invoke(job, agent, role, prompt, *, call_id):
            roles.append((role, agent))
            if len(roles) == 1:
                response = reply('continue_work', evidence='规范确认：通过')
            elif role == 'owner':
                response = reply(evidence='规范核对：{"t1":{"unit":["符合","长度 5 米","已注明单位"]}}')
            else:
                response = reply()
            received = self.run_step(role, response, agent=agent, call_id=call_id)
            if role == 'final':
                self.assertNotIn('规范判定', prompt)
                self.assertNotIn('交付物必须注明米', received)
                self.assertIn('负责人已核对 · 单位规范', received)
            return 'completed', wire(response)

        service = self.register_foreign_owner(invoke)
        service.drive(self.job)
        service.drive(self.job)
        view = service.material(self.job)[0]
        self.assertEqual(view['state']['phase'], 'completed', view['state'])
        self.assertEqual(roles, [('owner', 'grok'), ('collaborator', 'grok'),
                                 ('owner', 'grok'), ('final', 'codex')])
        self.assertEqual(view['spec_summary'], '负责人已核对 · 单位规范')
        self.assertEqual(public_task(view)['state']['final_text'], '成果')

    def test_internal_handoff_stays_out_of_visible_messages(self):
        self.start()
        raw = wire(reply('continue_work', plan=self.plan)) + '\n@Grok'
        messages = [dict(id=1, sender_id='codex', content=raw, execution_progress=dict(events=['仅内部'])),
                    dict(id=2, sender_id='user', content=raw),
                    dict(id=3, sender_id='grok', content=raw)]
        with closing(self.connect()) as db:
            specs.public_messages(db, messages)
        self.assertEqual(messages[0]['content'], '成果')
        self.assertEqual(messages[0]['execution_progress']['events'], [])
        self.assertEqual([m['content'] for m in messages[1:]], [raw, raw])

    def test_no_file_room_retains_separate_progress_without_protocol_preview(self):
        self.plan = plan('用给定材料回答')
        self.run_step('entry', reply('continue_work', plan=self.plan), allowed=False)
        activity = dict(seq=1, lane='process', text='正在整理问题')
        events = [activity, dict(seq=2, lane='answer_preview', text='内部协议片段'),
                  dict(seq=3, lane='process', text='交接码:wb-receipt-1234567890abcdef'),
                  dict(seq=4, lane='process', text='wb-receipt-1234567890abcdef')]
        messages = [dict(id=1, sender_id='codex', content='成果', execution_progress=dict(events=events))]
        with closing(self.connect()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS shared_requests(job TEXT, audience TEXT)")
            db.execute("INSERT INTO shared_requests(job,audience) VALUES (?,?)", (self.job, json.dumps(
                dict(room_mode='none', files_mode='none', project_specs=False))))
            specs.public_messages(db, messages)
        self.assertEqual(messages[0]['execution_progress']['events'], [activity])

    def test_no_implicit_access_or_history_forwarding(self):
        self.plan = plan('用给定材料回答')
        with patch.object(specs, '_read', side_effect=AssertionError('attempted local access')):
            self.run_step('entry', reply('continue_work', plan=self.plan), allowed=False)
            self.assertEqual(self.view()['spec_summary'], '本次未核对项目规范')
        with closing(self.connect()) as db, db:
            db.executemany("""INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,
                content,created_at,status) VALUES ('room',?,? ,?,'now','completed')""",
                [('codex', 'user', '受限原文'), ('user', 'codex', '用户原文')])
        prompt = build_agent_prompt('room', 'grok', 3, '新问题', self.root, open_database=self.connect,
                    max_messages=5, max_message_chars=300, include_bridge=False, include_project=False)
        self.assertNotIn('受限原文', prompt)
        self.assertIn('用户原文', prompt)

    def test_managed_origin_hides_missing_entry_from_card_and_later_members(self):
        self.start()
        raw = '答复\n' + wire(reply('continue_work', plan=self.plan))
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS shared_requests(job TEXT, audience TEXT)')
            db.execute('INSERT INTO shared_requests(job,audience) VALUES (?,?)', (self.job, '{"room_mode":"project"}'))
            db.execute('DELETE FROM collab_project_specs')
            db.executemany("""INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,
                 content,created_at,status) VALUES ('room','codex','user',?,'now','completed')""",
                 [(raw,), ('普通消息',)])
        for missing_table in (False, True):
            if missing_table:
                with closing(self.connect()) as db, db:
                    db.execute('DROP TABLE collab_project_specs')
            view = self.view()
            self.assertIn('待核对', view['spec_summary'])
            self.assertEqual(view['plan']['tasks'][0]['instruction'], '测量')
            prompt = build_agent_prompt('room', 'grok', 3, '新问题', self.root, open_database=self.connect,
                        max_messages=5, max_message_chars=300, include_bridge=False, include_project=False)
            self.assertNotIn('agent-collaboration', prompt)
            self.assertIn('普通消息', prompt)

    def test_unicode_indented_decision_hidden_on_card_and_in_final_material(self):
        self.instruction = self.instruction.replace('\n', '\n　')
        self.plan = plan(self.instruction)
        self.start()
        self.assertEqual(self.view()['plan']['tasks'][0]['instruction'], '测量')
        item = dict(self.plan['tasks'][0], state='completed', deps='[]', result='')
        material = specs.scoped_material(dict(plan=self.plan), [item], [], 'final', None)
        self.assertNotIn('规范判定', json.dumps(material, ensure_ascii=False))

    def test_project_rules_require_an_accessible_index_but_allow_direct_chat(self):
        self.index.write_text('简版约定', encoding='utf-8')
        for allowed in (False, True):
            self.job = 'entry-' + str(allowed)
            with self.assertRaisesRegex(ValueError, '规范条目'):
                self.run_step('entry', reply('continue_work', plan=self.plan), allowed=allowed)
            direct = dict(self.plan, tasks=[])
            with self.assertRaisesRegex(ValueError, '入口直接'):
                self.run_step('entry', reply(plan=direct, result='已修改 d.txt', evidence='已写入'), allowed=allowed)
            prompt = self.run_step('entry', reply(plan=direct, result='你好', evidence='仅交流'), allowed=allowed)
            self.assertIn('仅交流', prompt)
            self.assertIn('仅交流', entry_prompt('问候', scope(allowed=allowed)))

    def test_missing_or_unreadable_evidence_cannot_take_down_task_list(self):
        self.start()
        with closing(self.connect()) as db, db:
            for fact in ('[]', 'bad-json', '{"version":2,"allowed":true}', '{"version":1,"allowed":true}'):
                db.execute("UPDATE collab_project_specs SET fact=?", (fact,))
                view = dict(state=dict(phase='completed'), plan=self.plan)
                specs.present(db, self.job, view)
                self.assertIn('待核对', view['spec_summary'])
                self.assertEqual(public_task(view)['plan']['tasks'][0]['instruction'], '测量')
            db.execute('DROP TABLE collab_attempts')
            specs.present(db, self.job, view)
            self.assertIn('待核对', view['spec_summary'])

    def test_isolated_planner_is_not_granted_tools(self):
        execution = Bag(member_registry=scope(), execution_policy='c02_repair_v1',
                        spec_invocation=('job', 'call', None, 'test'))
        with patch.object(specs, '_read', side_effect=AssertionError('unexpected pre-read')):
            with self.assertRaisesRegex(ValueError, '未扩大权限'):
                specs.prepare(execution, '问题', self.connect)
        self.assertFalse(hasattr(execution, 'project_spec_paths'))

    def test_rule_rejection_preserves_format_audit_but_has_no_accepted_record(self):
        execution = Bag(token=Bag(run_id='isolated'), member_registry=scope(), member_role='entry',
                        spec_invocation=(self.job, 'entry', None, self.instruction),
                        working_directory=self.root, member_revision='rev', member_files=[])
        specs.prepare(execution, '问题', self.connect)
        audit = dict(source='json', original_sha256='0' * 64)
        execution.project_spec_fact['format_repair'] = audit
        with self.assertRaisesRegex(specs.InvalidDecision, '读取回执'):
            specs.record(execution, Bag(status='completed', text=wire(reply('continue_work', plan=self.plan))),
                         self.connect)
        with closing(self.connect()) as db:
            record = db.execute('SELECT fact FROM collab_project_specs WHERE run_id=?', ('isolated',)).fetchone()
            self.assertEqual(json.loads(record[0])['format_repair'], audit)
            self.assertEqual(specs._records(db, self.job), [])

    def test_missing_receipt_missing_file_and_direct_completion(self):
        with self.assertRaisesRegex(ValueError, '读取回执'):
            self.run_step('entry', reply('continue_work', plan=self.plan))
        with self.assertRaisesRegex(ValueError, '入口直接'):
            self.run_step('entry', reply(plan=dict(self.plan, tasks=[])), reads=[('specs/units.md', 'a' * 64)])
        with self.assertRaisesRegex(ValueError, '入口直接'):
            self.run_step('entry', reply(plan=dict(self.plan, tasks=[])))
        self.body.unlink()
        with self.assertRaises(ValueError):
            specs._read(self.root, 'specs/units.md')
        self.index.unlink()
        with self.assertRaisesRegex(ValueError, '未能完整读取'):
            self.run_step('entry', reply('continue_work', plan=self.plan))

    def failed_run(self, role='entry', tool=False, *, live=False):
        """Full historical grant and the real tracker. No process is created or resumed."""
        from workbench.collaboration import member_scope
        from workbench.collaboration.collaboration_actions import ActionStore
        from workbench.execution.execution_tracking import ExecutionTracker

        request = dict(content='@Codex 测量', recipients=['codex'], collaboration_scope=['codex'],
                       member_revision='rev', room_mode='project', room_revision=8, request_id='sample-request-01')
        current = dict(members=['codex'], collaboration=['codex'], generations={'codex':'gen'},
                       project_specs=True, revision='rev', project_files='read', files={'codex':'read'})
        self.grant = member_scope.request_scope(current, request)
        self.job, self.mid = 'entry-2', 2
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.assertIsNone(member_scope.prepare(db, 'room', request, self.grant, current))
            db.execute("INSERT INTO workbench_messages VALUES (1,'room','user','codex',?,'now','completed')",
                       (request['content'],))
            db.execute("INSERT INTO workbench_messages VALUES (2,'room','codex','user','','now','pending')")
            attempt_identity.register_entry_attempt(db, 2, 'codex', 'room', request['content'])
            member_scope.record(db, 'room', request, self.grant, 1, {'codex':2}, True)
        tracker = self.tracker = ExecutionTracker(self.path)

        def run(role, call, tool, status):
            self.token = tracker.begin_run(agent_id='codex', conversation_id='room', instance_id='test',
                source_kind='collaboration', source_job_id=self.job, source_call_id=call,
                source_message_id=self.mid, planning_entry=role=='entry', config_snapshot={})
            tracker.enter_adapter(self.token)
            if tool:
                tracker.set_launch_snapshot(self.token, dict(member_role=role, member_files_mode='read'))
                tracker.mark_running(self.token)
                tracker.record_process(self.token, 12, 34)
                with tracker.resume_guard(self.token) as permitted:
                    self.assertTrue(permitted)
                    tracker.record_resume_result(self.token, 'succeeded')
            if live and status == 'failed':
                return
            tracker.finish_run(self.token, outcome=status, exit_evidence='confirmed' if tool else 'not_started')
            with closing(self.connect()) as db, db:
                db.execute("UPDATE workbench_messages SET status=? WHERE id=?", (status, self.mid))

        call = 'entry'
        if role != 'entry':
            run('entry', call, True, 'completed')
            store = ActionStore(self.path)
            store.create(self.job, request['content'], self.plan)
            store.initialize(self.job)
            store.bind(self.job, 'room')
            call, self.mid = 'second', 3
            store.reserve_attempt(self.job, call, 'codex', role, '复核')
            with closing(self.connect()) as db, db:
                db.execute("INSERT INTO collab_calls VALUES (?,'entry','codex','entry','completed','',NULL)", (self.job,))
                db.execute("INSERT INTO workbench_messages VALUES (3,'room','codex','user','','now','pending')")
                attempt_identity.bind_message(db, self.job, call, self.mid)
        run(role, call, tool, 'failed')
        if role != 'entry' and not live:
            with closing(self.connect()) as db, db:
                db.execute("UPDATE collab_calls SET state='failed' WHERE call_id=?", (call,))
        return call

    def entry_error(self, error, *, live=False):
        import threading
        from workbench.workers import dispatch
        done = threading.Event()
        if not live:
            done.set()
        run = dict(state_lock=threading.Lock(), cancel_requested=False, execution=Bag(done=done,
                   released=True, token=self.token, member_audience=self.grant))
        with self.assertLogs(level='WARNING') as events:
            dispatch.fail_entry_message(self.mid, 'transport failed', error, active_run=lambda _:run,
                                        connect_workbench=lambda **kw:self.connect())
        return events.output

    def history_failure(self, db, state='failed'):
        message = dict(id=self.mid, sender_id='codex', status=state, content='private 模型自称规范正文未读取')
        protect_history(db, [message])
        self.assertNotIn('private', message['content'])
        return message['content']

    def test_prepared_material_limit_is_exact_and_explains_recovery(self):
        call = self.failed_run(live=True)
        self.index.write_text('简版约定', encoding='utf-8')
        docs = {'AGENTS.md':'', 'specs/README.md':'简版约定'}
        size = 90000 - len(json.dumps(dict(rules={}, documents=docs), ensure_ascii=False))

        def prepare(length):
            self.entry.write_text('规' * length, encoding='utf-8')
            ex = Bag(member_role='entry', member_registry=self.grant.registry(), member_audience=self.grant,
                     member_revision=self.grant.revision, token=self.token, working_directory=self.root,
                     spec_invocation=(self.job, call, None, 'test'))
            return specs.prepare(ex, 'test', self.connect)

        self.assertIn('规' * size, prepare(size))
        for length in (size+1, 90001):
            with self.assertRaises(specs.LoadFailure) as caught:
                prepare(length)
            self.assertEqual(caught.exception.kind, 'limit')
        self.entry_error(caught.exception, live=True)
        self.tracker.finish_run(self.token, outcome='failed', exit_evidence='not_started')
        with closing(self.connect()) as db:
            hint = self.history_failure(db)
            for expected in ('材料过长', '精简入口、索引或必读规范', '本步未启动', '只补未完成'):
                self.assertIn(expected, hint)
            self.assertNotIn('规规', hint)
            self.assertNotIn('AGENTS.md', hint)

    def test_required_body_can_exceed_combined_material_limit(self):
        self.entry.write_text('入口' * 25000, encoding='utf-8')
        self.body.write_text('正文' * 20000, encoding='utf-8')
        self.start()
        for role in ('owner', 'collaborator'):
            with self.subTest(role=role), self.assertRaises(specs.LoadFailure) as caught:
                self.run_step(role, reply())
            self.assertEqual(caught.exception.kind, 'limit')

    def test_preparation_failure_only_after_corresponding_failed_exit(self):
        # Exercise both persisted history reads and the scoped failure handler.
        self.failed_run()
        self.index.write_text('- [private](../private.md)', encoding='utf-8')
        with self.assertRaises(specs.LoadFailure) as caught:
            self.run_step('entry', reply())
        self.assertEqual(caught.exception.kind, 'catalog')
        self.entry_error(caught.exception)
        with closing(self.connect()) as db:
            hint = self.history_failure(db)
            self.assertIn('相对路径', hint)
            self.assertIn('本步未启动', hint)
            self.assertEqual(self.history_failure(db), hint)
            self.assertIn('已停止', self.history_failure(db,'cancelled'))
            for mutation in (
                "DELETE FROM collab_attempt_evidence WHERE stage='spec_load'",
                "UPDATE collab_attempt_evidence SET source='dispatch' WHERE stage='spec_load'",
                "UPDATE collab_attempt_evidence SET classification='owner/catalog' WHERE stage='spec_load'",
                "UPDATE collab_attempt_evidence SET details_json='invalid' WHERE stage='spec_load'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.pid',13) WHERE stage='transport'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.fence',7) WHERE stage='spec_load'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.fence',"
                "json('true')) WHERE stage='spec_load'",
                "UPDATE collab_attempt_evidence SET stage='exit:unknown' WHERE stage='exit:not_started'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.exit_evidence',"
                "'confirmed') WHERE stage='transport'",
                "UPDATE collab_attempt_evidence SET classification='failed' WHERE stage='transport'",
                "UPDATE execution_runs SET exit_confirmed=1",
                "UPDATE shared_requests SET receipt=json_set(receipt,'$.assistant_message_ids.codex',5)",
                "UPDATE shared_requests SET receipt=json_set(receipt,'$.user_message_id',json('true'))",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.member_role','ordinary')",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.collaboration_startup.agent_id','grok')",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.collaboration_startup.conversation_id','x')",
                "UPDATE execution_runs SET cancel_requested=1",
                "UPDATE shared_requests SET audience='{}'",
                "UPDATE shared_requests SET audience=json_set(audience,'$.members[0]','grok')",
                "UPDATE shared_requests SET audience=json_set(audience,'$.room_mode','read','$.files_mode','write')",
                "UPDATE shared_requests SET audience=json_set(audience,'$.generations[0]','other')",
                "UPDATE shared_requests SET audience=json_set(audience,'$.room_revision',json('true'))",
                "UPDATE execution_domains SET fence=0",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,"
                "'$.process.evidence_source','external') WHERE stage='spec_load'",
                """INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,source_job_id,
                    source_call_id,source_message_id,instance_id,config_snapshot,state,exit_confirmed)
                    SELECT 'other',agent_id,conversation_id,source_kind,source_job_id,source_call_id,
                           source_message_id,instance_id,config_snapshot,state,exit_confirmed FROM execution_runs""",
                *("UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$."+key+"',json('true'))"
                  for key in ('collaboration_startup.version','collaboration_startup.message_id',
                              'collaboration_startup.target_attempt','collaboration_startup.attempt_semantic_version',
                              'execution_identity.fence','recovery_result.identity_rejected')),
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.execution_identity.outcome','cancelled')",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.execution_identity.exit_evidence','confirmed')",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.recovery_result.dispatch_allowed',json('false'))",
            ):
                with self.subTest(mutation=mutation):
                    db.execute(mutation)
                    self.assertNotIn('未启动', self.history_failure(db))
                    db.rollback()
            db.execute("UPDATE collab_attempt_evidence SET stage='authority', classification='authority_failed',"
                       "reason=? WHERE stage='transport'", (correction.AUTHORITY_CHANGED['entry'],))
            self.assertEqual(self.history_failure(db), correction.AUTHORITY_CHANGED['entry'])
        self.index.unlink()
        for problem in ('index', 'entry'):
            with self.assertRaises(specs.LoadFailure) as caught:
                self.run_step('entry', reply())
            self.assertEqual(caught.exception.kind, problem)
            if problem == 'index':
                self.entry.unlink()

    def read_spec_body(self, ex, contents):
        from workbench.adapters import member_files
        from workbench.desktop.project_access import ProjectAccess

        ex.member_spec_targets = ex.project_spec_paths
        auth = ProjectAccess._authorize(Bag(permission=lambda run:nullcontext()), dict(execution=ex), None)
        journal = self.root.parent / 'reads'
        journal.mkdir()
        path = 'specs/units.md'
        with member_files.journal(self.root, journal, 'read', auth) as read:
            for content in contents:
                self.body.write_text(content, encoding='utf-8')
                self.assertFalse(read(dict(name='read_file', arguments=dict(path=path)))['isError'])
        reads = [(row['path'], row['after']) for row in member_files.receipts(journal)]
        return reads

    def test_changed_while_reading_authorized_body(self):
        call = self.failed_run(tool=True, live=True)
        ex = Bag(member_role='entry', member_registry=self.grant.registry(), member_audience=self.grant,
                 member_revision=self.grant.revision, member_files_mode='read', member_file_targets=(),
                 member_read_targets=(), token=self.token, tracker=self.tracker, working_directory=self.root,
                 spec_invocation=(self.job, call, None, 'test'))
        specs.prepare(ex, 'test', self.connect)
        path = 'specs/units.md'
        reads = self.read_spec_body(ex, ('first clause', 'changed clause'))
        self.assertEqual(len(reads), 2)
        self.assertNotEqual(reads[0][1], reads[1][1])
        response = Bag(status='completed')
        ex.member_files = []
        for change in (dict(project_spec_reads=reads + [('unknown', 'a'*64)]),
                       dict(spec_read_failed=path)):
            attempt = Bag(**{**vars(ex), 'project_spec_reads':reads, **change})
            with self.assertRaises(ValueError) as caught:
                specs.record(attempt, response, self.connect)
            self.assertNotIsInstance(caught.exception, specs.LoadFailure)
        ex.project_spec_reads = reads
        with self.assertRaises(ValueError) as caught:
            specs.record(ex, Bag(status='failed'), self.connect)
        self.assertNotIsInstance(caught.exception, specs.LoadFailure)
        with self.assertRaises(specs.LoadFailure) as caught:
            specs.record(ex, response, self.connect)
        self.entry_error(caught.exception, live=True)
        with closing(self.connect()) as db:
            self.assertNotIn('变化', self.history_failure(db))
        self.tracker.finish_run(self.token, outcome='failed', exit_evidence='confirmed')
        with closing(self.connect()) as db:
            hint = self.history_failure(db)
            self.assertIn('读取期间项目规范已变化', hint)
            self.assertNotIn('未启动', hint)
            self.assertNotIn('clause', hint)
            self.assertNotIn(path, hint)
            db.execute("""UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,
                  '$.collaboration_startup.pid',NULL,'$.collaboration_startup.created_filetime',NULL)""")
            db.execute("""UPDATE collab_attempt_evidence SET details_json=json_set(details_json,
                  '$.process.pid',NULL,'$.process.created_filetime',NULL)""")
            self.assertNotIn('变化', self.history_failure(db))

    def test_owner_prepared_body_counts_before_first_tool_read(self):
        call = self.failed_run('owner', tool=True, live=True)
        with closing(self.connect()) as db:
            entry_run, = db.execute("SELECT run_id FROM execution_runs WHERE source_call_id='entry'").fetchone()
        base = dict(member_registry=self.grant.registry(), member_audience=self.grant,
                    member_revision=self.grant.revision, working_directory=self.root, member_files=[],
                    member_files_mode='read', member_file_targets=(), member_read_targets=())
        entry = Bag(**base, member_role='entry', token=Bag(run_id=entry_run),
                    spec_invocation=(self.job, 'entry', None, '@Codex 测量'))
        path = 'specs/units.md'
        specs.prepare(entry, 'test', self.connect)
        entry.member_spec_targets = entry.project_spec_paths
        entry.project_spec_reads = [(path, specs._digest(specs._read(self.root, path)))]
        payload = reply('continue_work', plan=self.plan)
        specs.record(entry, Bag(status='completed', text=wire(payload)), self.connect)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE collab_calls SET payload=?,text=? WHERE call_id='entry'",
                       (json.dumps(payload), wire(payload)))
        ex = Bag(**base, member_role='owner', token=self.token, tracker=self.tracker,
                 spec_invocation=(self.job, call, None, '复核'))
        prompt = specs.prepare(ex, 'test', self.connect)
        original = ex.spec_review_inputs[0][path]
        self.assertIn(original, prompt)
        reads = self.read_spec_body(ex, ['新约定', '新约定'])
        response = Bag(status='completed', text=wire(reply()))
        ex.project_spec_reads = reads + [('unknown', 'a'*64)]
        with self.assertRaises(ValueError) as rejected:
            specs.record(ex, response, self.connect)
        self.assertNotIsInstance(rejected.exception, specs.LoadFailure)
        for observed in (reads[:1], reads):
            ex.project_spec_reads = observed
            with self.assertRaises(specs.LoadFailure) as caught:
                specs.record(ex, response, self.connect)
            self.assertEqual(caught.exception.kind, 'reread')
            self.assertEqual(ex.project_spec_fact['provided'][path], specs._digest(original))
        with closing(self.connect()) as db, db:
            db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (self.mid,))
            db.execute("UPDATE collab_calls SET state='failed' WHERE call_id=?", (call,))
            attempt_identity.record_evidence(db, self.job, call, stage='transport',
                                             source='dispatch', classification='LoadFailure')
        specs.record_failure(self.connect, ex, self.job, call, 'owner', 'dispatch', caught.exception.kind)
        self.tracker.finish_run(self.token, outcome='failed', exit_evidence='confirmed')
        with closing(self.connect()) as db:
            hint = self.history_failure(db)
            view = dict(state=dict(phase='failed'), plan=self.plan, management_closed=False,
                        cleanup_pending=False, failure_message=correction.UNVERIFIED)
            specs.present(db, self.job, view)
            self.assertTrue(hint.startswith(public_task(view)['state']['reason']))
            self.assertIn('本次读取期间项目规范已变化', hint)
            for private in ('未启动', original, '新约定', path):
                self.assertNotIn(private, hint)

    def test_invalid_diagnostic_encoding_does_not_break_history_or_focus(self):
        from workbench.desktop.focus import include_reply
        from workbench.storage.web_store import fetch_messages
        self.failed_run()
        self.entry_error(specs.LoadFailure('entry', 'private'))

        def history():
            page = fetch_messages('room', 500, open_database=self.connect)
            self.assertEqual(page[0]['content'], '@Codex 测量')
            focused = []
            include_reply(focused, lambda **kw:self.connect(), dict(target=self.mid, conversation='room'))
            self.assertEqual(focused[0]['content'], page[-1]['content'])
            return focused[0]['content']

        original = history()
        self.assertIn('规范入口', original)
        for field in ('source', 'classification', 'reason', 'details_json'):
            with self.subTest(field=field):
                table = "collab_attempt_evidence"
                with closing(self.connect()) as db, db:
                    previous, = db.execute(f"SELECT {field} FROM {table} WHERE stage='spec_load'").fetchone()
                    db.execute(f"UPDATE {table} SET {field}=CAST(x'80' AS TEXT) WHERE stage='spec_load'")
                self.assertIn('未接收', history())
                with closing(self.connect()) as db, db:
                    db.execute(f"UPDATE {table} SET {field}=? WHERE stage='spec_load'", (previous,))
                self.assertEqual(history(), original)

    def test_optional_diagnostic_cannot_open_during_migration(self):
        from workbench.execution.migration_barrier import MigrationBarrier
        from workbench.storage.web_store import connect_workbench
        call = self.failed_run()
        self.entry_error(ValueError('private'))
        with MigrationBarrier(self.path, exclusive=True), self.assertLogs(level='WARNING'):
            specs.record_failure(lambda:connect_workbench(DB_PATH=self.path),
                                 Bag(member_audience=self.grant, token=self.token),
                                 self.job, call, 'entry', 'entry_dispatch', 'entry')
        with closing(self.connect()) as db:
            self.assertIn('未接收', self.history_failure(db))
            self.assertEqual({r[0] for r in db.execute('SELECT stage FROM collab_attempt_evidence')},
                             {'transport', 'exit:not_started'})

    def test_diagnostic_abort_preserves_failure_and_exit_across_reopen(self):
        from workbench.collaboration.interrupted_receipts import close_interrupted_messages
        from workbench.storage.web_store import initialize_workbench_tables
        self.failed_run(live=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TRIGGER reject_hint BEFORE INSERT ON collab_attempt_evidence
                WHEN NEW.stage='spec_load' BEGIN SELECT RAISE(ABORT,'diagnostic failed'); END""")
        events = self.entry_error(specs.LoadFailure('entry', 'private'), live=True)
        self.assertIn('Could not append project input diagnostic', ' '.join(events))
        self.tracker.finish_run(self.token, outcome='failed', exit_evidence='not_started')
        initialize_workbench_tables(DB_PATH=self.path, connect_workbench=lambda **kw:self.connect(), existing_only=True)
        with closing(self.connect()) as db, db:
            close_interrupted_messages(db)
            self.assertEqual(db.execute("SELECT status FROM workbench_messages WHERE id=?",
                                        (self.mid,)).fetchone()[0], 'failed')
            self.assertEqual(dict(db.execute("SELECT stage,classification FROM collab_attempt_evidence")),
                             {'transport':'transport failed', 'exit:not_started':'failed'})
            self.assertIn('未接收', self.history_failure(db))
            self.assertEqual(db.execute("SELECT count(*) FROM execution_runs").fetchone()[0], 1)

    def test_review_change_is_scoped_to_later_step(self):
        call = self.failed_run('owner')
        with self.assertRaises(specs.LoadFailure) as caught:
            specs._review_version(dict(instruction='核对'), {}, 'private', specs._digest('old'), specs._digest('new'))
        specs.record_failure(self.connect, Bag(token=self.token, member_audience=self.grant),
                             self.job, call, 'owner', 'dispatch', caught.exception.kind)
        with closing(self.connect()) as db:
            attempt_identity.record_evidence(db, self.job, call, stage='transport',
                                             source='dispatch', classification='LoadFailure')
            hint = self.history_failure(db)
            self.assertIn('生效的版本', hint)
            self.assertIn('只补未完成', hint)
            def card(**overrides):
                data = dict(state=dict(phase='failed'), plan=self.plan, management_closed=False,
                            cleanup_pending=False, failure_message=correction.UNVERIFIED)
                data.update(overrides)
                specs.present(db,self.job,data)
                return public_task(data)
            view = card()
            self.assertIn('生效的版本', view['failure_message'])
            self.assertNotIn('另发请求', view['failure_message'])
            self.assertTrue(hint.startswith(view['failure_message']))
            self.assertEqual(view['state']['reason'], view['failure_message'])
            self.assertEqual(card(failure_message=correction.RULES_FAILED)['failure_message'], correction.RULES_FAILED)
            for flag in ('management_closed','cleanup_pending'):
                self.assertEqual(card(**{flag:True})['failure_message'], correction.UNVERIFIED)
            db.commit()
            for contradiction in (
                "UPDATE shared_requests SET receipt=json_set(receipt,'$.assistant_message_ids.codex',3)",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.member_role','ordinary')",
                "UPDATE collab_attempt_evidence SET reason=CAST(x'80' AS TEXT) WHERE stage='spec_load'",
            ):
                with self.subTest(contradiction=contradiction):
                    db.execute(contradiction)
                    self.assertNotIn('规范已变化', self.history_failure(db))
                    self.assertEqual(card()['failure_message'], correction.UNVERIFIED)
                    db.rollback()
            attempt_identity.record_evidence(db, self.job, call, stage='authority',
                source='collaboration_lifecycle', classification='authority_failed',
                reason=correction.AUTHORITY_CHANGED['owner'])
            self.assertEqual(self.history_failure(db), correction.AUTHORITY_CHANGED['owner'])
            self.assertEqual(card()['failure_message'], correction.UNVERIFIED)
            db.rollback()
            db.execute("INSERT INTO collab_calls VALUES (?,'other','codex','owner','failed','private',NULL)",
                       (self.job,))
            self.assertEqual(card()['failure_message'], correction.UNVERIFIED)

    def test_refused_spec_read_is_not_a_client_or_business_file_error(self):
        import threading
        from workbench.adapters import member_files
        from workbench.desktop.project_access import ProjectAccess, file_outcome
        agent = Bag(permission=lambda run:nullcontext())
        call = self.failed_run(tool=True)
        path = 'specs/unavailable.md'
        for case in ('ordinary','revoked','outside','malformed','unknown','duplicate','client','missing'):
            with self.subTest(case=case):
                ex = Bag(member_role='ordinary' if case=='ordinary' else 'entry', member_files_mode='read',
                         member_file_targets=(), member_read_targets=(), member_audience=self.grant,
                         member_spec_targets=() if case=='ordinary' else (path,),
                         effect_gate=threading.Lock(), _stop_requested=lambda: False,
                         tracker=Bag(collaboration_file_guard=lambda _:nullcontext()), token=self.token)
                args = dict(path='other.md' if case=='outside' else path)
                if case=='malformed':
                    args['extra'] = True
                if case=='revoked':
                    ex.tracker.collaboration_file_guard = lambda _: self.deny_spec_read()
                auth = ProjectAccess._authorize(agent, dict(execution=ex), None)
                folder = self.root.parent / case
                folder.mkdir()
                with member_files.journal(self.root, folder, 'read', auth) as read:
                    for _ in range(2 if case=='duplicate' else 1):
                        self.assertTrue(read(dict(name='read_file',arguments=args))['isError'])
                ex.member_files = member_files.receipts(folder)
                if case=='unknown':
                    ex.member_files.append(dict(status='unknown'))
                text, status = file_outcome(ex,'private','failed' if case=='client' else 'completed')
                self.assertEqual(status, 'failed')
                self.assertEqual(getattr(ex,'spec_read_rejected',False), case=='missing')
        ex.spec_invocation = self.job,call,None,'test'
        ex.project_spec_fact = dict(version=1, allowed=True, rules=dict(unit=dict(path=path),
                                   other=dict(path='specs/other.md')), provided={})
        specs.record(ex, Bag(text=text,status=status), self.connect)
        with closing(self.connect()) as db:
            attempt_identity.record_evidence(db,self.job,call,stage='transport',source='entry_dispatch',
                                             classification='failed',reason='private')
            hint = self.history_failure(db)
            self.assertIn('必读文件和读取权限', hint)
            self.assertNotIn('未启动', hint)
            db.commit()
            for mutation in (
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[0].status','unknown')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[0].operation','edit_file')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[0].path','other.md')",
                "UPDATE collab_project_specs SET fact=json_remove(fact,'$.refused_rule')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.rules.unit.path','other.md')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.refused_rule','other')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.version',29)",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.version',json('true'))",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.member_files_mode','none')",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.member_role','ordinary')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files',json_array())",
                "UPDATE collab_project_specs SET fact='bad'",
                "DELETE FROM collab_project_specs",
            ):
                with self.subTest(mutation=mutation):
                    db.execute(mutation)
                    self.assertEqual(self.history_failure(db), correction.CALL_FAILED)
                    db.rollback()
            db.execute("UPDATE collab_attempt_evidence SET classification='entry/index' WHERE stage='spec_load'")
            self.assertEqual(self.history_failure(db), correction.CALL_FAILED)

    def deny_spec_read(self):
        raise ValueError('permission revoked')

    def test_corrupt_assignment_is_not_evidence_of_a_change(self):
        self.start()
        with closing(self.connect()) as db:
            raw, = db.execute("SELECT fact FROM collab_project_specs WHERE call_id='entry'").fetchone()
        for key, invalid in [
                *((path, value) for path in ('AGENTS.md', 'specs/README.md', 'specs/units.md')
                  for value in (None, 'x', 1)),
                ('version', 'unknown'), ('version', True), ('path', 'specs/other.md')]:
            fact = json.loads(raw)
            if key == 'version':
                fact[key] = invalid
            elif key == 'path':
                fact['rules']['unit']['path'] = invalid
                fact['provided'][invalid] = 'a'*64
            elif invalid is None:
                del fact['provided'][key]
            else:
                fact['provided'][key] = invalid
            with closing(self.connect()) as db, db:
                db.execute("UPDATE collab_project_specs SET fact=? WHERE call_id='entry'", (json.dumps(fact),))
            for role in ('owner', 'collaborator'):
                with self.subTest(key=key, value=invalid, role=role), self.assertRaises(ValueError) as caught:
                    self.run_step(role, reply())
                self.assertNotIsInstance(caught.exception, specs.LoadFailure)
        with closing(self.connect()) as db, db:
            self.assertEqual(db.execute('SELECT count(*) FROM collab_project_specs').fetchone()[0], 1)
            db.execute("UPDATE collab_project_specs SET fact=? WHERE call_id='entry'", (raw,))
        self.run_step('owner', reply(), files=[], reads=[('specs/units.md', specs._digest('交付物必须注明米。'))])
        self.index.write_text('新版索引', encoding='utf-8')
        for role in ('owner', 'collaborator'):
            with self.assertRaises(specs.LoadFailure) as caught:
                self.run_step(role, reply())
            self.assertEqual(caught.exception.kind, 'changed')

    def test_same_target_across_owner_tasks_cannot_change_between_preparations(self):
        original = self.body.read_text(encoding='utf-8')
        second = dict(self.plan['tasks'][0], task_id='t2')
        self.instruction += '\n本次写入：["specs/units.md"]'
        self.plan = plan(self.instruction)
        self.plan['tasks'].append(second)
        receipt = dict(operation='edit_file', status='edited', path='specs/units.md',
                       before=specs._digest(original), after=specs._digest('新约定'))
        with patch(__name__ + '.scope', return_value=scope('write')):
            self.start()
            self.run_step('collaborator', reply(), files=[receipt])
        self.body.write_text('新约定', encoding='utf-8')
        read = specs._read
        observed = []

        def restore_between_tasks(root, path):
            text = read(root, path)
            if path == receipt['path']:
                observed.append(text)
                if len(observed) == 1:
                    self.body.write_text(original, encoding='utf-8')
            return text

        with patch.object(specs, '_read', restore_between_tasks), self.assertRaises(specs.LoadFailure) as caught:
            self.run_step('owner', reply())
        self.assertEqual(observed, ['新约定', original])
        self.assertEqual(caught.exception.kind, 'changed')

    def test_rules_are_not_applied_retroactively(self):
        self.instruction += '\n本次写入：["specs/units.md"]'
        self.plan = plan(self.instruction)
        old = specs._digest(self.body.read_text(encoding='utf-8'))
        receipt = dict(operation='edit_file', status='edited', path='specs/units.md',
                       before=old, after=specs._digest('新约定'))
        with patch(__name__ + '.scope', return_value=scope('write')):
            self.start()
            self.run_step('collaborator', reply(), files=[receipt])
        self.body.write_text('新约定', encoding='utf-8')
        prompt = self.run_step('owner', reply())
        self.assertIn(old, prompt)
        self.assertNotIn('新约定', prompt)
        with closing(self.connect()) as db:
            stored, = db.execute("SELECT fact FROM collab_project_specs WHERE call_id=?", (f'c{self.seq}',)).fetchone()
            self.assertNotIn(receipt['path'], json.loads(stored)['provided'])
        # The verified edit is the baseline for any subsequent tool read in this invocation.
        for count in (1, 2):
            reads = [(receipt['path'], specs._digest('另一次变更'))] * count
            with self.assertRaises(specs.LoadFailure) as caught:
                self.run_step('owner', reply(), files=[], reads=reads)
            self.assertEqual(caught.exception.kind, 'reread')
        self.run_step('owner', reply(), files=[], reads=[(receipt['path'], receipt['after'])])
        self.body.write_text('另一次变更', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '已变化'):
            self.run_step('owner', reply())

    def test_owner_checks_entry_and_index_even_without_required_rules(self):
        for simple in (True, False):
            if simple:
                self.index.write_text('简版约定', encoding='utf-8')
                self.instruction = '只计算'
            else:
                self.index.write_text('- [测量](units.md)', encoding='utf-8')
                self.instruction = '只计算\n规范判定：{"units":"not_applicable 不涉及测量"}'
            self.plan = plan(self.instruction)
            for path in (self.entry, self.index):
                self.job = str(simple) + path.name
                before = path.read_text(encoding='utf-8')
                self.run_step('entry', reply('continue_work', plan=self.plan))
                self.run_step('collaborator', reply())
                path.write_text(before + '\nNEW RULE', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, '已变化'):
                    self.run_step('owner', reply())
                path.write_text(before, encoding='utf-8')

    def test_review_requires_declared_entry_edit_and_matching_receipt(self):
        self.index.write_text('简版约定', encoding='utf-8')
        before = self.entry.read_text(encoding='utf-8')
        receipt = dict(operation='edit_file', status='edited', path='AGENTS.md',
                       before=specs._digest(before), after=specs._digest('新入口'))
        for declared, files in ((False, [receipt]), (True, []), (True, [receipt])):
            self.job = f'change-{declared}-{len(files)}'
            self.entry.write_text(before, encoding='utf-8')
            self.instruction = '修改约定\n本次写入：["AGENTS.md"]' if declared else '计算答案'
            self.plan = plan(self.instruction)
            with patch(__name__ + '.scope', return_value=scope('write')):
                self.run_step('entry', reply('continue_work', plan=self.plan))
                self.run_step('collaborator', reply(), files=files)
                self.entry.write_text('新入口', encoding='utf-8')
                if declared and files:
                    self.assertIn(receipt['before'], self.run_step('owner', reply()))
                else:
                    with self.assertRaisesRegex(ValueError, '已变化'):
                        self.run_step('owner', reply())

    def test_simple_workspace_has_no_invented_spec_names(self):
        from workbench.desktop.first_run import TEMPLATE
        for path, text in TEMPLATE.items():
            (self.root / path).write_text(text, encoding='utf-8')
        self.instruction = '读取项目资料'
        self.plan = plan(self.instruction)
        with patch.object(specs, '_read', wraps=specs._read) as reads:
            prompt = self.run_step('entry', reply('continue_work', plan=self.plan))
        self.assertEqual([c.args[1] for c in reads.call_args_list], ['AGENTS.md', 'specs/README.md'])
        self.assertIn('只处理用户授权的项目和任务', prompt)
        self.run_step('collaborator', reply())
        self.run_step('owner', reply())
        self.assertEqual(self.view()['spec_summary'], '')
