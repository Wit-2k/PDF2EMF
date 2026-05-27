import unittest

from pdf2emf.converter import parse_page_range


class ParsePageRangeTests(unittest.TestCase):
    def test_blank_means_all_pages(self):
        self.assertEqual(parse_page_range("", 3), [1, 2, 3])

    def test_mixed_pages_and_ranges(self):
        self.assertEqual(parse_page_range("1,3-5,5", 8), [1, 3, 4, 5])

    def test_open_ranges(self):
        self.assertEqual(parse_page_range("-2,4-", 5), [1, 2, 4, 5])

    def test_out_of_range_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_page_range("1,6", 5)

    def test_reversed_range_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_page_range("4-2", 5)


if __name__ == "__main__":
    unittest.main()
