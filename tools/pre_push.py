"""Check outgoing Git commits for local artifacts and common credential formats."""

import argparse
import re
import subprocess
import sys
from pathlib import PurePosixPath
from threading import Thread


PRIVATE_SUFFIXES = {'.key', '.pem', '.p12', '.pfx', '.db', '.dump', '.log'}
MAX_BLOB = 8 * 1024 * 1024
SIGNATURES = (
    re.compile(rb'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----'),
    re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})\b'),
    re.compile(rb'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    re.compile(rb'\bsk-(?:proj-|ant-)[A-Za-z0-9_-]{20,}\b'),
    re.compile(rb'\bxox[baprs]-[A-Za-z0-9-]{15,}\b'),
)


def git(*args):
    result = subprocess.run(['git', *args], capture_output=True, check=True)
    return result.stdout


def private_path(path):
    parts = [part.lower() for part in PurePosixPath(path).parts]
    name = parts[-1]
    return (
        ('secrets' in parts[:-1] or '.ssh' in parts[:-1] or '.aws' in parts[:-1])
        or (name.startswith('.env.') and name != '.env.example')
        or name == '.env'
        or name.endswith(tuple(PRIVATE_SUFFIXES)) or '.sqlite3' in name
        or name.endswith('.sql.gz')
    )


def outgoing(revisions):
    return git('rev-list', *revisions).decode('ascii').splitlines()


def hook_commits(remote, lines, push_url=None):
    commits = set()
    trust_tracking = push_url is None
    if push_url is not None:
        try:
            fetch_urls = git('remote', 'get-url', '--all', '--', remote).decode().splitlines()
        except subprocess.CalledProcessError:
            fetch_urls = []
        trust_tracking = fetch_urls == [push_url]
    for line in lines:
        _, local_id, _, remote_id = line.split()
        if not local_id.strip('0'):
            continue  # The push deletes a remote ref.
        head = git('rev-parse', '--verify', f'{local_id}^{{commit}}').decode().strip()
        # New branches and tags normally share history with known remote refs.
        revisions = [head]
        if remote_id.strip('0'):
            revisions.extend(['--not', remote_id])
        elif trust_tracking:
            revisions.extend(['--not', f'--remotes={remote}'])
        commits.update(outgoing(revisions))
    return commits


def changed_blobs(commit):
    """(object id, path) for every file a commit adds or changes, against each parent of a merge."""
    raw = git('diff-tree', '--root', '-m', '-r', '--no-commit-id', '--no-renames', '--no-abbrev',
              '--diff-filter=AMT', '--raw', '-z', commit).split(b'\0')
    for meta, path in zip(raw[0::2], raw[1::2]):
        _, mode, _, blob, _ = meta.decode('ascii').split(' ')
        if mode != '160000':  # Submodule commits have no content here.
            yield blob, path.decode('utf-8', errors='surrogateescape')


def batch(objects, sizes_only=False):
    """Read many objects through one `git cat-file` process instead of one process per file."""
    option = '--batch-check' if sizes_only else '--batch'
    process = subprocess.Popen(['git', 'cat-file', option], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)

    def feed():
        try:
            with process.stdin:
                process.stdin.write(''.join(f'{name}\n' for name in objects).encode('ascii'))
        except OSError:
            pass  # git stopped early; the reader reports the failure.

    writer = Thread(target=feed, daemon=True)
    writer.start()
    try:
        for _ in objects:
            name, kind, size = process.stdout.readline().decode('ascii').split()  # "missing" fails here.
            size = int(size)
            if sizes_only:
                yield name, kind, size
            else:
                yield name, process.stdout.read(size)
                process.stdout.read(1)  # Object terminator.
    except BaseException:
        process.kill()
        raise
    finally:
        process.stdout.close()
        writer.join()
        if process.wait() and process.returncode != -9:
            raise subprocess.CalledProcessError(process.returncode, 'git cat-file')


def check(commits):
    flagged = set()
    oversized = set()
    paths_of = {}
    for commit in sorted(commits):
        for blob, path in changed_blobs(commit):
            if private_path(path):
                flagged.add((path, 'private file or local artifact'))
            else:
                paths_of.setdefault(blob, set()).add(path)
    scan = []
    for blob, kind, size in batch(sorted(paths_of), sizes_only=True):
        if kind != 'blob':
            continue
        if size > MAX_BLOB:
            oversized.update(paths_of[blob])
        else:
            scan.append(blob)
    for blob, contents in batch(scan):
        if contents.startswith(b'SQLite format 3\0') or any(sig.search(contents) for sig in SIGNATURES):
            flagged.update((path, 'database or credential signature') for path in paths_of[blob])
    for path in sorted(oversized):
        print(f'Content scan skipped (>8 MiB): {path!r}')
    for path, reason in sorted(flagged):
        print(f'Blocked: {path!r} ({reason})', file=sys.stderr)
    print(f'Checked {len(commits)} outgoing commit(s).')
    return int(bool(flagged))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--base', help='remote base to exclude, for example origin/integration/monorepo')
    mode.add_argument('--hook', metavar='REMOTE', help='read Git pre-push ref updates from stdin')
    parser.add_argument('--push-url', help='with --hook: destination URL provided by Git')
    parser.add_argument('--head', default='HEAD', help='with --base: the branch or commit being pushed (default HEAD)')
    args = parser.parse_args()
    try:
        if args.base:
            base = git('rev-parse', '--verify', '--end-of-options', f'{args.base}^{{commit}}').decode().strip()
            head = git('rev-parse', '--verify', '--end-of-options', f'{args.head}^{{commit}}').decode().strip()
            commits = set(outgoing([head, '--not', base]))
        else:
            commits = hook_commits(args.hook, sys.stdin, args.push_url)
        return check(commits)
    except (subprocess.CalledProcessError, ValueError, OSError):
        print('Pre-push check could not read the outgoing history. Check the base ref and fetch if needed.',
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
