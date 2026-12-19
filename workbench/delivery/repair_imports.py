"""A16. Bind a local diagnosis to a fixed import in the failed workflow step."""
from . import local, repair_files
from .local_guard import Git
from .merge_check import WORKFLOW, WORKFLOW_BLOB
from .reader import Unavailable, require

# Direct, unconditional imports inspected at c2865fe. Matching object IDs
# let us establish these edges without loading test bodies or running scripts.
# Any new entry or new version requires independent inspection.
_EMPTY = 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'
_DOCS_INIT = 'd6cddaacc163c16aa9eaa6b42bea40dbe744afae'
_RUNNER = 'tools/ci/run_offline.py'
_OFFLINE = {
    _RUNNER: '5096a9af6d78949eae16100cdd2e1f7bf116502f',
    'tools/ci/guards.py': 'bf9f83b82b516ad5c542c72f3593a3cc7e84f170',
    'tools/ci/manifest.py': '7ed0d4c55e38bc162cba34b45ffffb0dba9b37f4',
    'tools/ci/worker.py': '422c5d3c3368ce33d071e50e4850fef7e34bd95c',
}
# The offline runner itself imports managed_process. For the other paths
# the fixed manifest selects methods whose modules import these names.
# The docs step uses unittest discovery, not the offline product manifest.
_IMPORTS = {
    'offline': (
        (_RUNNER, _OFFLINE[_RUNNER], ('execution/managed_process',)),
        ('tests/unit/test_collaboration_entry.py', '6dada95cb8fd8f0e6bf066969334813b49db4ba8',
         ('collaboration/collaboration_entry',)),
        ('tests/unit/test_collaboration_foundation.py', '215eba8125763762bd5f76704e0d86c381f12532',
         ('agents/agent_registry', 'collaboration/collaboration_protocol')),
        ('tests/unit/test_collaboration_batches.py', '159545546dd6c635c6bf24d13234cd09a5b4e41d',
         ('collaboration/collaboration_batches', 'collaboration/collaboration_invitation')),
        ('tests/unit/test_collaboration_lifecycle.py', 'f5cc07e48b9279ea1f18a719547508746fc37c05',
         ('collaboration/collaboration_lifecycle',)),
        ('tests/unit/test_execution_tracking.py', 'd7c98a186c74b8ca2c0b48b2ef3dc8a94eca026d',
         ('execution/execution_tracking',)),
        ('tests/unit/test_execution_recovery.py', 'e4f6c4dc5f566702570189c6d91f63b6bcd2a453',
         ('execution/recovery',)),
    ),
    'docs': (
        ('tests/unit/test_docs_answers.py', '182ed62813a5ca6eb4bb51dc4c5e82ba760f1b35',
         ('documents/answers', 'documents/budgets', 'documents/common')),
        ('tests/unit/test_docs_catalog.py', '3a45d8d48d3b4d5a7a5aebb02e26ed28eecc446b', ('documents/catalog',)),
        ('tests/unit/test_docs_retrieval.py', '8146e2d5fc4531dd941d43407a5c4962670fdaee', ('documents/retrieval',)),
        ('tests/unit/test_docs_service.py', '523530482e9185b80b3d4b93a231d14a42496685',
         ('documents/conversation', 'documents/generation', 'documents/service')),
        ('tests/unit/test_docs_execution.py', '97dcf8ddfcd06de27c67c6f463e109e5e9ae895e', ('documents/source',)),
    )
}


def supported(step=None):
    entries = _IMPORTS.get(step, ()) if step else (*_IMPORTS['offline'], *_IMPORTS['docs'])
    return {'workbench/' + name + '.py' for _, _, modules in entries for name in modules}


def _pinned(step, path):
    for entry, oid, modules in _IMPORTS[step]:
        if path in ('workbench/' + module + '.py' for module in modules):
            package = path.rsplit('/', 1)[0]
            pins = {WORKFLOW: WORKFLOW_BLOB, entry: oid, 'workbench/__init__.py': _EMPTY,
                    package + '/__init__.py': _DOCS_INIT if package == 'workbench/documents' else _EMPTY}
            if entry != _RUNNER:
                pins.update({'tests/__init__.py': _EMPTY, 'tests/unit/__init__.py': _EMPTY})
            if step == 'offline':
                pins.update(_OFFLINE)
            return pins
    raise Unavailable('diagnosis')


def _check_tree(entries, step, path, pins):
    require(all(entries.get(name) == ['100644', oid] for name, oid in pins.items()), 'diagnosis')
    # A same-named package or native/bytecode substitute can win over the
    # intended .py source. Check startup and discovery search locations too.
    shadow = (path[:-3] + '/', 'tests/unit/workbench/', 'tools/ci/workbench/',
              *(p[:-3] + '/' for p in pins if p.endswith('.py') and not p.endswith('/__init__.py')))
    forbidden = {'tests/unit/workbench.py', 'tools/ci/workbench.py', 'workbench.py', 'unittest.py',
                 'unittest/__init__.py', 'sitecustomize.py', 'usercustomize.py'}
    if step == 'offline':
        forbidden.update({'tools.py', 'tools/ci.py', 'tools/__init__.py', 'tools/ci/__init__.py'})
    for name in entries:
        lower = name.casefold()
        require(lower not in forbidden and not lower.startswith(shadow)
                and not lower.endswith(('.pyd', '.pyc', '.pth')), 'diagnosis')


def require_import(target, current, snapshot, step, path):
    """An import edge in the pinned tree is not evidence of the remote checkout."""
    try:
        require(snapshot.target == target and path in snapshot.eligible, 'diagnosis')
        pins = _pinned(step, path)
        git = Git(target, current)
        require(git.head() == (snapshot.branch, snapshot.head)
                and git.run('rev-parse', '--verify', snapshot.head + '^{tree}').strip() == snapshot.tree.encode(),
                'diagnosis')
        entries = repair_files._entry_table(git, snapshot.head)
        _check_tree(entries, step, path, pins)
        source = snapshot.sources[path]
        blob = local._blob(repair_files._encode(snapshot.files[path], source.blob_eol))
        require(entries[path] == [source.mode, blob], 'diagnosis')
        git.recheck()
    except Unavailable as error:
        if str(error) in ('exit_unknown', 'not_started', 'expired'):
            raise
        raise Unavailable('diagnosis') from None
    except (KeyError, ValueError, TypeError, OSError):
        raise Unavailable('diagnosis') from None
