"""Conservative, offline stitching of neighboring OCR tiles in one source region."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TileText:
    region_id: str
    index: int
    top: int
    bottom: int
    text: str


@dataclass(frozen=True)
class TileJoin:
    status: str
    reason: str
    text: str | None = None
    overlap_lines: int = 0


def join_tiles(left: TileText, right: TileText) -> TileJoin:
    """Only remove a well-supported exact suffix/prefix match in overlapping tiles.

    Both inputs must already refer to the same source page/raster. A review
    result has no merged text: callers retain both raw transcriptions.
    """
    if left.region_id != right.region_id or right.index != left.index + 1:
        return TileJoin('review_needed', 'not adjacent tiles of the same region')
    if not (0 <= left.top < right.top < left.bottom < right.bottom):
        return TileJoin('review_needed', 'no ordered source overlap')
    a, b = left.text.splitlines(), right.text.splitlines()
    whole_a, whole_b = [[' '.join(line.split()) for line in seq] for seq in (a, b)]
    choices = []
    for n in range(3, min(30, len(a) - 1, len(b) - 1) + 1):
        block = whole_b[:n]
        if whole_a[-n:] != block:
            continue
        nonempty = [line for line in block if line]
        if len(nonempty) >= 3 and sum(len(line.split()) for line in nonempty) >= 12:
            choices.append(n)
    if len(choices) != 1:
        return TileJoin('review_needed', 'missing or ambiguous exact overlap')
    n = choices[0]
    block = whole_b[:n]
    if (any('[?]' in line or '[illegible]' in line.lower() for line in block)
            or any(seq[i:i+n] == block for seq, at in ((whole_a, len(a)-n), (whole_b, 0))
                   for i in range(len(seq)-n+1) if i != at)):
        return TileJoin('review_needed', 'repeated or uncertain overlap text')
    # Retain the left version of every shared line, including printed hyphens.
    return TileJoin('joined', 'exact shared lines', '\n'.join(a + b[n:]), n)
