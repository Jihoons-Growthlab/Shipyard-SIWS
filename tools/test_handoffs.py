"""Find handoffs across temporary Git worktrees, including uncommitted and same-named notes."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


FIND = Path(__file__).with_name('handoffs.py').resolve()


class HandoffsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='siws-handoffs-test-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_AUTHOR_NAME='SIWS test', GIT_AUTHOR_EMAIL='test@example.invalid',
                        GIT_COMMITTER_NAME='SIWS test', GIT_COMMITTER_EMAIL='test@example.invalid')
        self.main = self.root / 'main'
        self.git(self.root, 'init', '-q', '--template=', '-b', 'main', str(self.main))
        self.note(self.main, 'erection-whatif', 'shared baseline\n')
        self.git(self.main, 'add', '-A')
        self.git(self.main, 'commit', '-qm', 'baseline')
        self.trees = {}
        for branch in ('feature/a', 'feature/b'):
            tree = self.root / branch.replace('/', '-')
            self.git(self.main, 'worktree', 'add', '-q', '-b', branch, str(tree))
            self.trees[branch] = tree

    def git(self, cwd, *args):
        subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True)

    def note(self, tree, name, text):
        path = tree / 'docs/handoffs' / f'{name}.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def find(self, cwd, *args):
        result = subprocess.run([sys.executable, '-B', str(FIND), *args], cwd=cwd, env=self.env,
                                capture_output=True, text=True)
        rows = [line.split('\t') for line in result.stdout.splitlines() if '\t' in line]
        return result.returncode, [(branch, Path(path)) for branch, path in rows]

    def test_same_name_with_different_contents_is_listed_per_branch(self):
        a = self.note(self.trees['feature/a'], 'erection-whatif', 'review notes from A\n')
        b = self.note(self.trees['feature/b'], 'erection-whatif', 'implementation notes from B\n')
        code, rows = self.find(self.main, 'whatif')
        self.assertEqual(code, 0)
        self.assertEqual(sorted(rows), sorted([('main', self.main / 'docs/handoffs/erection-whatif.md'),
                                               ('feature/a', a), ('feature/b', b)]))

    def test_identical_copies_are_shown_once_from_the_current_worktree(self):
        code, rows = self.find(self.trees['feature/b'], 'whatif')
        self.assertEqual(code, 0)
        self.assertEqual(rows, [('feature/b', self.trees['feature/b'] / 'docs/handoffs/erection-whatif.md')])

    def test_untracked_note_in_another_worktree_is_found(self):
        note = self.note(self.trees['feature/a'], 'hull-progress', 'uncommitted\n')
        code, rows = self.find(self.main, 'HULL')
        self.assertEqual(code, 0)
        self.assertEqual(rows, [('feature/a', note)])

    def test_no_match_exits_nonzero(self):
        code, rows = self.find(self.main, 'missing-task')
        self.assertEqual((code, rows), (1, []))


if __name__ == '__main__':
    unittest.main()
