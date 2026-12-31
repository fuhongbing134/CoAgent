"""Isolated selection from an accepted shared message. Never grant access here."""
from contextlib import closing
import json
from pathlib import Path
import re
import sys

from workbench.adapters.member_files import checked_targets
from workbench.collaboration import managed_receipts, read_summary, result_slot
from workbench.collaboration.attempt_identity import attempt_for_call
from .member_packages import DEEPSEEK, RELEASES, MemberError
from . import result_dsh

_STOP = '无法核实本次工具交接，已停止。请核对原任务，不要重复提交。'


def supported(agent):
    # Until another adapter proves raw arguments and ordered closure, use the existing path.
    return agent == DEEPSEEK and RELEASES[agent].version == '0.3.0-rc.2'


def eligible(ex, agent):
    if not supported(agent) or ex.member_role not in result_slot.ROLES:
        return False
    scope = ex.member_audience
    fact = getattr(ex, 'project_spec_fact', None)
    return (fact is not None and
            scope.members == tuple(ex.member_scope) == (agent,) and
            scope.room_mode == scope.mode_for(agent) == 'read' and
            not fact['rules'] and not fact.get('precheck') and not fact.get('required') and
            not getattr(ex, 'project_spec_paths', ()) and not getattr(ex, 'execution_policy', None))


def requested_file(ex):
    """Only explicit full-text and count requests. Other intents retain their own prompts."""
    instruction = ex.spec_invocation[3].strip()
    match = re.search(
        r'[ \t]([^ \t\r\n,，。]+)(?:[ \t]+一次)?[，,。]\s*'
        r'(?:报告|返回|列出|告诉我)(?:文件)?(?:全文|原文|完整内容)(?:和|及|与)字符数'
        r'(?:[，,。]\s*复核后答复)?(?:[，,。]\s*(?:不要|禁止|不得|请勿)(?:修改|写入|改动)(?:文件|原文)?)?。?$',
        instruction)
    if not match:
        return None
    name = match[1]
    # Both predicates must refer to the very same token, never a later quoted repetition.
    if len(name) > 1024 or name in instruction[:match.start(1)]:
        return None
    if not managed_receipts._single_read(ex, (name,)):
        return None
    try:
        if checked_targets([name]) == (name,):
            return name
    except ValueError:
        pass
    return None


def select(ex, run, connect):
    """Pick once at entry. All later calls must match the accepted entry and run."""
    previous = getattr(ex, 'prior_result_trial', None)
    agent = run['agent_id']
    if not eligible(ex, agent):
        if previous is not None:
            raise MemberError(_STOP)
        return None
    job, call, task, instruction = ex.spec_invocation
    if previous is None:
        if ex.member_role != 'entry' or call != 'entry':
            return None
        target = requested_file(ex)
        if target is None:
            return None
    elif (type(previous) is not list or len(previous) != 3 or previous[1] != agent
          or ex.member_role == 'entry' or type(previous[2]) is not str):
        raise MemberError(_STOP)
    else:
        target = previous[2]
    with closing(connect()) as db:
        row = db.execute('SELECT request_id,receipt FROM shared_requests WHERE room=? AND job=?',
                         (run['conversation_id'], job)).fetchone()
        attempt = attempt_for_call(db, job, call)
        if (not row or not attempt or attempt['target_attempt'] != 1
                or attempt['run_id'] != ex.token.run_id or attempt['agent_id'] != agent
                or attempt['role'] != ex.member_role):
            raise MemberError(_STOP)
        if previous is None:
            receipt = json.loads(row[1])
            original = db.execute("SELECT content FROM workbench_messages WHERE id=? "
                                  "AND conversation_id=? AND sender_id='user'",
                                  (receipt['user_message_id'], run['conversation_id'])).fetchone()
            if not original or original[0] != instruction or job != 'entry-' + str(
                    receipt['assistant_message_ids'].get(agent)):
                raise MemberError(_STOP)
        else:
            tasks = db.execute('SELECT task_id,agent_id FROM collab_tasks WHERE job_id=?',(job,)).fetchall()
            if (previous[0] != row[0] or len(tasks) != 1 or tasks[0][1] != agent or
                    (ex.member_role == 'collaborator' and tasks[0][0] != task) or
                    db.execute('SELECT 1 FROM collab_user_updates WHERE job_id=?',(job,)).fetchone()):
                raise MemberError(_STOP)
            if ex.member_role == 'owner':
                try:
                    ex.review_notice = read_summary.for_owner(
                        getattr(ex, 'prior_read_records', ()), tasks[0][0], agent, target)
                except (ValueError, TypeError, KeyError):
                    raise MemberError(_STOP) from None
    return result_slot.Contract(agent, ex.member_role, target), row[0]


def attach(ex, contract, prompt, prepared, request_id):
    if not prepared.endswith(prompt) or not prompt:
        raise MemberError(_STOP)
    # Preserve the host's project rules. Replace the previous output contract, never user text.
    prefix = prepared[:-len(prompt)]
    if contract.role == 'entry':
        material = ex.spec_invocation[3]
        ex.project_spec_fact['result_trial'] = [request_id, contract.agent, contract.target]
    else:
        _, found, material = prompt.partition('\n完整材料：')
        if not found or not isinstance(json.loads(material), dict):
            raise MemberError(_STOP)
    ex.c_slot = result_slot.Slot(ex, contract, result_dsh.events)
    ex.receipt_marker = 'host-only-C'
    ex.receipt_trace = dict(role=contract.role, finals=None, marker='tool', conversion='none')
    return prefix + result_slot.instructions(contract, material, getattr(ex, 'review_notice', None))


def broker_command(address, contract):
    if not supported(contract.agent) or not re.fullmatch('[0-9]+-[0-9a-f]{32}', address):
        raise MemberError(_STOP)
    return [sys.executable, '-I', '-B', str(Path(__file__).with_name('result_stdio.py').resolve()),
            address, contract.agent, contract.role, 'read_result' if contract.reads else 'result']

