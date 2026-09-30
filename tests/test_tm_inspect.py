"""Synthetic format tests; no vendor files, software or calibrated delays needed."""

import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from apycula import tm_inspect as tm


def fixture():
    data = bytearray(tm.COMMON_OFFSET)
    offsets = {}

    def put(fmt, value):
        offset = len(data)
        data.extend(struct.pack("<" + fmt, value))
        return offset

    def indices(values):
        for value in values:
            put("h", value)

    def vector(values, name):
        offsets[name + "_length"] = put("h", len(values))
        offsets[name] = len(data)
        for value in values:
            put("f", value)

    data.extend(b"syntheticheader")
    offsets["start_marker"] = put("I", 55)
    put("H", 13)
    put("H", 2)
    offsets["width"] = put("H", 4)
    offsets["core"] = put("I", 2)
    offsets["model_indices"] = len(data)
    indices([-1, -1, 0, -1, -1, -1, 1, -1, -1, -1, -1, -1, -1])
    put("H", 34)
    offsets["variable_count"] = put("H", 2)
    variable_map = [-1] * 34
    variable_map[0], variable_map[24] = 0, 1
    offsets["variable_indices"] = len(data)
    indices(variable_map)
    vector([-.05] * 12, "hold_or_setup")
    vector([i / 10 for i in range(1, 13)], "clock_q")
    put("H", 1)
    put("H", 1)
    indices([0])
    vector([.001] * 12, "fanout")
    put("H", 2)
    put("H", 1)
    indices([0, -1])
    indices([11, 22, 33])
    offsets["end_marker"] = put("I", 55)
    offsets["end"] = len(data)
    data.extend(b"uninterpreted primitive-edge appendix")
    return data, offsets


class TimingInspectorTest(unittest.TestCase):
    def test_structural_decode_and_boundaries(self):
        data, offsets = fixture()
        result = tm.inspect_common(data)
        self.assertEqual(result.offset, tm.COMMON_OFFSET)
        self.assertEqual(result.end_offset, offsets["end"])
        self.assertGreater(result.file_size, result.end_offset)
        self.assertEqual(len(result.models), 2)
        self.assertEqual(result.values_per_core, 4)
        self.assertEqual(result.last_core_type, 2)

    def test_sparse_enum_is_absence_not_zero(self):
        result = tm.inspect_common(fixture()[0])
        self.assertIsNone(result.model(9))
        self.assertIsNone(result.model(-1))
        self.assertIsNone(result.model(999))
        self.assertIsNone(result.model(2).variable(20))
        self.assertNotIn("LSR_SEL_CLKSetPos_SYN", result.dff_records())

    def test_little_endian_payload_offsets_and_raw_groups(self):
        data, offsets = fixture()
        result = tm.inspect_common(data)
        vector = result.model(2).variable(24)
        self.assertEqual(vector.offset, offsets["clock_q"])
        for index, actual in enumerate(vector.group(1, 4)):
            self.assertAlmostEqual(actual, [.5, .6, .7, .8][index], places=6)
        self.assertEqual(struct.unpack_from("<f", data, vector.offset)[0], vector.values[0])
        # The inspector must not silently apply the observed vendor multiplier.
        self.assertAlmostEqual(result.dff_records()["CLK_QPos"]["raw_groups"][1][0], .5)

    def test_negative_constraints_preserved(self):
        result = tm.inspect_common(fixture()[0])
        self.assertTrue(all(v < 0 for v in result.model(2).variable(0).values))

    def test_fanout_rows_are_integers(self):
        fanout = tm.inspect_common(fixture()[0]).model(6).fanout
        self.assertEqual(fanout.rows, ((11, 22, 33),))
        self.assertEqual(fanout.enum_to_index, (0, -1))

    def test_invalid_or_missing_group_rejected(self):
        vector = tm.FloatVector(0, (1., 2., 3., 4.))
        for core, width in [(-1, 4), (0, 0), (1, 4)]:
            with self.subTest(core=core, width=width), self.assertRaises(tm.TimingFormatError):
                vector.group(core, width)

    def test_truncation_at_every_structure(self):
        data, offsets = fixture()
        for end in [0, tm.COMMON_OFFSET, offsets["model_indices"] + 1,
                    offsets["variable_indices"] + 1, offsets["clock_q"] + 3, offsets["end"] - 1]:
            with self.subTest(end=end), self.assertRaises(tm.TimingFormatError):
                tm.inspect_common(data[:end])

    def test_opaque_preamble_is_not_a_signature(self):
        data, _ = fixture()
        data[tm.COMMON_OFFSET:tm.COMMON_OFFSET + tm.COMMON_PREAMBLE_SIZE] = bytes(range(15))
        self.assertEqual(tm.inspect_common(data).preamble_hex, bytes(range(15)).hex())

    def test_wrong_markers(self):
        data, offsets = fixture()
        for offset in [offsets["start_marker"], offsets["end_marker"]]:
            broken = data.copy()
            broken[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(tm.TimingFormatError):
                tm.inspect_common(broken)

    def test_unsupported_dimensions_rejected(self):
        data, offsets = fixture()
        for name, fmt, value in [("width", "H", 8), ("core", "I", 65535)]:
            broken = data.copy()
            struct.pack_into("<" + fmt, broken, offsets[name], value)
            with self.subTest(name=name), self.assertRaises(tm.TimingFormatError):
                tm.inspect_common(broken)

    def test_invalid_enum_indices_rejected(self):
        data, offsets = fixture()
        for key, value in [("model_indices", 2), ("variable_indices", -2), ("variable_indices", 2)]:
            broken = data.copy()
            struct.pack_into("<h", broken, offsets[key], value)
            with self.subTest(key=key, value=value), self.assertRaises(tm.TimingFormatError):
                tm.inspect_common(broken)

    def test_huge_count_truncated_before_allocation(self):
        data, offsets = fixture()
        struct.pack_into("<H", data, offsets["variable_count"], 65535)
        with self.assertRaises(tm.TimingFormatError):
            tm.inspect_common(data)

    def test_nonfinite_and_unknown_vector_dimensions_rejected(self):
        for value in [float("nan"), float("inf"), -float("inf")]:
            data, offsets = fixture()
            struct.pack_into("<f", data, offsets["clock_q"], value)
            with self.subTest(value=value), self.assertRaises(tm.TimingFormatError):
                tm.inspect_common(data)
        data, offsets = fixture()
        struct.pack_into("<h", data, offsets["clock_q_length"], 13)
        with self.assertRaises(tm.TimingFormatError):
            tm.inspect_common(data)

    def test_size_limit(self):
        with patch.object(tm, "MAX_FILE_SIZE", 4), self.assertRaises(tm.TimingFormatError):
            tm.inspect_common(b"12345")

    def test_cli_preserves_input_and_reports_uninterpreted_data(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "synthetic.tm"
            data, offsets = fixture()
            file.write_bytes(data)
            output = io.StringIO()
            with patch("sys.argv", ["tm_inspect", str(file)]), redirect_stdout(output):
                tm.main()
            report = json.loads(output.getvalue())
            self.assertEqual(file.read_bytes(), data)
            self.assertEqual(report["common_end_offset"], offsets["end"])
            self.assertEqual(report["uninterpreted_trailing_bytes"], len(data) - offsets["end"])
            self.assertIn("NOT_APPLIED", report["normalization"])
            self.assertEqual(report["verdict"], "RAW_SOURCE_INSPECTION_NOT_TIMING_SIGNOFF")

    def test_cli_invalid_data_is_not_a_success(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "invalid.tm"
            file.write_bytes(b"not a timing file")
            with (
                patch("sys.argv", ["tm_inspect", str(file)]),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                tm.main()
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
