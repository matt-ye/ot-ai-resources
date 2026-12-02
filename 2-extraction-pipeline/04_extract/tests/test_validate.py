"""Tests for validate_extraction.py. Run: python -m unittest discover -s tests (from 04_extract)."""
import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import validate_extraction as ve  # noqa: E402

with open(os.path.join(HERE, "..", "extraction_schema.json"), encoding="utf-8") as f:
    SCHEMA = json.load(f)


def count(v="10"):
    return {"value": v, "quote": "", "location": ""}


def score(m="1", d="2", t="SD"):
    return {"mean": m, "dispersion": d, "dispersion_type": t, "quote": "", "location": ""}


GOOD = {"pmid": "123", "design": "parallel", "notes": "",
        "arms": [{"arm_name": "A", "intervention_summary": "x", "n_randomized": count(),
                  "n_analyzed": count("Unclear"), "fma_ue_pre": score(), "fma_ue_post": score(),
                  "fma_ue_change": score("Unclear", "Unclear", "Unclear"), "timepoint": "week 4"}]}


class ValidateTests(unittest.TestCase):
    def test_good_document(self):
        self.assertEqual(ve.validate(GOOD, SCHEMA, SCHEMA), [])

    def test_missing_field(self):
        bad = copy.deepcopy(GOOD)
        del bad["arms"][0]["fma_ue_pre"]
        self.assertTrue(any("fma_ue_pre" in e for e in ve.validate(bad, SCHEMA, SCHEMA)))

    def test_bad_dispersion_type(self):
        bad = copy.deepcopy(GOOD)
        bad["arms"][0]["fma_ue_post"]["dispersion_type"] = "standard error"
        self.assertTrue(ve.validate(bad, SCHEMA, SCHEMA))

    def test_number_instead_of_string(self):
        bad = copy.deepcopy(GOOD)
        bad["arms"][0]["n_randomized"]["value"] = 10
        self.assertTrue(ve.validate(bad, SCHEMA, SCHEMA))

    def test_empty_arms(self):
        bad = copy.deepcopy(GOOD)
        bad["arms"] = []
        self.assertTrue(ve.validate(bad, SCHEMA, SCHEMA))


class TypeTests(unittest.TestCase):
    """Types the teaching schema does not use, but a reader's own schema may."""

    def ok(self, node, t):
        return ve.validate(node, {"type": t}, {}) == []

    def test_number(self):
        self.assertTrue(self.ok(1.5, "number"))
        self.assertTrue(self.ok(3, "number"))
        self.assertFalse(self.ok("3", "number"))

    def test_integer(self):
        self.assertTrue(self.ok(3, "integer"))
        self.assertTrue(self.ok(3.0, "integer"))
        self.assertFalse(self.ok(3.5, "integer"))

    def test_boolean_is_not_a_number(self):
        self.assertTrue(self.ok(True, "boolean"))
        self.assertFalse(self.ok(True, "number"))
        self.assertFalse(self.ok(False, "integer"))
        self.assertFalse(self.ok(1, "boolean"))

    def test_null(self):
        self.assertTrue(self.ok(None, "null"))
        self.assertFalse(self.ok("", "null"))

    def test_list_of_types(self):
        self.assertTrue(self.ok(None, ["string", "null"]))
        self.assertTrue(self.ok("x", ["string", "null"]))
        self.assertFalse(self.ok(1, ["string", "null"]))

    def test_unknown_type_is_reported_not_crashed(self):
        errs = ve.validate("x", {"type": "date"}, {})
        self.assertEqual(len(errs), 1)
        self.assertIn("date", errs[0])

    def test_nested_number_field(self):
        schema = {"type": "object", "required": ["n", "blinded"],
                  "properties": {"n": {"type": "integer"}, "blinded": {"type": "boolean"}}}
        self.assertEqual(ve.validate({"n": 20, "blinded": False}, schema, schema), [])
        self.assertEqual(len(ve.validate({"n": "20", "blinded": "no"}, schema, schema)), 2)


class MainTests(unittest.TestCase):
    def run_main(self, files):
        import contextlib
        import io
        import tempfile
        schema = os.path.join(HERE, "..", "extraction_schema.json")
        with tempfile.TemporaryDirectory() as tmp:
            for name, (enc, d) in files.items():
                with open(os.path.join(tmp, name), "w", encoding=enc) as f:
                    json.dump(d, f)
            with contextlib.redirect_stdout(io.StringIO()):
                return ve.main(["validate_extraction.py", schema, tmp])

    def test_file_with_bom_is_read(self):
        self.assertEqual(self.run_main({"1.json": ("utf-8-sig", GOOD)}), 0)

    def test_empty_folder_is_not_a_pass(self):
        self.assertEqual(self.run_main({}), 1)


if __name__ == "__main__":
    unittest.main()
