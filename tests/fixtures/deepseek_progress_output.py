"""Controlled DSH-shaped stdout; no model, tools or project file access."""
import argparse
import json
from pathlib import Path
import sys
import time


TEXT = 'DeepSeek 公开中文🙂说明：文字不能授权或完成任务'
FINAL = 'FINAL_REPLY_ONLY'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--exit-code', type=int, choices=(0, 73), required=True)
    args = parser.parse_args()
    directory = Path.cwd().resolve()
    if (args.release.resolve().parent != directory or
            not (directory / '.deepseek-progress-fixture').is_file()):
        parser.error('Fixture requires an owned temporary directory')
    for event in ({'type': 'thinking', 'text': 'NEVER_SHOW_REASONING'},
                  {'type': 'tool_result', 'result': 'NEVER_SHOW_TOOL'},
                  {'type': 'session', 'sessionId': 'fixture-session'}):
        print(json.dumps(event), flush=True)
    wire = (json.dumps({'type': 'text', 'text': TEXT}, ensure_ascii=False) + '\n').encode('utf-8')
    split = wire.index('中'.encode('utf-8')) + 1
    sys.stdout.buffer.write(wire[:split])
    sys.stdout.buffer.flush()
    time.sleep(.04)
    sys.stdout.buffer.write(wire[split:])
    sys.stdout.buffer.flush()
    print('NEVER_SHOW_STDERR', file=sys.stderr, flush=True)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if args.release.exists():
            print(json.dumps({'type': 'final', 'text': FINAL}), flush=True)
            return args.exit_code
        time.sleep(.01)
    return 74


if __name__ == '__main__':
    raise SystemExit(main())
