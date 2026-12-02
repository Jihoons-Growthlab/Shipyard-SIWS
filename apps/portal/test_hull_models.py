import gzip
import json
import os
import tempfile
import unittest
from pathlib import Path

import hull_models


class HullModelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.models = Path(self.tmp.name)
        (self.models / 'H1').mkdir()
        self.block = self.models / 'H1' / 'H1-001.obj.bytes'
        self.block.write_text('# comment\nmtllib paint.mtl\nusemtl deck\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
        (self.models / 'H1' / 'H1-001.obj.bytes.meta').write_text('unity meta')
        (self.models / 'secret.obj.bytes').write_text('v 9 9 9')

    def read(self, hull):
        body = hull_models.bundle(hull, self.models)
        return None if body is None else json.loads(gzip.decompress(body))

    def test_bundles_block_models_without_comments(self):
        self.assertEqual(self.read('H1'), {'H1-001': 'usemtl deck\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3'})

    def test_rejects_paths_outside_a_hull_folder(self):
        for hull in ('', '..', '../H1', 'H1/..', '.', 'H1/../..', 'NOPE', 'a' * 41):
            with self.subTest(hull=hull):
                self.assertIsNone(hull_models.bundle(hull, self.models))

    def test_rebuilds_when_a_model_changes(self):
        self.read('H1')
        self.block.write_text('usemtl primer\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
        os.utime(self.block, ns=(1, 10 ** 18))
        self.assertTrue(self.read('H1')['H1-001'].startswith('usemtl primer'))


if __name__ == '__main__':
    unittest.main()
