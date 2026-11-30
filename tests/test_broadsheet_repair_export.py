import hashlib
import unittest


def packet(source):
    return {'source_sha256': hashlib.sha256(source).hexdigest(), 'proposals': [
        {'id': 'depth', 'status': 'review_needed', 'source_span': [0, 3], 'source_text': 'one', 'candidate': 'three'},
        {'id': 'digit', 'status': 'review_needed', 'source_span': [4, 6], 'source_text': '69', 'candidate': '60'},
    ]}


class RepairExportTests(unittest.TestCase):
    def test_replace_only_selected_word(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'He fired, and left.\r\n'
        review = {'source_sha256': hashlib.sha256(raw).hexdigest(), 'proposals': [
            {'id': 'word', 'status': 'review_needed', 'source_span': [0, 19],
             'source_text': 'He fired, and left.', 'candidate': 'He shot; then went.'}]}
        out, audit = apply_decisions(raw, review, {'word': 'replace_selection'},
                                     selections={'word': {'original': 'fired', 'replacement': 'shot'}})
        self.assertEqual(out, b'He shot, and left.\r\n')
        self.assertEqual(audit[0]['source_span'], [3, 8])
        self.assertEqual(audit[0]['source_text'], 'fired')
        for selection in ('ire', 'He shot', ','):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                apply_decisions(raw, review, {'word': 'replace_selection'},
                                selections={'word': {'original': selection, 'replacement': 'shot'}})

    def test_preference_and_evidence_go_in_note_without_resolving_text(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69,\r\n'
        out, audit = apply_decisions(
            raw, packet(raw), {'depth': 'defer', 'digit': 'mark_ambiguous'},
            {'digit': ['68']}, {'digit': {'preferred': '69', 'reasoning': 'The lower stroke narrows.',
                                         'evidence': 'Previous scan, PDF p. 2, is marked 59.'}})
        text = out.decode()
        self.assertIn('6[unclear][^ocr-2]', text)
        self.assertIn('Reviewer favors “69” (tentative).', text)
        self.assertIn('Reasoning: The lower stroke narrows.', text)
        self.assertIn('Evidence: Previous scan, PDF p. 2, is marked 59.', text)
        self.assertEqual(audit[1]['reviewer_annotation']['preferred'], '69')
        self.assertEqual(audit[1]['source_replacement_status'], 'unresolved')

    def test_preference_must_match_a_listed_reading(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69\n'
        with self.assertRaisesRegex(ValueError, 'listed reading'):
            apply_decisions(raw, packet(raw), {'depth': 'defer', 'digit': 'mark_ambiguous'},
                            annotations={'digit': {'preferred': '71'}})

    def test_ambiguity_preserves_shared_glyphs_and_footnotes_all_readings(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69,\r\n'
        out, audit = apply_decisions(raw, packet(raw), {'depth': 'defer', 'digit': 'mark_ambiguous'},
                                     {'digit': ['68', '60']})
        text = out.decode('utf-8')
        self.assertTrue(text.startswith('one 6[unclear][^ocr-2],\r\n'))
        self.assertIn('Whole-page OCR: “69”; crop OCR: “60”; reviewer alternative: “68”', text)
        self.assertEqual(audit[1]['alternatives'], ['69', '60', '68'])
        self.assertEqual(audit[1]['source_replacement_status'], 'unresolved')


    def test_accept_only_selected_proposal_and_preserve_line_endings(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69\r\nunchanged\r\n'
        out, audit = apply_decisions(raw, packet(raw), {'depth': 'accept', 'digit': 'defer'})
        self.assertEqual(out, b'three 69\r\nunchanged\r\n')
        self.assertEqual([row['decision'] for row in audit], ['accept', 'defer'])
        self.assertEqual(audit[0]['replacement'], 'three')
        self.assertIsNone(audit[1]['replacement'])

    def test_reject_and_defer_do_not_modify_bytes(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69\r\n'
        out, _ = apply_decisions(raw, packet(raw), {'depth': 'reject', 'digit': 'defer'})
        self.assertEqual(out, raw)

    def test_missing_decision_or_stale_source_fails_closed(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69\n'
        with self.assertRaises(ValueError):
            apply_decisions(raw, packet(raw), {'depth': 'accept'})
        with self.assertRaises(ValueError):
            apply_decisions(b'two 69\n', packet(raw), {'depth': 'accept', 'digit': 'defer'})

    def test_overlapping_accepted_spans_are_refused(self):
        from app.services.broadsheet_repair_export import apply_decisions

        raw = b'one 69\n'
        review = packet(raw)
        review['proposals'][1].update(source_span=[2, 6], source_text='e 69')
        with self.assertRaises(ValueError):
            apply_decisions(raw, review, {'depth': 'accept', 'digit': 'accept'})
