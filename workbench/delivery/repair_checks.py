"""B1 fixed local checks. Compile in memory, never import or execute PR code."""
import ast
from dataclasses import dataclass
from difflib import unified_diff
from hashlib import sha256
import inspect
import re

from .reader import Unavailable, require
from .repair_files import _DIFF_LIMIT, _eligible, _material_text, _text

_STATEMENT = re.compile(r'^[ \t]*(?:def +[a-zA-Z_]\w*\s*\(|[a-zA-Z_]\w*\s*=(?!=))')


@dataclass(frozen=True, repr=False)
class _Issue:
    path: str
    line: int
    rule: str
    reason: str
    call: ast.Call | None = None

    @property
    def scope(self):
        return self.path, self.line, self.rule


def _signature(args):
    # Use sentinels for all defaults and arguments. No names, annotations,
    # descriptors, or default expressions from the PR are evaluated.
    parameter = inspect.Parameter
    parameters = []
    required = len(args.posonlyargs) + len(args.args) - len(args.defaults)
    for i, arg in enumerate([*args.posonlyargs, *args.args]):
        kind = parameter.POSITIONAL_ONLY if i < len(args.posonlyargs) else parameter.POSITIONAL_OR_KEYWORD
        parameters.append(parameter(arg.arg, kind, default=parameter.empty if i < required else None))
    if args.vararg:
        parameters.append(parameter(args.vararg.arg, parameter.VAR_POSITIONAL))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        parameters.append(parameter(arg.arg, parameter.KEYWORD_ONLY,
                                    default=parameter.empty if default is None else None))
    if args.kwarg:
        parameters.append(parameter(args.kwarg.arg, parameter.VAR_KEYWORD))
    return inspect.Signature(parameters)


def _calls(tree):
    # Only a module-level direct call immediately after an undecorated def.
    # No guessing through rebinding, shadowed names, methods or unpacking.
    for function, statement in zip(tree.body, tree.body[1:]):
        if not isinstance(function, ast.FunctionDef) or function.decorator_list:
            continue
        if not isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Expr)):
            continue
        call = statement.value
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == function.name
                and not any(isinstance(arg, ast.Starred) for arg in call.args)
                and all(kw.arg is not None for kw in call.keywords)):
            yield function, call


def _issues(path, text):
    try:
        tree = compile(text, '<repair>', 'exec', flags=ast.PyCF_ONLY_AST, dont_inherit=True)
        compile(tree, '<repair>', 'exec', dont_inherit=True)
    except SyntaxError as error:
        require(error.lineno and error.lineno > 0, 'check_unknown')
        # No source excerpt or exception text is returned to the caller.
        reason = type(error).__name__ + '/' + re.sub(r'line \d+', 'line', error.msg)
        return [_Issue(path, error.lineno, 'Python 编译错误', reason)]
    issues = []
    for function, call in _calls(tree):
        signature = _signature(function.args)
        try:
            signature.bind(*([None] * len(call.args)), **dict.fromkeys(kw.arg for kw in call.keywords))
        except TypeError as error:
            require(_simple_prefix(tree, call), 'diagnosis')
            issues.append(_Issue(path, call.lineno, 'Python 直接调用参数不匹配',
                                 function.name + '/' + str(error), call))
    return issues


def _call_scope(call, line):
    require(call.lineno == call.end_lineno, 'unsafe_path')
    raw = line.encode()
    return raw[:call.func.end_col_offset], raw[call.end_col_offset:]


def _literal_call(call):
    return all(isinstance(arg, ast.Constant) for arg in [*call.args, *(k.value for k in call.keywords)])


def _simple_prefix(tree, call):
    # Imports execute code. Even a literal RHS can fail on unpacking,
    # subscripting or attribute assignment. Check the result target too.
    for node in tree.body:
        if isinstance(node, ast.Expr) or (isinstance(node, ast.Assign)
                                         and all(isinstance(t, ast.Name) for t in node.targets)):
            if node.value is call:
                return True
            if isinstance(node.value, ast.Constant):
                continue
        if (isinstance(node, ast.FunctionDef) and not node.decorator_list
                and not node.returns and not node.type_params
                and all(value is None or isinstance(value, ast.Constant)
                        for value in (*node.args.defaults, *node.args.kw_defaults))
                and not any(isinstance(arg, ast.arg) and arg.annotation for arg in ast.iter_child_nodes(node.args))):
            continue
        return False


def _argument_edit(issue, old_line, new_line, text):
    tree = ast.parse(text, filename='<repair>')
    replacements = [call for _, call in _calls(tree) if call.lineno == issue.line]
    require(len(replacements) == 1, 'unsafe_path')
    call = replacements[0]
    require(_call_scope(issue.call, old_line) == _call_scope(call, new_line), 'unsafe_path')
    # Never drop a nested call or introduce executable expressions while
    # adjusting positional or named literal arguments.
    require(_literal_call(issue.call) and _literal_call(call), 'unsafe_path')


def _syntax_edit(old, new):
    # A compiler location alone is insufficient authority to replace a
    # statement. Permit just one punctuation correction on a def or assignment.
    require(_STATEMENT.match(old), 'unsafe_path')
    same = 0
    for a, b in zip(old, new):
        if a != b:
            break
        same += 1
    left, right = len(old), len(new)
    while min(left, right) > same and old[left - 1] == new[right - 1]:
        left, right = left - 1, right - 1
    old, new = old[same:left], new[same:right]
    require(max(len(old), len(new)) == 1 and set(old + new) <= set('()[]{}:,'), 'unsafe_path')


def _validate_edit(snapshot, edits, issue):
    require(issue and list(edits) == [issue.path], 'selection')
    text = edits[issue.path]
    require(type(text) is str and '\r' not in text, 'selection')
    _text(issue.path, text.encode())
    old = snapshot.files[issue.path].split('\n')
    new = text.split('\n')
    i = issue.line - 1
    require(len(new) == len(old) and i < len(old) and old[:i] == new[:i] and old[i+1:] == new[i+1:]
            and old[i] != new[i] and new[i].strip() and not any(c in new[i] + old[i] for c in '#;\\'),
            'unsafe_path')
    if issue.call:
        _argument_edit(issue, old[i], new[i], text)
    else:
        _syntax_edit(old[i], new[i])


def _diagnosis(snapshot, edits, paths):
    """Return the original and current findings from the same validated inputs."""
    try:
        require(type(edits) is dict and paths and len(set(paths)) == len(paths)
                and set(paths) <= set(snapshot.eligible) and all(_eligible(p) for p in paths), 'selection')
        findings = []
        for path, text in snapshot.files.items():
            if path.endswith('.py'):
                require(not _issues(path, snapshot.base[path]), 'check_unknown')
                findings.extend(_issues(path, text))
        require(len(findings) <= 1 and all(issue.path in paths for issue in findings), 'check_unknown')
        issue = findings[0] if findings else None
        if edits:
            _validate_edit(snapshot, edits, issue)
            remaining = _issues(issue.path, edits[issue.path])
            require(len(remaining) <= 1, 'check_unknown')
            return issue, remaining[0] if remaining else None
        return issue, issue
    except (KeyError, ValueError, TypeError, SyntaxError, RecursionError, OverflowError):
        raise Unavailable('check_unknown') from None


def diagnose(snapshot, edits, paths):
    """None means these limited checks succeeded, never that remote CI passed."""
    _, issue = _diagnosis(snapshot, edits, paths)
    if issue:
        return sha256('\0'.join((issue.path, issue.rule, issue.reason)).encode()).hexdigest()
    return None


def hint(snapshot, edits, paths):
    _, issue = _diagnosis(snapshot, edits, paths)
    require(issue, 'check_unknown')
    return f'{issue.rule} · {issue.path} · 第 {issue.line} 行'


def issue_path(snapshot, paths, edits=None):
    """Recheck the original repair scope and current evidence before each launch."""
    if edits is None:
        edits = {}
    original, issue = _diagnosis(snapshot, edits, paths)
    require(issue and issue.scope == original.scope, 'diagnosis')
    lines = edits.get(issue.path, snapshot.files[issue.path]).split('\n')
    require(issue.line <= len(lines), 'diagnosis')
    line = lines[issue.line - 1]
    require(not any(c in line for c in '#;\\'), 'diagnosis')
    if issue.call:
        require(issue.call.end_lineno == issue.line and _literal_call(issue.call), 'diagnosis')
    else:
        require(_STATEMENT.match(line), 'diagnosis')
    return issue.path


def _diff(before, after):
    result = bytearray()
    for path in sorted(after):
        old, new = before[path], after[path]
        if old == new:
            continue
        for row in unified_diff(old.splitlines(True), new.splitlines(True), 'a/' + path, 'b/' + path):
            result.extend(row.encode())
            if not row.endswith('\n'):
                result.extend(b'\n\\ No newline at end of file\n')
            require(len(result) <= _DIFF_LIMIT, 'too_large')
    return _material_text(bytes(result)) or '候选与目标基线文件内容一致。'


def candidate(snapshot, edits, paths):
    """Complete B-to-candidate review, including PR changes outside the fix."""
    require(edits and _diagnosis(snapshot, edits, paths)[1] is None, 'check_unknown')
    return _diff(snapshot.base, {**snapshot.files, **edits})


def changes(snapshot, edits):
    """Show only the proposed H-to-candidate write-back after candidate()."""
    return _diff(snapshot.files, edits)
