"""Public synthetic controls for private-source event reconstruction."""
import hashlib
import unittest

from tools.bb_enemizer.event_text_delta import apply_event_text_delta


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EventTextDeltaTests(unittest.TestCase):
    def test_copies_reorders_and_edits_without_shipping_original(self):
        original = "first\nsecond\nthird\n"
        expected = "third\nauthored change\nfirst\n"
        actual = apply_event_text_delta(original, digest(original),
                                       ((2, 3), "authored change", (0, 1), (3, 4)),
                                       digest(expected))
        self.assertEqual(actual, expected)

    def test_rejects_changed_source_and_incorrect_output(self):
        for source, source_hash, output_hash, message in (
            ("changed", digest("original"), digest("changed"), "pinned source"),
            ("original", digest("original"), digest("wrong"), "pinned output"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    apply_event_text_delta(source, source_hash, ((0, 1),), output_hash)

    def test_rejects_invalid_references_and_multiline_literals(self):
        for operation in ((-1, 1), (0, 2), (0, 0), (True, 1), (0,),
                          [0, 1], "two\nlines", "carriage\rreturn"):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(ValueError, "line"):
                    apply_event_text_delta("one", digest("one"), (operation,), digest("one"))


if __name__ == "__main__":
    unittest.main()
