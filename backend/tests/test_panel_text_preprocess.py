import unittest
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np

from fetal_ai.focus_preprocess import remove_margin_text


class PanelTextPreprocessTests(unittest.TestCase):
    def test_removes_margin_text_pixels_without_changing_geometry(self):
        image = np.full((50, 60), 20, dtype=np.uint8)
        image[10:14, 10:22] = 240
        tsv = (
            'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
            '5\t1\t1\t1\t1\t1\t40\t40\t48\t16\t90\tAxis\n'
        ).encode()
        response = SimpleNamespace(stdout=tsv)
        with patch('fetal_ai.focus_preprocess.subprocess.run', return_value=response):
            cleaned, info = remove_margin_text(image)
        self.assertEqual(cleaned.shape, image.shape)
        self.assertEqual(cleaned.dtype, image.dtype)
        self.assertEqual(int(cleaned[10:14, 10:22].max()), 20)
        self.assertEqual(info['removed_pixels'], 48)

    def test_does_not_erase_ocr_box_over_bright_scan_tissue(self):
        image = np.full((50, 60), 180, dtype=np.uint8)
        image[10:14, 10:22] = 240
        tsv = (
            'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
            '5\t1\t1\t1\t1\t1\t40\t40\t48\t16\t90\tAxis\n'
        ).encode()
        response = SimpleNamespace(stdout=tsv)
        with patch('fetal_ai.focus_preprocess.subprocess.run', return_value=response):
            cleaned, info = remove_margin_text(image)
        np.testing.assert_array_equal(cleaned, image)
        self.assertEqual(info['removed_pixels'], 0)

    def test_low_confidence_header_is_removed_only_from_dark_margin(self):
        image = np.full((50, 60), 18, dtype=np.uint8)
        image[10, 12:18] = 240
        image[11:14, 14] = 240
        tsv = (
            'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
            '5\t1\t1\t1\t1\t1\t40\t40\t48\t16\t7\tMethod\n'
        ).encode()
        with patch('fetal_ai.focus_preprocess.subprocess.run', return_value=SimpleNamespace(stdout=tsv)):
            cleaned, info = remove_margin_text(image)
        self.assertEqual(cleaned.shape, image.shape)
        self.assertTrue(np.all(cleaned[9:15, 9:23][image[9:15, 9:23] > 72] == 18))
        np.testing.assert_array_equal(cleaned[30:34, 30:40], image[30:34, 30:40])
        self.assertGreater(info['removed_pixels'], 0)

    def test_low_confidence_ocr_does_not_erase_broad_bright_content(self):
        image = np.full((50, 60), 18, dtype=np.uint8)
        image[10:14, 10:22] = 240
        tsv = (
            'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
            '5\t1\t1\t1\t1\t1\t40\t40\t48\t16\t7\tMethod\n'
        ).encode()
        with patch('fetal_ai.focus_preprocess.subprocess.run', return_value=SimpleNamespace(stdout=tsv)):
            cleaned, _ = remove_margin_text(image)
        np.testing.assert_array_equal(cleaned, image)


if __name__ == '__main__':
    unittest.main()
