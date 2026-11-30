from unittest import TestCase


class RepairTests(TestCase):
    def test_aligned_passages_only_propose_review(self):
        from app.services.broadsheet_repair import compare_passage

        whole = 'Preface. The hole was one\n or or four feet deep. It was covered. End.'
        crop = 'The hole was three or four feet deep. It was covered.'
        result = compare_passage(whole, crop, 'The hole was', 'feet deep. It was covered.')
        self.assertEqual(result.status, 'review_needed')
        assert result.source_span is not None
        self.assertEqual(whole[slice(*result.source_span)], ' one\n or or four ')
        self.assertEqual(result.candidate, ' three or four ')

    def test_missing_repeated_or_reversed_context_does_not_suggest_replacement(self):
        from app.services.broadsheet_repair import compare_passage

        for text in ('Start old End. Start new End.', 'End. Start old', 'Start old'):
            with self.subTest(text=text):
                result = compare_passage(text, 'Start new End.', 'Start', 'End.')
                self.assertEqual(result.status, 'unaligned')
                self.assertIsNone(result.candidate)

    def test_whitespace_is_not_a_difference(self):
        from app.services.broadsheet_repair import compare_passage

        result = compare_passage('Start one\n two End.', 'Start one two End.', 'Start', 'End.')
        self.assertEqual(result.status, 'agreement')
        self.assertIsNone(result.candidate)
