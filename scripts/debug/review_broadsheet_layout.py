"""Offline review of a broadsheet layout, with selective crop regeneration."""

import argparse
import hashlib
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps


KINDS = {'column', 'heading', 'caption', 'advertisement', 'other'}


def source_sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def init_manifest(source, report):
    """Import the crop diagnostic's exact source-pixel boxes and review flags."""
    with Image.open(source) as raster:
        size = list(raster.size)
    boxes, seams = report['source_boxes'], report['seams']
    if report['source_size'] != size or len(seams) != len(boxes) - 1:
        raise ValueError('Crop report does not match the source dimensions or adjacent regions')
    regions = [{'id': f'column-{i:02d}', 'kind': 'column', 'box': box}
               for i, box in enumerate(boxes, 1)]
    flags = []
    for i, seam in enumerate(seams):
        if seam['needs_review']:
            flags.append({'id': f'seam-{i + 1:02d}', 'regions': [regions[i]['id'], regions[i + 1]['id']],
                          'reason': f"{seam['new_crossings']} crossing(s), {seam['near_ink']} components near the cut in the preview"})
    manifest = {'version': 1, 'source': {'size': size, 'sha256': source_sha256(source)},
                'regions': regions, 'reading_order': [r['id'] for r in regions], 'flags': flags}
    validate_regions(manifest, size)
    return manifest


def validate_regions(manifest, size):
    if manifest['version'] != 1:
        raise ValueError('Unsupported layout manifest version')
    w, h = size
    regions = {}
    for region in manifest['regions']:
        name, kind, box = region['id'], region['kind'], region['box']
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', name):
            raise ValueError(f'Invalid region ID: {name!r}')
        if name in regions or not isinstance(kind, str) or kind not in KINDS:
            raise ValueError(f'Duplicate region ID or invalid kind: {name}')
        if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
            raise ValueError(f'Expected four integer pixel coordinates for {name}')
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
            raise ValueError(f'Invalid or out-of-bounds box for {name}')
        regions[name] = {'id': name, 'box': box, 'kind': kind}
    order = manifest['reading_order']
    if (not regions or not isinstance(order, list) or any(not isinstance(x, str) for x in order)
            or len(order) != len(regions) or set(order) != set(regions)):
        raise ValueError('reading_order must contain each region ID exactly once')
    return regions


def draw_overlay(raster, regions, order, flags, changed):
    preview = ImageOps.contain(raster, (1600, 1600), Image.Resampling.LANCZOS).convert('RGB')
    draw = ImageDraw.Draw(preview)
    sx, sy = preview.width / raster.width, preview.height / raster.height
    flagged = {name for flag in flags for name in flag['regions']}
    for n, name in enumerate(order, 1):
        x0, y0, x1, y1 = regions[name]['box']
        left, top = round(x0 * sx), round(y0 * sy)
        right, bottom = max(left, round(x1 * sx) - 1), max(top, round(y1 * sy) - 1)
        color = '#ae3526' if name in flagged else '#00695c'
        draw.rectangle((left, top, right, bottom), outline=color, width=2)
        label = f'{n:02d} {name}' + (' (edited)' if name in changed else '')
        tx, ty = left + 4, top + 5
        a, b, c, d = draw.textbbox((tx, ty), label, font_size=14)
        draw.rectangle((a - 2, b - 2, c + 2, d + 2), fill=color)
        draw.text((tx, ty), label, fill='white', font_size=14)
    frame = Image.new('RGB', (preview.width, preview.height + 52), '#f1f3f2')
    frame.paste(preview, (0, 52))
    draw = ImageDraw.Draw(frame)
    draw.text((8, 7), 'Offline layout review', fill='#182629', font_size=17)
    draw.text((8, 30), 'Red: flagged in baseline; edits do not clear review flags.', fill='#182629', font_size=13)
    return frame


def review(source, base, edited, output):
    """Apply a manifest to the same source, retaining unresolved baseline flags."""
    with Image.open(source) as raster:
        identity = {'size': list(raster.size), 'sha256': source_sha256(source)}
        if base['source'] != identity or edited['source'] != identity:
            raise ValueError('Manifest source fingerprint does not match this image')
        old = validate_regions(base, raster.size)
        new = validate_regions(edited, raster.size)
        order = edited['reading_order']
        flags = base['flags']
        regenerate = [name for name in order if name not in old or new[name]['box'] != old[name]['box']]
        metadata_changes = [name for name in order if name in old and new[name]['kind'] != old[name]['kind']]
        removed = [name for name in base['reading_order'] if name not in new]
        requires_review = bool(flags or regenerate or metadata_changes or removed or order != base['reading_order'])
        result = {'status': 'review_needed' if requires_review else 'no_flags', 'flags': flags,
                  'reading_order': order, 'regenerated': regenerate, 'removed': removed,
                  'unchanged_pixels': [name for name in order if name not in regenerate]}
        output.mkdir()
        for name in regenerate:
            raster.crop(tuple(new[name]['box'])).save(output / f'{name}.png')
        draw_overlay(raster, new, order, flags, regenerate).save(output / 'overlay.png')
    dump(output / 'review.json', result)
    return result


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def dump(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command, args in [('init', ['image', 'report', 'manifest']),
                          ('review', ['image', 'baseline', 'edited', 'output'])]:
        sub = commands.add_parser(command)
        for arg in args:
            sub.add_argument(arg, type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'init':
            dump(args.manifest, init_manifest(args.image, load(args.report)['crop_check']))
        else:
            print(json.dumps(review(args.image, load(args.baseline), load(args.edited), args.output), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f'Layout review failed: {exc}\n')


if __name__ == '__main__':
    main()
