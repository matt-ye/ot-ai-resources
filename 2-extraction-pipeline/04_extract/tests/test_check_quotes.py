"""Tests for check_quotes.py. Run: python -m unittest discover -s tests (from 04_extract).

All text here is made up. No paper is quoted.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import check_quotes as cq  # noqa: E402

# A made-up paper, with the kinds of mess PDF-to-text tools leave behind:
# a sentence broken over two lines, an en dash, a ligature, curly quotes, a table row.
SOURCE = (
    "A total of 40 participants were randomized: 20 to the task group\n"
    "and 20 to the control group.\n"
    "Scores ranged 10–50 points. The ﬁnal sample was “complete”.\n"
    "Table 2\n"
    "Group | Baseline | Week 4\n"
    "Task | 30.1 (5.2) | 38.4 (6.0)\n"
)


def doc(**obj):
    return {"pmid": "1", "arms": [{"n_randomized": obj}]}


class NormalizeTests(unittest.TestCase):
    def test_layout_differences_are_ignored(self):
        self.assertEqual(cq.normalize("Task  group\nand"), cq.normalize("task group and"))
        self.assertEqual(cq.normalize("10–50"), "10-50")
        self.assertEqual(cq.normalize("ﬁnal"), "final")
        self.assertEqual(cq.normalize("１２"), "12")

    def test_superscript_is_not_folded(self):
        self.assertNotEqual(cq.normalize("10\u00b3"), cq.normalize("103"))

    def test_zero_width_characters_are_dropped(self):
        self.assertEqual(cq.normalize("task\u200bgroup"), "taskgroup")

    def test_content_differences_are_kept(self):
        self.assertNotEqual(cq.normalize("20 to the task group"), cq.normalize("21 to the task group"))


class CheckTests(unittest.TestCase):
    def test_verbatim_quote_passes(self):
        errors, reminders = cq.check(doc(value="20", quote="20 to the task group", location="Results"), SOURCE)
        self.assertEqual((errors, reminders), ([], []))

    def test_quote_across_a_line_break_passes(self):
        errors, _ = cq.check(doc(value="20", quote="20 to the task group and 20 to the control group", location=""), SOURCE)
        self.assertEqual(errors, [])

    def test_dash_ligature_and_curly_quotes_pass(self):
        errors, _ = cq.check(doc(value="10", quote='ranged 10-50 points. The final sample was "complete"', location=""), SOURCE)
        self.assertEqual(errors, [])

    def test_table_row_passes(self):
        errors, reminders = cq.check(doc(mean="38.4", dispersion="6.0", dispersion_type="SD",
                                         quote="Task | 30.1 (5.2) | 38.4 (6.0)", location="Table 2"), SOURCE)
        self.assertEqual((errors, reminders), ([], []))

    def test_made_up_quote_fails(self):
        errors, _ = cq.check(doc(value="25", quote="25 to the task group", location=""), SOURCE)
        self.assertEqual(len(errors), 1)
        self.assertIn("n_randomized", errors[0])

    def test_quote_with_ellipsis_fails_with_hint(self):
        errors, _ = cq.check(doc(value="40", quote="A total of 40 participants ... control group.", location=""), SOURCE)
        self.assertEqual(len(errors), 1)
        self.assertIn("省略號", errors[0])

    def test_number_without_quote_fails(self):
        errors, _ = cq.check(doc(value="20", quote="", location=""), SOURCE)
        self.assertEqual(len(errors), 1)
        self.assertIn("沒有引句", errors[0])

    def test_unclear_without_quote_passes(self):
        errors, reminders = cq.check(doc(value="Unclear", quote="", location=""), SOURCE)
        self.assertEqual((errors, reminders), ([], []))

    def test_real_quote_but_number_not_in_it_is_a_reminder(self):
        errors, reminders = cq.check(doc(value="22", quote="20 to the task group", location=""), SOURCE)
        self.assertEqual(errors, [])
        self.assertEqual(len(reminders), 1)
        self.assertIn("22", reminders[0])

    def test_document_without_any_quote_key_fails(self):
        for d in ([], {"arms": [{"n_randomized": {"value": "20"}}]}):
            errors, _ = cq.check(d, SOURCE)
            self.assertEqual(len(errors), 1)

    def test_number_stored_as_int_still_needs_a_quote(self):
        errors, _ = cq.check(doc(value=20, quote="", location=""), SOURCE)
        self.assertEqual(len(errors), 1)

    def test_label_with_a_digit_is_not_a_number(self):
        errors, reminders = cq.check(doc(mean="Unclear", dispersion="Unclear", dispersion_type="95% CI",
                                         timepoint="week 4", quote="", location=""), SOURCE)
        self.assertEqual((errors, reminders), ([], []))

    def test_number_must_match_as_a_whole(self):
        self.assertFalse(cq.number_in("2.5", "mean was 12.5"))
        self.assertFalse(cq.number_in("1", "mean was 12.5"))
        self.assertFalse(cq.number_in("12", "mean was 12.5"))
        self.assertTrue(cq.number_in("12.5", "mean was 12.5."))
        self.assertTrue(cq.number_in("50", "ranged 10-50 points"))

    def test_lost_minus_sign_is_noticed(self):
        self.assertFalse(cq.number_in("3.2", "change of -3.2 points"))
        self.assertTrue(cq.number_in("-3.2", "change of -3.2 points"))

    def test_every_quote_in_the_document_is_checked(self):
        d = {"arms": [{"a": {"value": "20", "quote": "20 to the task group", "location": ""},
                       "b": {"value": "99", "quote": "99 dropped out", "location": ""}},
                      {"a": {"value": "7", "quote": "seven were lost", "location": ""}}]}
        errors, _ = cq.check(d, SOURCE)
        self.assertEqual(len(errors), 2)


class MainTests(unittest.TestCase):
    def run_main(self, docs, sources):
        with tempfile.TemporaryDirectory() as tmp:
            jdir, tdir = os.path.join(tmp, "json"), os.path.join(tmp, "text")
            os.mkdir(jdir)
            os.mkdir(tdir)
            for name, d in docs.items():
                with open(os.path.join(jdir, name), "w", encoding="utf-8") as f:
                    json.dump(d, f)
            for name, text in sources.items():
                with open(os.path.join(tdir, name), "w", encoding="utf-8") as f:
                    f.write(text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cq.main(["check_quotes.py", jdir, tdir])
            return code, out.getvalue()

    def test_all_good_returns_zero(self):
        good = doc(value="20", quote="20 to the task group", location="")
        code, out = self.run_main({"1.json": good, "2.json": good}, {"1.txt": SOURCE, "PMID_2.txt": SOURCE})
        self.assertEqual(code, 0)
        self.assertIn("不合格 0 檔", out)

    def test_bad_quote_returns_one(self):
        code, out = self.run_main({"1.json": doc(value="25", quote="25 to the task group", location="")}, {"1.txt": SOURCE})
        self.assertEqual(code, 1)
        self.assertIn("[不合格]", out)

    def test_empty_folder_is_not_a_pass(self):
        code, out = self.run_main({}, {"1.txt": SOURCE})
        self.assertEqual(code, 1)

    def test_empty_source_is_reported(self):
        code, out = self.run_main({"1.json": doc(value="20", quote="20 to the task group", location="")}, {"1.txt": " \n"})
        self.assertEqual(code, 1)
        self.assertIn("空的", out)

    def test_bom_json_is_read_and_utf16_source_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "1.json"), "w", encoding="utf-8-sig") as f:
                json.dump(doc(value="20", quote="20 to the task group", location=""), f)
            with open(os.path.join(tmp, "1.txt"), "w", encoding="utf-16") as f:
                f.write(SOURCE)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cq.main(["check_quotes.py", tmp, tmp])
            self.assertEqual(code, 1)
            self.assertIn("UTF-8", out.getvalue())
            with open(os.path.join(tmp, "1.txt"), "w", encoding="utf-8") as f:
                f.write(SOURCE)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cq.main(["check_quotes.py", tmp, tmp]), 0)

    def test_missing_source_counts_as_bad(self):
        code, out = self.run_main({"9.json": doc(value="Unclear", quote="", location="")}, {"1.txt": SOURCE})
        self.assertEqual(code, 1)
        self.assertIn("[缺原文]", out)


if __name__ == "__main__":
    unittest.main()
