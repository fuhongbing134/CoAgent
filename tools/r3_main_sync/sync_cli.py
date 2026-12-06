"""Explicit deployment modes; Status emits one JSON object and never opens SQLite."""
import argparse,json,sys,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import sync_core as core
import parent_chain


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['check','preflight','apply','verify','start','integrate','rollback','status'])
    parser.add_argument('--target',type=Path,default=core.MAIN);parser.add_argument('--run',type=Path)
    parser.add_argument('--wait');parser.add_argument('--codex-cli');parser.add_argument('--grok-cli')
    args=parser.parse_args();m=core.manifest();target=Path(args.target).absolute()
    core.bind_target(target,m);parent_chain.check(m,target)
    if args.action=='check':
        core.source_state(target,m)
        print('R3_MAIN_CHECK_OK=1\nDATABASE_NOT_OPENED=1');return
    if args.action in {'preflight','apply'}:
        run=core.deploy(target,apply=args.action=='apply')
        if run is not None:core.publish_latest(run)
        return
    if not args.run:parser.error('--run is required')
    run,session,target=core.session(args.run,m,target)
    if args.action=='status':
        records={key:[dict(file=p.name,record=core.load(p)) for p in sorted(run.glob(pattern))]
                 for key,pattern in [('verification','verify-*.json'),('startups','startup-*.json'),('integration_intent','integration-intent.json'),
                                     ('integration','integration-result.json'),('rollbacks','rollback-*.json')]}
        print(json.dumps(dict(package_id=core.ID,run_directory=str(run),target=str(target),
             sync=core.load(run/'sync-result.json'),**records),ensure_ascii=False));return
    if args.action=='verify':
        core.verify(run)
        core.save(run/('verify-'+uuid.uuid4().hex+'.json'),dict(result='passed',manifest_hash=session['manifest_hash'],
            source_after_verified=True,database_bytes_unchanged=True,recorded_at=core.stamp()))
    elif args.action=='rollback':core.rollback(run)
    elif args.action=='integrate':
        from integration import integrate
        integrate(run)
    else:
        from bootstrap_main import start
        start(run,args.wait,args.codex_cli,args.grok_cli)


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:
        print('R3_MAIN_INTERRUPTED=1; retain original records',flush=True);raise SystemExit(130)
    except Exception as error:
        print('R3_MAIN_STOP='+str(error),file=sys.stderr,flush=True);raise
