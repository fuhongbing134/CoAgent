"""Build exact source/data artifacts only; never opens any database or service."""
import argparse,hashlib,json,shutil,subprocess
from pathlib import Path

TOOLS=Path(__file__).resolve().parent
RUNTIME=['sync_core.py','sync_cli.py','bootstrap_main.py','startup_checks.py','parent_chain.py',
         'native_preflight.py','writers.ps1','integration.py']


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def build(destination,source,paths,closeout,http_state, *, fixture_parent=None):
    destination=Path(destination).absolute();source=Path(source).absolute()
    if destination.exists():raise ValueError('Package destination must be new')
    closeout=Path(closeout);binding=load(closeout);state_path=Path(http_state);state=load(state_path)
    parent=binding['parent_http'] if fixture_parent is None else load(fixture_parent)
    old_run=Path(state['RunDirectory']);http_package=Path(state['Entry']).parent
    before={e['path']:e['after'] for e in binding['install']}
    before.update({e['path']:e['sha256'] for e in binding['context']})
    if len(before)!=509:raise ValueError('Expected actual closeout509 baseline')
    names=load(paths)
    if not isinstance(names,list) or len(names)!=len(set(p.casefold() for p in names)):raise ValueError('Unique frozen path list required')
    destination.mkdir(parents=True);(destination/'tooling/parent').mkdir(parents=True);(destination/'payload').mkdir()
    # Reuse the runtime path contract implementation against the newly built root.
    import sys
    sys.path.insert(0,str(TOOLS));import sync_core as core
    for name in names:
        core.safe_relative(name)
        if core.forbidden_payload(name):raise ValueError('Database/private source cannot be packaged')
        core.regular(source/name);target=destination/'payload'/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source/name,target)
    for name in RUNTIME:shutil.copyfile(TOOLS/name,destination/'tooling'/name)
    shutil.copyfile(TOOLS/'r3_main.ps1',destination/'r3_main.ps1')
    parent_files={'closeout-binding.json':closeout,'http-manifest.json':http_package/'manifest.json',
        'http-state.json':state_path,'session.json':old_run/'session.json',
        'sync-result.json':old_run/'sync-result.json','startup.json':old_run/parent['startup_file']}
    for name,path in parent_files.items():core.regular(path);shutil.copyfile(path,destination/'tooling/parent'/name)
    save(destination/'tooling/install-contract.json',names)
    entries=[dict(path=name,before=before.get(name),after=sha(source/name)) for name in names]
    context=[dict(path=name,sha256=value) for name,value in sorted(before.items()) if name not in names]
    for item in context:
        if sha(source/item['path'])!=item['sha256']:raise ValueError('Unlisted changed source: '+item['path'])
    files=[dict(path=p.relative_to(destination).as_posix(),sha256=sha(p)) for p in sorted(destination.rglob('*')) if p.is_file()]
    commit=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
    manifest=dict(package_id='REQ004_R3_MAIN_SYNC_V1',schema=1,product_commit=commit,
        main_head=binding['main_head'],main_branch=binding['main_branch'],fixture_only=fixture_parent is not None,
        parent_http=parent,install_contract_sha256=sha(destination/'tooling/install-contract.json'),
        install=entries,context=context,package_files=files)
    save(destination/'manifest.json',manifest)
    print(json.dumps(dict(package=str(destination),install=len(entries),context=len(context),members=len(files),
                         manifest_sha256=sha(destination/'manifest.json')),ensure_ascii=False))
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('destination','source','paths','closeout','http-state'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--fixture-parent',type=Path)
    args=parser.parse_args();build(args.destination,args.source,args.paths,args.closeout,args.http_state,fixture_parent=args.fixture_parent)
