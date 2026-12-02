"""Exercise the push checker against temporary repositories and synthetic secrets."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CHECK = Path(__file__).with_name('pre_push.py').resolve()


class PrePushTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='siws-push-test-')
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME='SIWS test', GIT_AUTHOR_EMAIL='test@example.invalid',
                        GIT_COMMITTER_NAME='SIWS test', GIT_COMMITTER_EMAIL='test@example.invalid')
        self.git('init', '-q', '--template=')
        (self.repo / 'README.md').write_text('baseline\n')
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, env=self.env, text=True).strip()

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'synthetic commit')
        return self.git('rev-parse', 'HEAD')

    def scan(self, *args, updates=''):
        return subprocess.run([sys.executable, '-B', str(CHECK), *args], cwd=self.repo, env=self.env,
                              input=updates, capture_output=True, text=True)

    def test_clean_new_branch_uses_remote_history(self):
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        (self.repo / '.env.example').write_text('SIWS_INFLUX_TOKEN=\n')
        head = self.commit()
        result = self.scan('--hook', 'origin', updates=f'refs/heads/team {head} refs/heads/team {"0" * 40}\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Checked 1 outgoing commit', result.stdout)

    def test_deleted_credentials_are_detected_without_echoing_values(self):
        marker = 'gh' + 'p_' + 'Z' * 36
        (self.repo / '.env').write_text('demo=' + marker)
        (self.repo / 'notes.txt').write_text(marker)
        self.commit()
        (self.repo / '.env').unlink()
        (self.repo / 'notes.txt').unlink()
        self.commit()
        result = self.scan('--base', self.base)
        self.assertEqual(result.returncode, 1)
        self.assertIn('.env', result.stderr)
        self.assertIn('notes.txt', result.stderr)
        self.assertNotIn(marker, result.stderr + result.stdout)

    def test_invalid_base_fails_closed(self):
        result = self.scan('--base', 'origin/missing')
        self.assertEqual(result.returncode, 2)

    def test_existing_branch_checks_every_commit_since_the_remote_tip(self):
        (self.repo / 'keys').mkdir()
        (self.repo / 'keys/deploy.pem').write_text('synthetic\n')
        self.commit()
        (self.repo / 'keys/deploy.pem').unlink()
        head = self.commit()
        result = self.scan('--hook', 'origin', updates=f'refs/heads/main {head} refs/heads/main {self.base}\n')
        self.assertEqual(result.returncode, 1)
        self.assertIn('keys/deploy.pem', result.stderr)
        self.assertIn('Checked 2 outgoing commit', result.stdout)

    def test_every_ref_in_one_push_is_checked(self):
        (self.repo / 'clean.txt').write_text('ok\n')
        clean = self.commit()
        self.git('checkout', '-q', '-b', 'other', self.base)
        (self.repo / 'local.db').write_bytes(b'SQLite format 3\0synthetic')
        dirty = self.commit()
        updates = (f'refs/heads/main {clean} refs/heads/main {self.base}\n'
                   f'refs/heads/other {dirty} refs/heads/other {"0" * 40}\n'
                   f'(delete) {"0" * 40} refs/heads/old {self.base}\n')
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        result = self.scan('--hook', 'origin', updates=updates)
        self.assertEqual(result.returncode, 1)
        self.assertIn('local.db', result.stderr)
        self.assertIn('Checked 2 outgoing commit', result.stdout)

    def test_merge_result_is_checked(self):
        self.git('checkout', '-q', '-b', 'side')
        (self.repo / 'side.txt').write_text('side\n')
        self.commit()
        self.git('checkout', '-q', '-')
        (self.repo / 'main.txt').write_text('main\n')
        self.commit()
        self.git('merge', '-q', '--no-commit', 'side')
        marker = 'AKIA' + 'Q' * 16
        (self.repo / 'merged.cfg').write_text(marker)
        head = self.commit()
        result = self.scan('--base', self.base)
        self.assertEqual(result.returncode, 1)
        self.assertIn('merged.cfg', result.stderr)
        self.assertNotIn(marker, result.stderr + result.stdout)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)

    def test_base_mode_checks_the_named_branch_not_just_head(self):
        self.git('checkout', '-q', '-b', 'other')
        (self.repo / 'id.key').write_text('synthetic\n')
        self.commit()
        self.git('checkout', '-q', '-')
        self.assertEqual(self.scan('--base', self.base).returncode, 0)  # HEAD itself is clean.
        result = self.scan('--base', self.base, '--head', 'other')
        self.assertEqual(result.returncode, 1)
        self.assertIn('id.key', result.stderr)
        self.assertEqual(self.scan('--base', self.base, '--head', 'missing').returncode, 2)

    def test_unfetched_remote_tip_fails_closed(self):
        result = self.scan('--hook', 'origin', updates=f'refs/heads/main {self.base} refs/heads/main {"1" * 40}\n')
        self.assertEqual(result.returncode, 2)

    def test_unreadable_file_contents_fail_closed(self):
        (self.repo / 'notes.txt').write_text('ordinary text\n')
        self.commit()
        blob = self.git('rev-parse', 'HEAD:notes.txt')
        (self.repo / '.git/objects' / blob[:2] / blob[2:]).unlink()
        result = self.scan('--base', self.base)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('Checked', result.stdout)

    def test_large_files_are_reported_and_small_ones_scanned(self):
        (self.repo / 'big.bin').write_bytes(b'0' * (8 * 1024 * 1024 + 1))
        (self.repo / 'small.txt').write_text('xox' + 'b-' + '1' * 20)
        self.commit()
        result = self.scan('--base', self.base)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Content scan skipped (>8 MiB): 'big.bin'", result.stdout)
        self.assertIn('small.txt', result.stderr)


class GitHookTest(unittest.TestCase):
    """Real pushes between temporary local repositories through tools/git-hooks/pre-push."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='siws-push-hook-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME='SIWS test', GIT_AUTHOR_EMAIL='test@example.invalid',
                        GIT_COMMITTER_NAME='SIWS test', GIT_COMMITTER_EMAIL='test@example.invalid')
        self.remote = self.root / 'remote.git'
        self.repo = self.root / 'main'
        self.git(self.root, 'init', '-q', '--bare', '--template=', str(self.remote))
        self.git(self.root, 'init', '-q', '--template=', '-b', 'main', str(self.repo))
        self.git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        (self.repo / 'README.md').write_text('baseline\n')
        self.git(self.repo, 'add', 'README.md')
        self.git(self.repo, 'commit', '-qm', 'baseline')
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        # Installed as documented: the hook is copied into the shared hooks directory and finds the scanner.
        (self.repo / 'tools/git-hooks').mkdir(parents=True)
        shutil.copy(CHECK, self.repo / 'tools/pre_push.py')
        shutil.copy(CHECK.parent / 'git-hooks/pre-push', self.repo / 'tools/git-hooks/pre-push')
        (self.repo / '.git/hooks').mkdir(exist_ok=True)
        shutil.copy(self.repo / 'tools/git-hooks/pre-push', self.repo / '.git/hooks/pre-push')

    def git(self, cwd, *args, check=True):
        result = subprocess.run(['git', *args], cwd=cwd, env=self.env, capture_output=True, text=True)
        if check and result.returncode:
            self.fail(result.stderr)
        return result

    def commit_secret(self, cwd, branch):
        self.git(cwd, 'checkout', '-q', '-b', branch)
        marker = 'gh' + 'p_' + 'Y' * 36
        (cwd / 'token.txt').write_text(marker)
        self.git(cwd, 'add', 'token.txt')
        self.git(cwd, 'commit', '-qm', 'synthetic secret')
        self.git(cwd, 'rm', '-q', 'token.txt')
        self.git(cwd, 'commit', '-qm', 'remove it again')
        return marker

    def remote_has(self, branch):
        return bool(self.git(self.remote, 'branch', '--list', branch).stdout.strip())

    def test_main_checkout_blocks_secret_and_allows_clean_push(self):
        marker = self.commit_secret(self.repo, 'leak')
        push = self.git(self.repo, 'push', 'origin', 'leak', check=False)
        self.assertNotEqual(push.returncode, 0)
        self.assertIn('token.txt', push.stderr)
        self.assertNotIn(marker, push.stdout + push.stderr)
        self.assertFalse(self.remote_has('leak'))
        self.git(self.repo, 'checkout', '-q', '-b', 'clean', 'main')
        (self.repo / 'notes.md').write_text('clean\n')
        self.git(self.repo, 'add', 'notes.md')
        self.git(self.repo, 'commit', '-qm', 'clean change')
        self.git(self.repo, 'push', '-q', 'origin', 'clean')
        self.assertTrue(self.remote_has('clean'))

    def test_linked_worktree_uses_main_scanner_and_fails_closed_without_it(self):
        tree = self.root / 'linked'
        self.git(self.repo, 'worktree', 'add', '-q', '-b', 'tree', str(tree), 'main')
        self.assertFalse((tree / 'tools/pre_push.py').exists())
        self.commit_secret(tree, 'tree-leak')
        push = self.git(tree, 'push', 'origin', 'tree-leak', check=False)
        self.assertNotEqual(push.returncode, 0)
        self.assertIn('token.txt', push.stderr)
        self.assertFalse(self.remote_has('tree-leak'))
        (self.repo / 'tools/pre_push.py').rename(self.repo / 'tools/pre_push.moved')
        push = self.git(tree, 'push', 'origin', 'tree-leak', check=False)
        self.assertNotEqual(push.returncode, 0)
        self.assertFalse(self.remote_has('tree-leak'))

    def test_installed_copy_survives_removal_of_the_hook_source(self):
        # A symlinked hook whose target disappears is skipped by Git and the push goes through.
        (self.repo / 'tools/git-hooks/pre-push').unlink()
        self.commit_secret(self.repo, 'leak')
        push = self.git(self.repo, 'push', 'origin', 'leak', check=False)
        self.assertNotEqual(push.returncode, 0)
        self.assertFalse(self.remote_has('leak'))


if __name__ == '__main__':
    unittest.main()
