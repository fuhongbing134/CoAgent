"""Copy only the C1 public outputs; never archive the test workspace."""
import argparse
import hashlib
import json
from pathlib import Path
import re

FILES = ('summary.json', 'summary.md', 'demo/index.html')
MAX_FILE_BYTES = 1024 * 1024


def plain_path(path):
    """Reject existing symlinks/junctions in every ancestor, before resolving."""
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise ValueError('artifact_path_alias')
    return path


def package_artifacts(source, destination):
    source = plain_path(source)
    destination = plain_path(destination)
    if not source.is_dir() or destination.exists() or not destination.parent.is_dir():
        raise ValueError('artifact_requires_source_and_new_destination')
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError('artifact_roots_overlap')
    actual = {p.relative_to(source).as_posix() for p in source.rglob('*') if not p.is_dir()}
    if not {'summary.json', 'summary.md'} <= actual or actual - set(FILES):
        raise ValueError('artifact_unexpected_or_missing_file')
    payloads = {}
    for name in sorted(actual):
        path = plain_path(source / name)
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError('artifact_size_limit')
        raw = path.read_bytes()
        text = raw.decode('utf-8')
        if re.search(r'(?<![A-Za-z])[A-Za-z]:[\\/]|/(?:Users|home)/|-----BEGIN [A-Z ]*PRIVATE KEY-----', text):
            raise ValueError('artifact_private_material')
        payloads[name] = raw
    summary = json.loads(payloads['summary.json'])
    if not isinstance(summary, dict):
        raise ValueError('artifact_invalid_summary')
    destination.mkdir()
    for name, raw in payloads.items():
        target = destination / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(raw)
    manifest = {name: {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
                for name, raw in payloads.items()}
    (destination / 'artifact-manifest.json').write_text(
        json.dumps({'version': 1, 'files': manifest}, indent=2) + '\n', encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        manifest = package_artifacts(args.source, args.output)
    except (ValueError, OSError, UnicodeError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print(f'Artifact packaging failed: {reason}')
        return 1
    print(f'Packaged {len(manifest)} public files; no test workspace included.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
