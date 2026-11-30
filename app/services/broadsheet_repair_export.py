"""Export explicitly reviewed OCR repairs to a new transcript and audit log."""

import argparse
import hashlib
import json
from pathlib import Path
import re


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def apply_decisions(raw: bytes, review: dict, decisions: dict,
                    alternatives: dict | None = None,
                    annotations: dict | None = None,
                    selections: dict | None = None) -> tuple[bytes, list[dict]]:
    """Apply accepted spans only. Review offsets use universal newlines."""
    if sha256(raw) != review['source_sha256']:
        raise ValueError('Source transcript fingerprint differs from review packet')
    rows = review['proposals']
    ids = [row['id'] for row in rows]
    if len(ids) != len(set(ids)) or set(decisions) != set(ids):
        raise ValueError('Supply exactly one decision per unique proposal ID')
    text = raw.decode('utf-8')
    normalized = text.replace('\r\n', '\n').replace('\r', '\n')
    # A lone CR becomes one character. A CRLF adds one original character.
    shifts = [match.start() - i for i, match in enumerate(re.finditer(r'\r\n', text))]
    accepted = []
    audit = []
    notes = []
    alternatives = {} if alternatives is None else alternatives
    if not isinstance(alternatives, dict) or any(decisions.get(k) != 'mark_ambiguous' for k in alternatives):
        raise ValueError('Additional readings require a mark_ambiguous decision')
    annotations = {} if annotations is None else annotations
    if not isinstance(annotations, dict) or any(decisions.get(k) != 'mark_ambiguous' for k in annotations):
        raise ValueError('Reviewer annotations require a mark_ambiguous decision')
    selections = {} if selections is None else selections
    if not isinstance(selections, dict) or set(selections) != {k for k, v in decisions.items() if v == 'replace_selection'}:
        raise ValueError('Supply a selection for each replace_selection decision only')
    for number, row in enumerate(rows, 1):
        name = row['id']
        decision = decisions[name]
        if decision not in ('accept', 'reject', 'defer', 'mark_ambiguous', 'replace_selection'):
            raise ValueError(f'Unknown decision for {name!r}')
        replacement = None
        ambiguity = {}
        applied_span, applied_text = row.get('source_span'), row.get('source_text')
        if decision in ('accept', 'mark_ambiguous', 'replace_selection'):
            if row['status'] != 'review_needed' or not isinstance(row.get('candidate'), str):
                raise ValueError(f'Proposal {name!r} has no actionable candidate')
            span = row.get('source_span')
            if not isinstance(span, (list, tuple)) or len(span) != 2 or any(type(n) is not int for n in span):
                raise ValueError(f'Invalid span for {name!r}')
            start, end = span
            if not 0 <= start <= end <= len(normalized) or normalized[start:end] != row.get('source_text'):
                raise ValueError(f'Stale or invalid source span for {name!r}')
            if decision == 'replace_selection':
                edit = selections[name]
                if not isinstance(edit, dict) or set(edit) != {'original', 'replacement'} or any(
                    not isinstance(value, str) or not value.strip() or value != value.strip() for value in edit.values()
                ):
                    raise ValueError('Enter exact nonblank original and replacement text without surrounding whitespace')
                original = edit['original']
                full = normalized[start:end]
                matches = list(re.finditer(r'(?<!\w)' + re.escape(original) + r'(?!\w)', full))
                if len(matches) != 1 or not any(char.isalnum() for char in original):
                    raise ValueError('Selection must match whole words exactly once in the original passage')
                match = matches[0]
                start, end = start + match.start(), start + match.end()
                applied_span, applied_text = [start, end], original
            a = start + sum(pos < start for pos in shifts)
            b = end + sum(pos < end for pos in shifts)
            newline = re.search(r'\r\n|\r|\n', text[a:b]) or re.search(r'\r\n|\r|\n', text)
            replacement = selections[name]['replacement'] if decision == 'replace_selection' else row['candidate']
            if decision == 'mark_ambiguous':
                extra = alternatives.get(name, [])
                if not isinstance(extra, list) or any(not isinstance(s, str) or not s.strip() for s in extra):
                    raise ValueError('Additional readings must be a list of nonblank strings')
                readings = {}
                for label, value in [('Whole-page OCR', row['source_text']), ('crop OCR', replacement),
                                     *(('reviewer alternative', s) for s in extra)]:
                    readings.setdefault(' '.join(value.split()), []).append(label)
                if len(readings) < 2:
                    raise ValueError('Ambiguity requires competing readings')
                variants = list(readings)
                first = row['source_text']
                # Preserve only shared literal characters at either edge of the disputed span.
                left, right = 0, 0
                exact = [first, replacement, *extra]
                exact = [s.strip() for s in exact]
                shortest = min(map(len, exact))
                while left < shortest and len({s[left] for s in exact}) == 1:
                    left += 1
                while right < shortest-left and len({s[-1-right] for s in exact}) == 1:
                    right += 1
                core = exact[0]
                lead = first[:len(first)-len(first.lstrip())]
                tail = first[len(first.rstrip()):]
                label = f'ocr-{number}'
                while f'[^{label}]' in text:
                    label += '-note'
                replacement = lead + core[:left] + f'[unclear][^{label}]' + (core[-right:] if right else '') + tail
                def safe(value):
                    return re.sub(r'([\\`*_{}\[\]<>])', r'\\\1', value)
                note = '; '.join(f'{labels[0]}: “{safe(value)}”' for value, labels in readings.items())
                annotation = annotations.get(name, {})
                fields = {'preferred', 'reasoning', 'evidence'}
                if not isinstance(annotation, dict) or any(k not in fields or not isinstance(v, str) for k, v in annotation.items()):
                    raise ValueError('Invalid reviewer annotation')
                annotation = {k: v.strip() for k, v in annotation.items() if v.strip()}
                preferred = ' '.join(annotation.get('preferred', '').split())
                if preferred and preferred not in readings:
                    raise ValueError('The preferred reading must match a listed reading')
                if preferred:
                    annotation['preferred'] = preferred
                    note += f'. Reviewer favors “{safe(preferred)}” (tentative)'
                note += '.'
                for field in ('reasoning', 'evidence'):
                    if field in annotation:
                        value = safe(' '.join(annotation[field].split()))
                        note += f' {field.title()}: {value}' + ('' if value.endswith(('.', '!', '?')) else '.')
                notes.append(f'[^{label}]: Unresolved reading. {note}')
                ambiguity = {'alternatives': variants, 'reading_attributions': readings, 'footnote': label,
                             'source_replacement_status': 'unresolved', 'reviewer_annotation': annotation}
            inserted = re.sub(r'\r\n|\r|\n', lambda _: newline.group() if newline else '\n', replacement)
            accepted.append((a, b, inserted))
        audit.append({'id': name, 'decision': decision, 'source_span': applied_span,
                      'source_text': applied_text, 'candidate': row.get('candidate'),
                      'replacement': replacement, **ambiguity})
    cursor = 0
    previous_start = -1
    parts = []
    for a, b, replacement in sorted(accepted):
        if a < cursor or a == previous_start:
            raise ValueError('Accepted proposal spans overlap')
        parts.extend((text[cursor:a], replacement))
        cursor, previous_start = b, a
    parts.append(text[cursor:])
    if notes:
        newline = re.search(r'\r\n|\r|\n', text)
        sep = newline.group() if newline else '\n'
        parts.append(sep * 2 + (sep * 2).join(notes) + sep)
    return ''.join(parts).encode('utf-8'), audit


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'review', 'decisions', 'output'):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    try:
        raw, review_bytes, decision_bytes = (p.read_bytes() for p in (args.source, args.review, args.decisions))
        decision_file = json.loads(decision_bytes)
        if decision_file['review_sha256'] != sha256(review_bytes):
            raise ValueError('Decision file is bound to a different review packet')
        revised, entries = apply_decisions(raw, json.loads(review_bytes), decision_file['decisions'],
                                          decision_file.get('alternatives'), decision_file.get('annotations'),
                                          decision_file.get('selections'))
        args.output.mkdir()
        (args.output / 'transcript.txt').write_bytes(revised)
        audit = {'source_sha256': sha256(raw), 'review_sha256': sha256(review_bytes),
                 'decisions_sha256': sha256(decision_bytes), 'export_sha256': sha256(revised),
                 'purpose': decision_file.get('purpose'), 'entries': entries}
        (args.output / 'audit.json').write_text(json.dumps(audit, indent=2) + '\n', encoding='utf-8')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.exit(1, f'Repair export refused: {exc}\n')


if __name__ == '__main__':
    main()
