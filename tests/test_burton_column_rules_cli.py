import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

from PIL import Image, ImageDraw


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/debug/verify_burton_column_rules.py"


class BurtonRuleCliTest(TestCase):
    def test_exports_measured_rules_and_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            page, overlay = (Path(tmp) / name for name in ("page.png", "overlay.png"))
            image = Image.new("L", (1168, 1600), 255)
            draw = ImageDraw.Draw(image)
            for x in (270, 489, 706, 925):
                draw.line((x, 8, x, 1540), fill=0, width=2)
            image.save(page)
            result = subprocess.run([sys.executable, str(SCRIPT), str(page),
                                     "--overlay", str(overlay)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(len(report["rules"]), 4)
            self.assertLessEqual(abs(report["rules"][-1]["top_x"] - 925), 1)
            self.assertTrue(overlay.is_file())

    def test_refined_crops_avoid_old_cut_through_ink(self):
        with tempfile.TemporaryDirectory() as tmp:
            page, out = Path(tmp) / "page.png", Path(tmp) / "crops"
            image = Image.new("L", (1168, 1600), 255)
            draw = ImageDraw.Draw(image)
            for x in (270, 489, 706, 925):
                draw.line((x, 8, x, 1540), fill=0, width=2)
            for y in range(30, 1540, 24):
                for x in (274, 469, 668, 869):
                    draw.rectangle((x - 3, y, x + 3, y + 8), fill=0)
            image.save(page)
            result = subprocess.run([sys.executable, str(SCRIPT), str(page),
                                     "--crops-dir", str(out)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)["crop_check"]
            self.assertTrue(all(r["old_crossings"] > 0 for r in report["seams"]))
            self.assertTrue(all(r["new_crossings"] == 0 for r in report["seams"]))
            self.assertEqual(len(list(out.glob("column-*.png"))), 5)
            self.assertEqual(sum(b[2] - b[0] for b in report["source_boxes"]), 1168)

    def test_blank_page_fails_without_claiming_a_fit(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "blank.png"
            Image.new("L", (1168, 1600), 255).save(page)
            result = subprocess.run([sys.executable, str(SCRIPT), str(page)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("insufficient rule evidence", result.stderr)
