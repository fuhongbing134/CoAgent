"""Self-contained exact old deployment records; never opens a database."""
from pathlib import Path
import sync_core as core

HTTP_SHA='752ca427f10d9f18cbaf9630e2397b9113b5d78770fa6f836697c5ec2ffd1c45'


def check(m,target):
    folder=core.PACKAGE/'tooling/parent'
    base=core.load(folder/'closeout-binding.json')
    if core.sha(folder/'http-manifest.json')!=HTTP_SHA or base['baseline_http_manifest_sha256']!=HTTP_SHA:
        raise ValueError('Actual HTTP manifest identity changed')
    wanted=m['parent_http']
    if not m.get('fixture_only') and wanted!=base['parent_http']:
        raise ValueError('Actual parent HTTP chain differs from closeout')
    for name,key in [('http-state.json','state_sha256'),('session.json','session_sha256'),
                     ('sync-result.json','sync_result_sha256'),('startup.json','startup_sha256')]:
        if core.sha(folder/name)!=wanted[key]:raise ValueError('Parent record changed: '+name)
    state=core.load(folder/'http-state.json');session=core.load(folder/'session.json')
    result=core.load(folder/'sync-result.json');started=core.load(folder/'startup.json')
    if (Path(state['MainProject']).absolute()!=target or Path(session['target']).absolute()!=target
        or session['package_id']!='REQ004_HTTP_DISCONNECT_FIX_V1' or session['manifest_hash']!=HTTP_SHA
        or session['nonce']!=wanted['session_nonce'] or result['result']!='passed'
        or started['target']!=session['target'] or started['manifest_hash']!=HTTP_SHA
        or started['nonce']!=session['nonce'] or started['a4_enabled'] is not True
        or started['readonly_parallel'] is not True or started['parallel_width']!=2
        or started['automatic_production_retry_enabled'] is not False):
        raise ValueError('Parent was not the exact successful HTTP deployment/start')
    if not m.get('fixture_only'):
        import subprocess
        for args,wanted_value in [(['rev-parse',base['archive_ref']],base['archive_tag_object']),
                                   (['rev-parse',base['archive_ref']+'^{commit}'],base['documentation_commit'])]:
            value=subprocess.check_output(['git','--no-optional-locks','-C',str(target),*args],text=True).strip()
            if value!=wanted_value:raise ValueError('Existing imported archive identity changed')
    if set(session['before']['history'])!={'workbench_messages','collab_jobs','collab_tasks'}:
        raise ValueError('Original protected history is incomplete')
    return session
