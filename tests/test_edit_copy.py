import unittest

from edit_copy import EditError, change, parse_request


class EditCopyTests(unittest.TestCase):
    def test_mark_identifies_one_exact_visible_label(self):
        source = "<button><span>To Do</span></button>"
        self.assertEqual(parse_request('Change this to “Pending”', ["To Do", "0"], source), ("To Do", "Pending"))
        self.assertEqual(change(source, "To Do", "Pending"), "<button><span>Pending</span></button>")

    def test_explicit_label_preserves_whitespace_and_escapes_html(self):
        source = "<span>\n  To Do </span>\n"
        old, new = parse_request('Change “To Do” to “A & <B>”', [], source)
        self.assertEqual(change(source, old, new), "<span>\n  A &amp; &lt;B&gt; </span>\n")

    def test_ambiguous_and_script_copy_are_rejected(self):
        for source in ("<span>To Do</span><b>To Do</b>", "<script>To Do</script>", "<span>To Do <b>more</b></span>"):
            with self.subTest(source=source), self.assertRaises(EditError):
                change(source, "To Do", "Pending")

    def test_mark_without_unique_label_is_rejected(self):
        source = "<span>To Do</span><span>All</span>"
        for marks in ([], ["To Do", "All"]):
            with self.subTest(marks=marks), self.assertRaises(EditError):
                parse_request('Change this to “Pending”', marks, source)


if __name__ == "__main__":
    unittest.main()
