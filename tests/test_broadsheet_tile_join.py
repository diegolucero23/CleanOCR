from unittest import TestCase


class TileJoinTests(TestCase):
    def test_removes_shared_lines_without_rewriting_line_end_hyphen(self):
        from app.services.broadsheet_tile_join import TileText, join_tiles

        common = ('cession, all being fired in about\n'
                  'five seconds, from six to eight\n'
                  'shots being fired, and then all\n'
                  'shooting ceased; only 12 or 15 men\n'
                  'had passed in, as soon as the shoot-')
        left = TileText('col-1', 1, 0, 6519, 'in very rapid suc-\n' + common)
        right = TileText('col-1', 2, 6019, 12538, common + '\ning was heard, and the men came.')
        result = join_tiles(left, right)
        self.assertEqual(result.status, 'joined')
        self.assertEqual(result.overlap_lines, 5)
        self.assertEqual(result.text, left.text + '\ning was heard, and the men came.')

    def test_refuses_to_delete_short_or_uncertain_matches(self):
        from app.services.broadsheet_tile_join import TileText, join_tiles

        for block in ('one compelling sentence repeats here',
                      'the first line holds several words\nthe second line holds several words [?]\nthe third line is visible'):
            with self.subTest(block=block):
                a = TileText('col-1', 1, 0, 100, f'before\n{block}')
                b = TileText('col-1', 2, 80, 200, f'{block}\nafter')
                result = join_tiles(a, b)
                self.assertEqual(result.status, 'review_needed')
                self.assertIsNone(result.text)

    def test_requires_matching_region_and_source_overlap(self):
        from app.services.broadsheet_tile_join import TileText, join_tiles

        block = 'the first line holds several words\nthe second line holds several words\nthe third line is visible'
        a = TileText('col-1', 1, 0, 100, f'before\n{block}')
        for b in (TileText('col-2', 2, 80, 200, f'{block}\nafter'),
                  TileText('col-1', 3, 80, 200, f'{block}\nafter'),
                  TileText('col-1', 2, 100, 200, f'{block}\nafter')):
            self.assertIsNone(join_tiles(a, b).text)

    def test_flags_repeated_passage_and_punctuation_disagreement(self):
        from app.services.broadsheet_tile_join import TileText, join_tiles

        block = 'the first line holds several words\nthe second line holds several words\nthe third line is visible.'
        b = TileText('col-1', 2, 80, 200, f'{block}\nafter')
        for text in (f'before\n{block}\nagain\n{block}', f'before\n{block[:-1]};'):
            result = join_tiles(TileText('col-1', 1, 0, 100, text), b)
            self.assertEqual(result.status, 'review_needed')
            self.assertIsNone(result.text)
