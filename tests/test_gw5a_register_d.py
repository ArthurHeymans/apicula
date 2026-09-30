import unittest
from pathlib import Path
from unittest.mock import Mock

from apycula import chipdb
from apycula.gowin_pack import GW5A_25A, AttrVal, ChipDB, PipDesc, UsedSlices


class RegisterDataRouteTest(unittest.TestCase):
    def setUp(self):
        self.device = GW5A_25A.__new__(GW5A_25A)
        self.device.device_name = 'GW5A-25A'
        self.device.used_slices = UsedSlices()
        self.device.chipdb = Mock()

    def test_each_lane_sets_its_own_sd_attribute(self):
        pips = [PipDesc(10, 20, f'SEL{i}', f'XD{i}') for i in range(8)]
        self.assertEqual(self.device.get_all_pips_fuses(iter(pips)), [])
        self.device.chipdb.get_tiledata.assert_not_called()
        slices = dict(self.device.used_slices.enumerate())
        for i in range(4):
            has_a, has_b, attrs = slices[(10, 20, i)]
            self.assertTrue(has_a)
            self.assertTrue(has_b)
            self.assertEqual([(a.attr, a.val) for a in attrs],
                             [('REG0_SD', '0'), ('REG1_SD', '0')])

    def test_single_lane_does_not_mark_its_neighbor_used(self):
        self.device.get_all_pips_fuses(iter([PipDesc(1, 2, 'SEL3', 'XD3')]))
        entry = dict(self.device.used_slices.enumerate())[(1, 2, 1)]
        self.assertEqual(entry[:2], (False, True))

    def test_rejects_unimplemented_and_crossed_routes(self):
        for src, dest in [('D2', 'XD2'), ('SEL2', 'XD3'), ('SEL8', 'XD8'), ('SEL0', 'XD0junk')]:
            with self.subTest(src=src, dest=dest):
                with self.assertRaisesRegex(ValueError, 'Unsupported register data route'):
                    self.device.get_all_pips_fuses(iter([PipDesc(1, 2, src, dest)]))

    def test_other_families_are_not_silently_enabled(self):
        self.device.device_name = 'GW5AST-138C'
        with self.assertRaises(ValueError):
            self.device.get_all_pips_fuses(iter([PipDesc(1, 2, 'SEL0', 'XD0')]))


class RegisterDataFuseTest(unittest.TestCase):
    def test_cached_database_selects_exactly_one_bit_per_lane(self):
        db = ChipDB.__new__(ChipDB)
        path = Path(__file__).resolve().parents[1] / 'apycula/GW5A-25A.msgpack.xz'
        db.db = chipdb.load_chipdb(path)
        # Independently decoded source-select bits for CLS0..3 at R2C11.
        columns = [27, 59, 88, 113]
        for lane in range(8):
            with self.subTest(lane=lane):
                attrs = set()
                db.get_slice_attr_val(AttrVal(f'REG{lane % 2}_SD', '0'), attrs)
                paired = db.get_slice_fuses(10, 1, lane // 2, set())
                routed = db.get_slice_fuses(10, 1, lane // 2, attrs)
                self.assertEqual(routed - paired, {(10 + lane % 2, columns[lane // 2])})
                self.assertEqual(paired - routed, set())


if __name__ == '__main__':
    unittest.main()
