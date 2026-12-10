import unittest

from robot import selected_elements


class RobotSelectionTest(unittest.TestCase):
    def test_dense_selection_uses_its_own_table(self):
        # The descriptor's offset addresses the dense records, not the sparse
        # group list. A second word in the dense record is the second block.
        self.assertEqual(
            list(selected_elements((2, 2, 2, 63), [-3, -1, -1073741825],
                                   [7, 27, 3], [-17, -1048577, -5], 10)),
            [63],
        )

    def test_sparse_selection_uses_explicit_groups(self):
        self.assertEqual(
            list(selected_elements((4, 2, 2, 848), [-3], [7, 3, 27],
                                   [-17, -5, -32769], 10)),
            [67, 848],
        )

    def test_bad_selections_fail_instead_of_importing_other_bars(self):
        for descriptor in ((9, 1, 1, 0), (2, 2, 1, 0), (4, 0, 1, 0), (4, 1, 2, 0)):
            with self.subTest(descriptor=descriptor):
                with self.assertRaisesRegex(ValueError, "Lista de elementos inválida"):
                    list(selected_elements(descriptor, [-3], [1], [-3, -4], 10))
