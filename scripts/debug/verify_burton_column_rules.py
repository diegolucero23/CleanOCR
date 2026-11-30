"""Replay the offline rule-fit diagnostic on the Burton PDF page 3 raster."""

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw


PREVIEW_SIZE = (1168, 1600)
TOP, BOTTOM = 8, 1540
SEEDS = (271, 489, 706, 925)
OLD_CUTS = (274, 469, 668, 869)
BASELINE = ((272, 268), (491, 486), (708, 704), (926, 923))
TOLERANCE = 6  # Preview pixels; permits ordinary rasterization differences.


def measure(page):
    ink = cv2.adaptiveThreshold(page, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                cv2.THRESH_BINARY_INV, 31, 17)
    rules = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((35, 1), np.uint8))
    report = []
    for seed, old, expected in zip(SEEDS, OLD_CUTS, BASELINE):
        ys, xs = np.where(rules[:BOTTOM, seed - 8:seed + 9] != 0)
        xs += seed - 8
        points = []
        for y in range(0, 1500, 100):
            band = (ys >= y) & (ys < y + 100)
            if band.sum() > 20:
                points.append((np.median(ys[band]), np.median(xs[band])))
        if len(points) < 6 or points[-1][0] - points[0][0] < 750:
            raise ValueError(f"insufficient rule evidence near preview x={seed}")
        y, x = np.array(points).T
        slope, offset = np.polyfit(y, x, 1)
        top, bottom = (round(offset + slope * edge) for edge in (TOP, BOTTOM))
        if max(abs(top - expected[0]), abs(bottom - expected[1])) > TOLERANCE:
            raise ValueError(f"rule near x={seed} differs from Burton baseline: {(top, bottom)}")
        report.append({"old_x": old, "top_x": top, "bottom_x": bottom,
                       "support_bands": len(points)})
    return report


def refine_cuts(page, rules, source_size):
    """Compare straight cuts against a text-ink proxy on the diagnostic preview."""
    ink = cv2.adaptiveThreshold(page, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY_INV, 31, 17)
    vertical = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((35, 1), np.uint8))
    rows = np.arange(page.shape[0])
    for rule in rules:
        x = np.linspace(rule["top_x"], rule["bottom_x"], BOTTOM - TOP + 1)
        center = np.interp(rows, np.arange(TOP, BOTTOM + 1), x)
        near_rule = np.abs(np.arange(page.shape[1])[None, :] - center[:, None]) <= 6
        ink[near_rule & (vertical != 0)] = 0
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    left, top, width, height, area = stats[1:].T
    glyphs = (area >= 5) & (height >= 3) & (height <= 45) & (width <= 100)
    left, top, right, bottom = left[glyphs], top[glyphs], (left + width)[glyphs], (top + height)[glyphs]

    def crossings(cut):
        return int(((left < cut) & (cut < right)).sum())

    seams = []
    for rule in rules:
        anchor = round((rule["top_x"] + rule["bottom_x"]) / 2)
        candidates = range(anchor - 8, anchor + 9)

        def score(cut):
            near = ((left < cut + 2) & (right > cut - 2)).sum()
            return crossings(cut), int(near), abs(cut - anchor)

        cut = min(candidates, key=score)
        count, near, _ = score(cut)
        bands = []
        for start in range(0, page.shape[0], 200):
            active = (top < start + 200) & (bottom > start)
            before = right[active & (right <= cut) & (right >= cut - 40)]
            after = left[active & (left >= cut) & (left <= cut + 40)]
            bands.append({"top_y": start, "left_text_end_x": int(before.max()) if before.size else None,
                          "right_text_start_x": int(after.min()) if after.size else None,
                          "crossings": int((active & (left < cut) & (cut < right)).sum())})
        seams.append({"cut_x": cut, "old_x": rule["old_x"], "old_crossings": crossings(rule["old_x"]),
                      "new_crossings": count, "near_ink": near, "needs_review": near > 0, "bands": bands})
    w, h = source_size
    preview_w = page.shape[1]
    edges = [0, *(round(seam["cut_x"] * w / preview_w) for seam in seams), w]
    return {"source_size": source_size, "source_boxes": [(a, 0, b, h) for a, b in zip(edges, edges[1:])],
            "seams": seams, "needs_review": any(seam["needs_review"] for seam in seams),
            "global_rotation_applied": False}


def save_overlay(page, rules, path, crop_check=None):
    preview = Image.fromarray(page).convert("RGB")
    draw = ImageDraw.Draw(preview)
    for rule in rules:
        for y in range(TOP, BOTTOM, 20):
            draw.line((rule["old_x"], y, rule["old_x"], y + 10), fill="#c1232c", width=2)
        draw.line((rule["top_x"], TOP, rule["bottom_x"], BOTTOM), fill="#008047", width=3)
    if crop_check:
        for seam in crop_check["seams"]:
            x = seam["cut_x"]
            for y in range(0, PREVIEW_SIZE[1], 30):
                draw.line((x, y, x, y + 12), fill="#2146d0", width=2)
    frame = Image.new("RGB", (PREVIEW_SIZE[0], PREVIEW_SIZE[1] + 76), "#eef4f4")
    frame.paste(preview, (0, 76))
    heading = ImageDraw.Draw(frame)
    heading.text((18, 11), "Burton page 3 | Measured column rules", fill="#12303a", font_size=22)
    legend = "Green: printed rule     Red: old cut"
    if crop_check:
        legend += "     Blue: candidate cut (see report for review flags)"
    heading.text((18, 45), legend, fill="#12303a", font_size=17)
    frame.save(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Full-page raster of Burton PDF page 3")
    parser.add_argument("--overlay", type=Path, help="Optional output PNG")
    parser.add_argument("--crops-dir", type=Path, help="New directory for five unresized candidate crops and report")
    args = parser.parse_args()
    try:
        if args.overlay is not None and args.overlay.resolve() == args.image.resolve():
            raise ValueError("overlay must not overwrite the source image")
        image = cv2.imdecode(np.frombuffer(args.image.read_bytes(), dtype=np.uint8),
                             cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError("could not decode the page raster")
        page = cv2.resize(image, PREVIEW_SIZE, interpolation=cv2.INTER_AREA)
        rules = measure(page)
        report = {"preview_size": PREVIEW_SIZE, "top_y": TOP, "bottom_y": BOTTOM,
                  "tolerance_px": TOLERANCE, "rules": rules}
        crop_check = None
        if args.crops_dir is not None:
            with Image.open(args.image) as original:
                if original.size != image.shape[::-1]:
                    raise ValueError("geometry preview and source orientation differ")
                crop_check = refine_cuts(page, rules, original.size)
                report["crop_check"] = crop_check
                args.crops_dir.mkdir()
                for i, box in enumerate(crop_check["source_boxes"], 1):
                    original.crop(box).save(args.crops_dir / f"column-{i:02d}.png")
            (args.crops_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        if args.overlay is not None:
            save_overlay(page, rules, args.overlay, crop_check)
    except (OSError, ValueError, cv2.error) as exc:
        print(f"Burton geometry check failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
