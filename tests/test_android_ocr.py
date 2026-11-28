import unittest

from faction_tracker.android_ocr import (
    AndroidOCRUnavailable,
    format_score,
    ocr_image_android,
    parse_int_input,
)


class AndroidOcrHelperTests(unittest.TestCase):
    def test_parse_int_input(self):
        self.assertEqual(parse_int_input("180,000,000"), 180_000_000)
        self.assertEqual(parse_int_input(" 1 800 000 "), 1_800_000)
        self.assertIsNone(parse_int_input(""))
        self.assertIsNone(parse_int_input("not a number"))

    def test_format_score(self):
        self.assertEqual(format_score(1_800_000), "1,800,000")
        self.assertEqual(format_score(None), "")

    def test_desktop_ocr_call_fails_cleanly(self):
        with self.assertRaises(AndroidOCRUnavailable):
            ocr_image_android("missing.png")


if __name__ == "__main__":
    unittest.main()
