"""Synthetic raw-layout tests. No installed vendor inputs or FPGA access."""

import contextlib
import io
import json
import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apycula import tm_inspect, tm_io_inspect as subject


def fixture(enum_count=13, present_io=False):
    data = bytearray(tm_inspect.COMMON_OFFSET)
    for chunk in range(3):
        for index, (_, descriptor) in enumerate(subject.IO_RECORDS):
            offset = chunk * tm_inspect.LEGACY_CHUNK_SIZE + subject.IO_OFFSET + index * subject.IO_RECORD_SIZE
            struct.pack_into("<Q4f", data, offset, descriptor,
                             -0.125, 0, chunk + index + 0.25, chunk + index + 0.5)
            # Not a load table: leave opaque bytes that would be NaN as floats.
            data[offset + 24:offset + subject.IO_RECORD_SIZE] = b"\xff" * (subject.IO_RECORD_SIZE - 24)
        for index, (_, offset) in enumerate(subject.ODDR_CLOCK_RECORDS):
            struct.pack_into("<4f", data, chunk * tm_inspect.LEGACY_CHUNK_SIZE + offset,
                             chunk + index + 1, chunk + index + 2, chunk + index + 3, chunk + index + 4)
    indices = [-1] * enum_count
    if present_io:
        indices[9] = 0
    common = b"opaque-preamble" + struct.pack("<IHHHI", 55, enum_count, int(present_io), 4, 2)
    common += struct.pack("<" + "h" * enum_count, *indices)
    if present_io:
        common += struct.pack("<HH", 0, 0)  # Present model with no variables.
    return bytes(data) + common + struct.pack("<I", 55) + b"uninterpreted tail"


class LegacyIoInspectionTests(unittest.TestCase):
    def test_all_chunks_offsets_and_order(self):
        timing = subject.inspect_io(fixture())
        self.assertEqual(len(timing.chunks), 3)
        for chunk, records in enumerate(timing.chunks):
            self.assertEqual(tuple(r.name for r in records), tuple(n for n, _ in subject.IO_RECORDS))
            for index, record in enumerate(records):
                expected = chunk * 15552 + 0x3278 + index * 0xf0
                self.assertEqual(record.offset, expected)
                self.assertEqual(record.quartet_offset, expected + 8)
                self.assertEqual(record.raw_ns, (-0.125, 0, chunk + index + 0.25, chunk + index + 0.5))

    def test_no_scaling_or_output_addition(self):
        timing = subject.inspect_io(fixture())
        self.assertEqual(timing.chunks[0][1].raw_ns, (-0.125, 0, 1.25, 1.5))
        report = subject.inspection_dict(timing)
        self.assertIn("NOT_APPLIED", report["normalization"])
        self.assertIsNone(report["electrical_bounds"])
        self.assertEqual(report["verdict"], "RAW_SOURCE_INSPECTION_NOT_TIMING_SIGNOFF")

    def test_absent_common_io_is_none_not_zero(self):
        self.assertEqual(subject.inspect_io(fixture()).common_io_model_indices, (None, None, None))

    def test_present_common_index_zero_is_not_absent(self):
        timing = subject.inspect_io(fixture(present_io=True))
        self.assertEqual(timing.common_io_model_indices, (0, None, None))

    def test_unknown_hash_not_given_runtime_provenance(self):
        report = subject.inspection_dict(subject.inspect_io(fixture()))
        self.assertTrue(report["file_evidence_scope"].startswith("UNWITNESSED_FILE"))

    def test_opaque_accounting(self):
        data = fixture()
        timing = subject.inspect_io(data)
        self.assertEqual(timing.decoded_legacy_bytes, 3 * (5 * 24 + 2 * 16))
        self.assertEqual(timing.uninterpreted_bytes + timing.decoded_legacy_bytes + timing.common_context_bytes,
                         len(data))
        for record in timing.chunks[0]:
            self.assertEqual(record.uninterpreted_offset, record.offset + 24)
            self.assertEqual(record.uninterpreted_bytes, 216)

    def test_nonfinite_rejected(self):
        for value in (math.nan, math.inf, -math.inf):
            for chunk in range(3):
                with self.subTest(value=value, chunk=chunk):
                    data = bytearray(fixture())
                    struct.pack_into("<f", data, chunk * 15552 + 0x3280, value)
                    with self.assertRaisesRegex(subject.TimingFormatError, "Non-finite I/O"):
                        subject.inspect_io(data)

    def test_descriptor_mismatch_rejected_not_searched_around(self):
        for chunk in range(3):
            for index in range(5):
                with self.subTest(chunk=chunk, index=index):
                    data = bytearray(fixture())
                    data[chunk * 15552 + 0x3278 + index * 0xf0] ^= 1
                    with self.assertRaisesRegex(subject.TimingFormatError, "Unsupported I/O descriptor"):
                        subject.inspect_io(data)

    def test_truncated_common_rejected(self):
        with self.assertRaises(subject.TimingFormatError):
            subject.inspect_io(fixture()[:tm_inspect.COMMON_OFFSET + 20])

    def test_shifted_layout_rejected(self):
        data = bytearray(fixture())
        del data[0x3280:0x3284]
        with self.assertRaises(subject.TimingFormatError):
            subject.inspect_io(data)

    def test_unknown_context_rejected(self):
        with self.assertRaisesRegex(subject.TimingFormatError, "Unsupported common-model context"):
            subject.inspect_io(fixture(enum_count=12))

    def test_oddr_clock_slices_offsets_and_values(self):
        timing = subject.inspect_io(fixture())
        for chunk, records in enumerate(timing.oddr_clock):
            for index, record in enumerate(records):
                name, offset = subject.ODDR_CLOCK_RECORDS[index]
                self.assertEqual(record.name, name)
                self.assertEqual(record.offset, chunk * 15552 + offset)
                self.assertEqual(record.raw_ns, tuple(chunk + index + x for x in (1, 2, 3, 4)))

    def test_oddr_clock_not_scaled_or_added(self):
        timing = subject.inspect_io(fixture())
        self.assertEqual(timing.oddr_clock[0][0].raw_ns, (1, 2, 3, 4))
        self.assertIn("not other IOLOGIC modes", subject.inspection_dict(timing)["clock_warning"])

    def test_nonfinite_oddr_clock_rejected(self):
        data = bytearray(fixture())
        struct.pack_into("<f", data, 0x71c, math.nan)
        with self.assertRaisesRegex(subject.TimingFormatError, "Non-finite ODDR clock"):
            subject.inspect_io(data)

    def test_bad_common_marker_rejected(self):
        data = bytearray(fixture())
        data[tm_inspect.COMMON_OFFSET + 15] ^= 1
        with self.assertRaises(subject.TimingFormatError):
            subject.inspect_io(data)

    def test_size_limit(self):
        data = fixture()
        with patch.object(tm_inspect, "MAX_FILE_SIZE", len(data) - 1):
            with self.assertRaisesRegex(subject.TimingFormatError, "size limit"):
                subject.inspect_io(data)

    def test_real_zero_is_retained(self):
        data = bytearray(fixture())
        struct.pack_into("<4f", data, 0x3370, 0, 0, 0, 0)
        timing = subject.inspect_io(data)
        self.assertEqual(timing.chunks[0][1].raw_ns, (0, 0, 0, 0))
        self.assertEqual(timing.common_io_model_indices, (None, None, None))

    def test_cli_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.tm"
            path.write_bytes(fixture())
            before = path.read_bytes()
            output = io.StringIO()
            with patch.object(sys, "argv", ["tm_io_inspect", str(path)]), contextlib.redirect_stdout(output):
                subject.main()
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(json.loads(output.getvalue())["timing"]["decoded_legacy_bytes"], 456)

    def test_cli_malformed_exits_two_without_partial_json(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.tm"
            path.write_bytes(b"not timing")
            output = io.StringIO()
            with patch.object(sys, "argv", ["tm_io_inspect", str(path)]), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    subject.main()
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
