import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image


class ReviewTest(TestCase):
    def test_edits_export_only_affected_regions_with_original_pixels(self):
        from scripts.debug.review_broadsheet_layout import init_manifest, review

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'page.png'
            with Image.new('L', (30, 20), 90) as page:
                page.save(source)
            report = {'source_size': [30, 20], 'source_boxes': [[0, 0, 10, 20],
                      [10, 0, 20, 20], [20, 0, 30, 20]], 'seams': [
                          {'needs_review': False},
                          {'needs_review': True, 'new_crossings': 1, 'near_ink': 2}]}
            base = init_manifest(source, report)
            self.assertEqual(base['flags'][0]['regions'], ['column-02', 'column-03'])
            edited = json.loads(json.dumps(base))
            edited['regions'][1]['box'][2] = edited['regions'][2]['box'][0] = 21
            result = review(source, base, edited, root / 'result')
            self.assertEqual(result['regenerated'], ['column-02', 'column-03'])
            self.assertEqual(result['status'], 'review_needed')
            self.assertEqual(sorted(p.name for p in (root / 'result').glob('column-*.png')),
                             ['column-02.png', 'column-03.png'])
            with Image.open(root / 'result' / 'column-02.png') as crop:
                self.assertEqual(crop.size, (11, 20))
                self.assertEqual(crop.getpixel((0, 0)), 90)
            self.assertTrue((root / 'result' / 'overlay.png').is_file())
