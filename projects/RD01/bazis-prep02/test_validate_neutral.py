import copy
import json
from pathlib import Path
import unittest

from validate_neutral import unique_json, validate


class NeutralTest(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads(Path(__file__).with_name("synthetic_export.json").read_text())
        self.first = self.payload["parts"][0]

    def test_baseline(self):
        self.assertEqual(validate(self.payload), {"status": "PASS", "parts": 2, "edges": 3, "holes": 3})

    def test_reject_duplicate_id(self):
        self.payload["parts"][1]["id"] = self.first["id"]
        with self.assertRaisesRegex(ValueError, "duplicate ID"):
            validate(self.payload)

    def test_reject_axis_swap_on_edge(self):
        self.first["edges"][0]["length_mm"] = 300
        with self.assertRaisesRegex(ValueError, "length does not match"):
            validate(self.payload)

    def test_reject_duplicate_edge(self):
        self.first["edges"].append(copy.deepcopy(self.first["edges"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate side"):
            validate(self.payload)

    def test_reject_assembly_coordinates(self):
        self.payload["coordinate_system"] = "assembly_xyz"
        with self.assertRaisesRegex(ValueError, "part-local"):
            validate(self.payload)

    def test_reject_hole_perimeter_beyond_panel(self):
        self.first["holes"][0]["x_mm"] = 2
        with self.assertRaisesRegex(ValueError, "hole perimeter"):
            validate(self.payload)

    def test_reject_blind_as_through(self):
        self.first["holes"][1]["depth_mm"] = 18
        with self.assertRaisesRegex(ValueError, "blind depth"):
            validate(self.payload)

    def test_reject_wrong_through_depth(self):
        self.first["holes"][0]["depth_mm"] = 17
        with self.assertRaisesRegex(ValueError, "through depth"):
            validate(self.payload)

    def test_reject_nonfinite_and_boolean(self):
        for v in (float("nan"), True):
            with self.subTest(v=v):
                self.first["holes"][0]["diameter_mm"] = v
                with self.assertRaisesRegex(ValueError, "finite number"):
                    validate(self.payload)

    def test_reject_holes_intersecting_from_opposite_faces(self):
        other = self.first["holes"][1]
        self.first["holes"].append({**other, "face": "TOP", "depth_mm": 11})
        with self.assertRaisesRegex(ValueError, "overlap in material"):
            validate(self.payload)

    def test_allow_opposite_blind_holes_with_remaining_material(self):
        other = self.first["holes"][1]
        self.first["holes"].append({**other, "face": "TOP"})
        self.assertEqual(validate(self.payload)["holes"], 4)

    def test_reject_duplicate_json_member(self):
        with self.assertRaisesRegex(ValueError, "duplicate member"):
            json.loads('{"version":1,"version":2}', object_pairs_hook=unique_json)
