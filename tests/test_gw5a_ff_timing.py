"""Synthetic normalization tests; no proprietary files or vendor runtime."""
import json
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from apycula import gw5a_ff_timing as ff
from apycula.tm_inspect import CommonModel, CommonTiming, FloatVector, TimingFormatError


def fixture():
    # Deliberately distinct groups and signed fast constraints.
    vectors = tuple(FloatVector(100 + i * 50, (.9,) * 4 + (.1, .2, .3, .4) + (-.05, -.02, .01, .025))
                    for i in range(34))
    vectors = list(vectors)
    vectors[24] = FloatVector(1300, (.9,) * 4 + (.2, .3, .31, .32) + (.10, .11, .12, .13))
    vectors[25] = FloatVector(1350, (.8,) * 4 + (.3, .4, .41, .42) + (.15, .16, .17, .18))
    model = CommonModel(80, tuple(range(34)), tuple(vectors))
    return CommonTiming("", 0, 2000, 2100, 4, 2, (-1, -1, 0), (model,))


class ModernFFTest(unittest.TestCase):
    def test_explicit_corner_selection_and_normalization(self):
        records = ff.normalize_common(fixture())
        self.assertEqual(records["DI_M_Pos"], {"setup_ps": [125, 500], "hold_ps": [-50, 25]})
        self.assertEqual(len(records), 12)

    def test_signed_hold_not_absolute_or_negated(self):
        model = fixture().models[0]
        vectors = list(model.vectors)
        vectors[2] = FloatVector(0, (0,) * 8 + (-.0531, -.0681, -.0541, -.0671))
        timing = replace(fixture(), models=(replace(model, vectors=tuple(vectors)),))
        self.assertEqual(ff.normalize_common(timing)["DI_M_Pos"]["hold_ps"], [-69, -53])

    def test_clock_edge_and_fast_slow_envelope(self):
        records = ff.normalize_common(fixture())
        self.assertEqual(records["CLK_Q_Pos"]["clock_q_ps"], [100, 400])
        self.assertEqual(records["CLK_Q_Neg"]["clock_q_ps"], [150, 525])

    def test_route_records_are_distinct(self):
        timing = fixture()
        vectors = list(timing.models[0].vectors)
        vectors[4] = FloatVector(0, (0,) * 4 + (.01,) * 4 + (0,) * 4)
        records = ff.normalize_common(replace(timing, models=(replace(timing.models[0], vectors=tuple(vectors)),)))
        self.assertEqual(records["DI_FS_Pos"]["setup_ps"], [12, 13])
        self.assertEqual(records["DI_M_Pos"]["setup_ps"], [125, 500])

    def test_absent_required_enum_fails(self):
        for enum in (0, 2, 4, 6, 12, 14, 16, 18, 24, 25, 27, 29):
            timing = fixture()
            indices = list(timing.models[0].enum_to_index)
            indices[enum] = -1
            broken = replace(timing, models=(replace(timing.models[0], enum_to_index=tuple(indices)),))
            with self.subTest(enum=enum), self.assertRaises(TimingFormatError):
                ff.normalize_common(broken)

    def test_nonfinite_and_out_of_range_fail(self):
        for value in (math.nan, math.inf, 1000):
            timing = fixture()
            vectors = list(timing.models[0].vectors)
            vectors[0] = FloatVector(0, (value,) * 12)
            with self.subTest(value=value), self.assertRaises(TimingFormatError):
                ff.normalize_common(replace(timing, models=(replace(timing.models[0], vectors=tuple(vectors)),)))

    def test_missing_model_and_dimensions_fail(self):
        for timing in (replace(fixture(), enum_to_index=(-1,) * 3),
                       replace(fixture(), values_per_core=3), replace(fixture(), last_core_type=3)):
            with self.assertRaises(TimingFormatError):
                ff.normalize_common(timing)

    def test_unknown_file_and_profile_fail_closed(self):
        for data, profile in ((b"", ff.PROFILE), (b"synthetic", ff.PROFILE), (b"", "fast")):
            with self.assertRaises(TimingFormatError):
                ff.build_sidecar(data, profile)

    def test_unsupported_records_not_exported(self):
        records = ff.normalize_common(fixture())
        self.assertFalse(any("OFX" in key or "LSR_SEL" in key or "PULSE" in key for key in records))

    def test_export_metadata_and_raw_source_retained(self):
        # Mock identity ONLY in this synthetic unit; production has no bypass.
        with patch.object(ff, "SOURCE_SHA256", {ff.hashlib.sha256(b"fixture").hexdigest(): "GW5A-25A"}), \
                patch.object(ff, "inspect_common", return_value=fixture()):
            result = ff.build_sidecar(b"fixture")
        self.assertEqual(result["target_part"], ff.PART)
        self.assertEqual(result["raw_dff_records"]["DI_M_CLKSetPos"]["offset"], 100)
        self.assertEqual(result["aggregation"], "all_four_source_slots_not_RF_resolved")
        json.dumps(result, allow_nan=False)

    def test_cli_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "source.tm", Path(tmp) / "out.json"
            source.write_bytes(b"fixture")
            output.write_text("preserve")
            with patch("sys.argv", ["gw5a_ff_timing", str(source), "--profile", ff.PROFILE, "--output", str(output)]), \
                    patch.object(ff, "build_sidecar", return_value={}), self.assertRaises(SystemExit) as exc:
                ff.main()
            self.assertEqual(exc.exception.code, 2)
            self.assertEqual(output.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
