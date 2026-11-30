from unittest import TestCase

from PIL import Image


class OrderedCropsTest(TestCase):
    def test_uses_declared_order_and_original_pixels(self):
        from app.services.broadsheet_crops import iter_crops, parse_layout

        image = Image.new("RGB", (120, 60), "red")
        image.paste("blue", (60, 0, 120, 60))
        layout = parse_layout({
            "regions": [
                {"id": "left", "kind": "column", "box": [0, 0, 500, 1000]},
                {"id": "right", "kind": "column", "box": [500, 0, 1000, 1000]},
            ],
            "reading_order": ["right", "left"],
        })
        crops = list(iter_crops(image, layout))
        self.assertEqual([c.region_id for c in crops], ["right", "left"])
        self.assertEqual(crops[0].box, (60, 0, 120, 60))
        self.assertEqual(crops[0].image.size, (60, 60))
        self.assertEqual(crops[0].image.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(crops[1].image.getpixel((0, 0)), (255, 0, 0))

    def test_tiles_tall_columns_with_overlap_and_no_short_tail(self):
        from app.services.broadsheet_crops import iter_crops, parse_layout

        image = Image.new("L", (5, 13))
        image.putpixel((0, 12), 255)
        layout = parse_layout({"regions": [
            {"id": "c001", "kind": "column", "box": [0, 0, 1000, 1000]},
        ], "reading_order": ["c001"]})
        crops = list(iter_crops(image, layout, max_height=6, overlap=2))
        self.assertEqual([c.tile_index for c in crops], [1, 2, 3])
        self.assertEqual([c.box for c in crops], [(0, 0, 5, 6), (0, 4, 5, 10), (0, 8, 5, 13)])
        self.assertEqual(crops[-1].image.getpixel((0, 4)), 255)

    def test_rejects_impossible_tile_settings(self):
        from app.services.broadsheet_crops import iter_crops

        for height, overlap in [(0, 0), (5, 5), (5, -1), (None, 1)]:
            with self.subTest(height=height, overlap=overlap), self.assertRaises(ValueError):
                list(iter_crops(Image.new("L", (2, 2)), (), max_height=height, overlap=overlap))

    def test_rejects_invalid_layout_geometry_or_order(self):
        from app.services.broadsheet_crops import parse_layout

        row = {"id": "c001", "kind": "column", "box": [0, 0, 1000, 1000]}
        for regions, order in [([row, row], ["c001"]), ([row], []),
                               ([row], ["wrong"]), ([row], ["c001", "c001"]),
                               ([dict(row, box=[0, 0, 1001, 1000])], ["c001"]),
                               ([dict(row, box=[0, 0, 0, 1000])], ["c001"]),
                               ([dict(row, box=[False, 0, 1000, 1000])], ["c001"])]:
            with self.subTest(regions=regions, order=order), self.assertRaises(ValueError):
                parse_layout({"regions": regions, "reading_order": order})

    def test_fractional_edges_round_outward(self):
        from app.services.broadsheet_crops import pixel_box

        self.assertEqual(pixel_box((200, 300, 800, 700), (11, 13)), (2, 3, 9, 10))

    def test_overlay_draws_scaled_boundary_without_mutating_source(self):
        from app.services.broadsheet_crops import Region, render_overlay

        page = Image.new("RGB", (200, 100), "white")
        preview = render_overlay(page, (Region("c001", "column", (500, 300, 900, 900)),), 100)
        self.assertEqual(preview.size, (100, 50))
        self.assertNotEqual(preview.getpixel((50, 30)), (255, 255, 255))
        self.assertEqual(page.getpixel((100, 60)), (255, 255, 255))
