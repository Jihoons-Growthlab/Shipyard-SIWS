"""Locate shared handoffs in this repository's Git worktrees."""

import argparse
import os
from pathlib import Path
import subprocess


def worktrees():
    result = subprocess.check_output(['git', 'worktree', 'list', '--porcelain', '-z'])
    root = None
    for record in os.fsdecode(result).split('\0'):
        if record.startswith('worktree '):
            root = Path(record.removeprefix('worktree '))
        elif root is not None and (record.startswith('branch ') or record == 'detached'):
            yield record.removeprefix('branch refs/heads/'), root
            root = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name', nargs='?', help='optional handoff name substring')
    args = parser.parse_args()
    shown = set()
    current = Path(os.fsdecode(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'])).rstrip('\n'))
    entries = sorted(worktrees(), key=lambda item: item[1] != current)
    query = (args.name or '').casefold()
    for branch, root in entries:
        for note in sorted((root / 'docs/handoffs').glob('*.md')):
            if not note.is_file() or note.is_symlink() or query not in note.stem.casefold():
                continue
            identity = (note.name, note.read_bytes())
            if identity in shown:
                continue
            shown.add(identity)
            print(f'{branch}\t{note}')
    if not shown:
        print('일치하는 작업 기록 없음')
    return int(not shown)


if __name__ == '__main__':
    raise SystemExit(main())
