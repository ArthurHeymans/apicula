"""Export an opt-in, source-backed GW5A-25 FF timing sidecar (not STA sign-off).

This is deliberately separate from tm_parser, device databases and chipdb
regeneration. Only the two witnessed V1.9.11.03 files/default C1/I0 profile are
accepted. No vendor inputs or generated timing data are distributed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

from apycula.tm_inspect import CommonTiming, MAX_FILE_SIZE, TimingFormatError, inspect_common

SCHEMA = "gowin-modern-ff-v1"
PROFILE = "GW5A25-V1.9.11.03-default-C1/I0"
PART = "GW5A-LV25MG121NC1/I0"
SOURCE_SHA256 = {
    "5e723783372c005a584e7e502646675d68a83256d28018ab82b4a88bad8f235a": "GW5A-25A",
    "26d54468bff1e2301fbd9bd121d92392bdd3f4fddaddbe6d33edbfd2dcddb166": "GW5A-25B",
}
# Enum numbers, not numeric resemblance. OFX/LSR_SEL/pulse/LSR_Q are NOT enabled.
CONSTRAINTS = {"DI_M": (0, 2), "DI_FS": (4, 6), "CE": (12, 14),
               "LSR_SYN": (16, 18), "LSR_ASYN": (27, 29)}


def normalize_common(timing: CommonTiming) -> dict:
    """Envelope all four source slots; do not guess RF/unateness semantics.

    Setup/recovery: group 1 times the witnessed device multiplier 1.25.
    Hold/removal: signed group 2, unscaled. Clock-Q: fast group 2 minimum
    through scaled slow group 1 maximum. Round OUTWARD to integer ps,
    including negative constraints; never truncate toward zero.
    These are source-slot envelopes, not validated physical/PVT bounds.
    """
    if timing.values_per_core != 4 or timing.last_core_type != 2:
        raise TimingFormatError("Unsupported corner dimensions")
    dff = timing.model(2)
    if dff is None:
        raise TimingFormatError("Missing DFF common model")

    def group(enum, core, scale=1.0):
        vector = dff.variable(enum)
        if vector is None:
            raise TimingFormatError(f"Missing required DFF enum {enum}")
        values = [v * scale * 1000 for v in vector.group(core, 4)]
        if not all(math.isfinite(v) and abs(v) <= 100000 for v in values):
            raise TimingFormatError("Invalid or out-of-range normalized timing")
        return values

    def pair(values):
        return [math.floor(min(values)), math.ceil(max(values))]

    records = {}
    for mode, (setup, hold) in CONSTRAINTS.items():
        for edge, delta in (("Pos", 0), ("Neg", 1)):
            records[f"{mode}_{edge}"] = {
                "setup_ps": pair(group(setup + delta, 1, 1.25)),
                "hold_ps": pair(group(hold + delta, 2)),
            }
    for edge, enum in (("Pos", 24), ("Neg", 25)):
        fast, slow = group(enum, 2), group(enum, 1, 1.25)
        if min(fast) < 0 or min(slow) < 0 or min(fast) > max(slow):
            raise TimingFormatError("Invalid clock-to-Q envelope")
        records[f"CLK_Q_{edge}"] = {"clock_q_ps": [math.floor(min(fast)), math.ceil(max(slow))]}
    return records


def build_sidecar(data: bytes, profile: str = PROFILE) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    if profile != PROFILE or digest not in SOURCE_SHA256:
        raise TimingFormatError("Unwitnessed timing source/profile; refusing normalization")
    timing = inspect_common(data)
    return {
        "schema": SCHEMA, "profile": profile, "target_part": PART,
        "target_arch": "GW5A-25A", "source_device": SOURCE_SHA256[digest],
        "source_sha256": digest, "source_common_offset": timing.offset,
        "source_common_end_offset": timing.end_offset,
        "normalization": "slow_group_1_x1.25_fast_group_2_x1_outward_ps",
        "aggregation": "all_four_source_slots_not_RF_resolved",
        "verdict": "EXPERIMENTAL_FF_ONLY_NOT_TIMING_SIGNOFF",
        "unsupported": ["DI_OFX", "LSR_SEL", "LSR_Q", "pulse_width", "other_profiles", "IO_cell_arcs"],
        "records": normalize_common(timing),
        "raw_dff_records": timing.dff_records(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--profile", required=True, choices=[PROFILE])
    parser.add_argument("--output", required=True, type=Path, help="new sidecar; never overwrite evidence")
    args = parser.parse_args()
    try:
        if args.file.stat().st_size > MAX_FILE_SIZE:
            raise TimingFormatError("Timing file exceeds size limit")
        result = build_sidecar(args.file.read_bytes(), args.profile)
        with args.output.open("x") as f:
            json.dump(result, f, indent=2, allow_nan=False)
            f.write("\n")
    except (OSError, TimingFormatError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
