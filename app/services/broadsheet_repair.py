"""Locate reviewable OCR disagreements without modifying either transcript."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class PassageReview:
    status: str
    source_span: tuple[int, int] | None = None
    source_text: str | None = None
    candidate: str | None = None


def _between(text: str, before: str, after: str) -> tuple[int, int] | None:
    matches = []
    for anchor in (before, after):
        parts = anchor.split()
        if not parts:
            raise ValueError('Context anchors must not be blank')
        pattern = r'(?<!\w)' + r'\s+'.join(map(re.escape, parts)) + r'(?!\w)'
        hits = list(re.finditer(pattern, text))
        if len(hits) != 1:
            return None
        matches.append(hits[0])
    start, end = matches[0].end(), matches[1].start()
    return (start, end) if start <= end else None


def compare_passage(whole: str, crop: str, before: str, after: str) -> PassageReview:
    """Compare passages bounded by unique, ordered anchors in both transcripts.

    Offsets are Python string indices in the supplied whole-page transcript.
    The caller must supply evidence from the same page and verify the image.
    A candidate is evidence for review, never an instruction to replace text.
    """
    a, b = _between(whole, before, after), _between(crop, before, after)
    if a is None or b is None:
        return PassageReview('unaligned')
    original, alternative = whole[slice(*a)], crop[slice(*b)]
    if original.split() == alternative.split():
        return PassageReview('agreement', a, original)
    return PassageReview('review_needed', a, original, alternative)
