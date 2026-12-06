"""Reused frozen R6 metadata policy verification; no model/config disclosure."""
import hashlib,json,os,shutil,subprocess,sys
from pathlib import Path
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def installed_codex_candidates(environment):
    """One bounded read-only Appx metadata query; never an install/update command."""
    if os.name != 'nt':
        return []
    powershell = Path(environment.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not powershell.is_file():
        return []
    script = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
              "@(Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction Stop | "
              "ForEach-Object { $_.InstallLocation }) | ConvertTo-Json -Compress")
    try:
        result = subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',script],
                                env=environment,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12)
    except (OSError,subprocess.TimeoutExpired):
        return []
    if result.returncode:
        return []  # Discovery failure cannot authorize an unsupported executable.
    try:
        locations = json.loads(result.stdout.decode('utf-8-sig'))
    except (ValueError,UnicodeError):
        return []
    if isinstance(locations,str):
        locations = [locations]
    return [Path(location) / 'app/resources/codex.exe' for location in locations[:4]
            if isinstance(location,str)] if isinstance(locations,list) else []


def choose_native(agent, explicit, resolver, expected_sha, environment):
    def matching(candidate):
        if not candidate:
            return None
        try:
            path = Path(shutil.which(str(candidate)) or candidate).expanduser().resolve(strict=True)
            return path if path.is_file() and digest(path) == expected_sha else None
        except OSError:
            return None
    if explicit:
        chosen = matching(explicit)
        if chosen is None:
            raise ValueError('Explicit ' + agent + ' CLI does not match the verified binary SHA; no replacement attempted')
        return chosen
    chosen = matching(resolver())
    if chosen is not None:
        return chosen
    candidates = (installed_codex_candidates(environment) if agent == 'codex'
                  else [Path(environment.get('USERPROFILE',str(Path.home()))) / '.grok/bin/grok.exe'])
    for candidate in candidates:
        chosen = matching(candidate)
        if chosen is not None:
            return chosen
    raise ValueError('No already-installed ' + agent + ' CLI matches the verified SHA; no install/update or model call attempted')


def native_preflight(args, target, environment):
    """Publish hashes/fingerprints only; CLI metadata/configuration stays in memory."""
    sys.path.insert(0,str(target))
    from workbench.adapters.parallel_policy import prepare_text_policy, VERIFIED_BINARIES
    from workbench.adapters.web_backends import resolve_codex_command, resolve_grok_command
    records, chosen = [], {}
    for agent, explicit, resolver in (('codex',args.codex_cli,resolve_codex_command),
                                      ('grok',args.grok_cli,resolve_grok_command)):
        executable = choose_native(agent,explicit,resolver,VERIFIED_BINARIES[agent],environment)
        print('R3_MAIN_NATIVE_SELECTED=' + json.dumps(dict(agent_id=agent,executable=str(executable),
              verified_sha256=VERIFIED_BINARIES[agent]),ensure_ascii=False),flush=True)
        try:
            policy = prepare_text_policy(agent,str(executable),str(target),environment)
        except Exception as error:
            # Raw inspect/MCP output or environment values must not reach a log.
            raise RuntimeError('Native metadata policy verification failed for ' + agent + ' ('
                               + type(error).__name__ + '); configuration output was withheld') from None
        chosen[agent] = str(executable)
        records.append(dict(agent_id=agent,executable=str(executable),verified_sha256=VERIFIED_BINARIES[agent],
                            policy='readonly_parallel_v1',fingerprint=policy.fingerprint,
                            scope='local_native_metadata_only_no_model'))
    return chosen,records
