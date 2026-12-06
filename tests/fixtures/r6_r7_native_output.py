"""Finite native stdout producer, not a model or a production launch hook."""
import argparse
import json
import os
from pathlib import Path
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adapter', choices=('codex', 'grok'), required=True)
    parser.add_argument('--token', required=True)
    parser.add_argument('--ready', type=Path, required=True)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--exit-code', type=int, choices=(0, 73), default=0)
    args = parser.parse_args()
    directory = Path.cwd().resolve()
    if (args.ready.resolve().parent != directory
            or args.release.resolve().parent != directory
            or not (directory / '.r6-r7-native-fixture').is_file()):
        parser.error('Fixture paths must belong to the marked test directory')

    text = f'{args.adapter}/{args.token}: 中文🙂中间输出'
    event = ({'type': 'item.completed', 'item': {
        'id': 'progress-1', 'type': 'agent_message', 'text': text}}
        if args.adapter == 'codex' else {'type': 'text', 'data': text})
    wire = (json.dumps(event, ensure_ascii=False) + '\n').encode('utf-8')
    # Deliberately split a UTF-8 code point across separate flushed writes.
    split = wire.index('中'.encode('utf-8')) + 1
    sys.stdout.buffer.write(wire[:split])
    sys.stdout.buffer.flush()
    time.sleep(.04)
    sys.stdout.buffer.write(wire[split:])
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(f'RAW_STDERR_SECRET/{args.adapter}\n'.encode('ascii'))
    sys.stderr.buffer.flush()
    staged = args.ready.with_name(args.ready.name + '.tmp')
    with staged.open('x', encoding='utf-8') as ready:
        json.dump({'pid': os.getpid(), 'adapter': args.adapter}, ready)
    staged.replace(args.ready)

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if args.release.exists() and args.release.read_text(encoding='ascii') == args.token:
            # This fixture-only trailer is written after the live-preview barrier.
            # Final capture must retain it even if no live poll sees this fast tail.
            sys.stdout.buffer.write(f'FINAL_PROOF/{args.adapter}/{args.token}\n'.encode('ascii'))
            sys.stdout.buffer.flush()
            return args.exit_code
        time.sleep(.01)
    return 74


if __name__ == '__main__':
    raise SystemExit(main())
