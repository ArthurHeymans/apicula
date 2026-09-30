"""Read-only inspection of the witnessed GW5A-25 legacy I/O records.

Not a timing model, sidecar producer, chipdb input, or physical delay bound.
The five pad records and two ODDR clock-Q slices are an observed little-endian
64-bit ABI layout, not a general .tm format. All three legacy chunks are returned
without assigning speed-grade names. Only chunk 0 was causally exercised at
default C1/I0 on 25B.
No FF multiplier, output-data addition, corner selection, or load correction is
applied. Uninterpreted bytes and absent common I/O models remain explicit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from dataclasses import asdict, dataclass
from pathlib import Path

from apycula.tm_inspect import (
    COMMON_OFFSET, LEGACY_CHUNK_SIZE, MAX_FILE_SIZE, TimingFormatError,
    inspect_common,
)

IO_OFFSET = 0x3278
IO_RECORD_SIZE = 0xf0
# Getter order and descriptor words checked against the matching reader's init.
# The remainder of each record is opaque, not an interpolation/load table.
IO_RECORDS = (
    ("Pad_Paddis", 0x842010001000),
    ("Paddo_Pads", 0x110004000),
    ("Paddt_Pads", 0x842010001000),
    ("Ioldo_Pads", 0x110004000),
    ("Iolto_Pads", 0x40810000080),
)
# TmModel + 0x4a0; IddrOddr getters copy +0x26c and +0x27c.
# Other IOLOGIC modes, constraints and surrounding fields are not decoded.
ODDR_CLOCK_RECORDS = (("ODDR_Oclk_Q_P", 0x70c), ("ODDR_Oclk_Q_N", 0x71c))
SLOT_ORDER = ("source_min_rise", "source_min_fall", "source_max_rise", "source_max_fall")
# Identity is evidence scope, not authentication of an editable timing model.
WITNESSED_FILES = {
    "5e723783372c005a584e7e502646675d68a83256d28018ab82b4a88bad8f235a":
        "25A: raw I/O block equals witnessed 25B; not an independent runtime control",
    "26d54468bff1e2301fbd9bd121d92392bdd3f4fddaddbe6d33edbfd2dcddb166":
        "25B: chunk 0 default C1/I0 runtime source-identification controls",
}


@dataclass(frozen=True)
class LegacyIoRecord:
    name: str
    offset: int
    descriptor_u64: int
    quartet_offset: int
    raw_ns: tuple[float, ...]
    uninterpreted_offset: int
    uninterpreted_bytes: int


@dataclass(frozen=True)
class LegacyClockRecord:
    name: str
    offset: int
    raw_ns: tuple[float, ...]


@dataclass(frozen=True)
class LegacyIoTiming:
    file_sha256: str
    file_size: int
    chunks: tuple[tuple[LegacyIoRecord, ...], ...]
    oddr_clock: tuple[tuple[LegacyClockRecord, ...], ...]
    # Raw sparse indices, not fabricated zero-delay I/O arcs. Enums 9/10/11
    # are consulted by the new buffer getter; all are absent in audited files.
    common_io_model_indices: tuple[int | None, ...]
    decoded_legacy_bytes: int
    common_context_bytes: int
    uninterpreted_bytes: int


def inspect_io(data: bytes) -> LegacyIoTiming:
    """Decode checked raw I/O records; never activate or normalize them.

    Unknown descriptors, non-finite values, truncated/oversized data, or an
    unsupported common-model context fail closed. Finite signed values and
    genuine zero values are retained, not converted into missing coverage.
    A structurally valid but unrecognized file hash is raw inspection only.
    """
    common = inspect_common(data)  # Includes size, bounds and structure checks.
    if len(common.enum_to_index) != 13:
        raise TimingFormatError("Unsupported common-model context for legacy I/O")
    chunks = []
    clock_chunks = []
    for chunk in range(COMMON_OFFSET // LEGACY_CHUNK_SIZE):
        records = []
        for index, (name, expected_descriptor) in enumerate(IO_RECORDS):
            offset = chunk * LEGACY_CHUNK_SIZE + IO_OFFSET + index * IO_RECORD_SIZE
            if offset + IO_RECORD_SIZE > (chunk + 1) * LEGACY_CHUNK_SIZE:
                raise TimingFormatError("Legacy I/O record exceeds chunk")
            descriptor, *values = struct.unpack_from("<Q4f", data, offset)
            if descriptor != expected_descriptor:
                raise TimingFormatError(f"Unsupported I/O descriptor at 0x{offset:x}")
            if not all(math.isfinite(value) for value in values):
                raise TimingFormatError(f"Non-finite I/O quartet at 0x{offset + 8:x}")
            records.append(LegacyIoRecord(name, offset, descriptor, offset + 8,
                                         tuple(values), offset + 24, IO_RECORD_SIZE - 24))
        chunks.append(tuple(records))
        clocks = []
        for name, field_offset in ODDR_CLOCK_RECORDS:
            offset = chunk * LEGACY_CHUNK_SIZE + field_offset
            values = struct.unpack_from("<4f", data, offset)
            if not all(math.isfinite(value) for value in values):
                raise TimingFormatError(f"Non-finite ODDR clock quartet at 0x{offset:x}")
            clocks.append(LegacyClockRecord(name, offset, values))
        clock_chunks.append(tuple(clocks))
    decoded = len(chunks) * (len(IO_RECORDS) * 24 + len(ODDR_CLOCK_RECORDS) * 16)
    context = common.end_offset - common.offset
    indices = tuple(None if common.enum_to_index[i] == -1 else common.enum_to_index[i]
                    for i in (9, 10, 11))
    return LegacyIoTiming(hashlib.sha256(data).hexdigest(), len(data), tuple(chunks),
                          tuple(clock_chunks), indices, decoded, context, len(data) - decoded - context)


def inspection_dict(timing: LegacyIoTiming) -> dict:
    return {
        "verdict": "RAW_SOURCE_INSPECTION_NOT_TIMING_SIGNOFF",
        "normalization": "NOT_APPLIED: no FF scale, output-data addition, or load/corner selection",
        "file_evidence_scope": WITNESSED_FILES.get(timing.file_sha256, "UNWITNESSED_FILE: raw layout only"),
        "slot_order": SLOT_ORDER,
        "slot_warning": "Source min/max slot labels are not validated physical PVT bounds",
        "common_io_enum_order": (9, 10, 11),
        "common_context_warning": "Absent models are not zero-delay arcs; presence does not enable a model",
        "clock_warning": "ODDR source slices only, not other IOLOGIC modes or complete clock-to-pad latency",
        "electrical_bounds": None,
        "timing": asdict(timing),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="GW5A-25A/B .tm file; never modified")
    args = parser.parse_args()
    if args.file.stat().st_size > MAX_FILE_SIZE:
        parser.error("Timing file exceeds inspector size limit")
    try:
        timing = inspect_io(args.file.read_bytes())
    except TimingFormatError as error:
        parser.error(str(error))
    print(json.dumps(inspection_dict(timing), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
