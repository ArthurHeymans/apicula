"""Read-only inspector for the appended GW5A-25 common timing-model block.

This does not replace tm_parser, generate a chipdb, or supply calibrated delays.
Only the common-model section is decoded; later primitive-edge sections remain
explicitly uninterpreted. Values are raw ordered vectors, before device/corner
normalization. The observed vendor slow-group multiplier must NOT be applied
to legacy timing values or generalized to other devices/grades.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from dataclasses import asdict, dataclass
from pathlib import Path

LEGACY_CHUNK_SIZE = 15552
COMMON_OFFSET = 3 * LEGACY_CHUNK_SIZE
COMMON_PREAMBLE_SIZE = 15
MAX_FILE_SIZE = 64 * 1024 * 1024

# Enum IDs/names from the matching reader; CLK_MIN_PULSE spelling is normalized.
# Missing entries (including supported enum names with no stored vector) are
# absent coverage, never zero-delay arcs. Unknown future enum IDs retain IDs.
DFF_NAMES = (
    "DI_M_CLKSetPos", "DI_M_CLKSetNeg", "DI_M_CLKHoldPos", "DI_M_CLKHoldNeg",
    "DI_FS_CLKSetPos", "DI_FS_CLKSetNeg", "DI_FS_CLKHoldPos", "DI_FS_CLKHoldNeg",
    "DI_OFX_CLKSetPos", "DI_OFX_CLKSetNeg", "DI_OFX_CLKHoldPos", "DI_OFX_CLKHoldNeg",
    "CE_CLKSetPos", "CE_CLKSetNeg", "CE_CLKHoldPos", "CE_CLKHoldNeg",
    "LSR_CLKSetPos_SYN", "LSR_CLKSetNeg_SYN", "LSR_CLKHoldPos_SYN", "LSR_CLKHoldNeg_SYN",
    "LSR_SEL_CLKSetPos_SYN", "LSR_SEL_CLKSetNeg_SYN", "LSR_SEL_CLKHoldPos_SYN", "LSR_SEL_CLKHoldNeg_SYN",
    "CLK_QPos", "CLK_QNeg", "LSR_Q",
    "LSR_CLKSetPos_ASYN", "LSR_CLKSetNeg_ASYN", "LSR_CLKHoldPos_ASYN", "LSR_CLKHoldNeg_ASYN",
    "CLK_MIN_PULSE", "CLK_CLK", "LSR_LSR",
)


class TimingFormatError(ValueError):
    """Unsupported or malformed timing data, not a partially valid model."""


@dataclass(frozen=True)
class FloatVector:
    offset: int
    values: tuple[float, ...]

    def group(self, core_type: int, width: int) -> tuple[float, ...]:
        if core_type < 0 or width <= 0 or (core_type + 1) * width > len(self.values):
            raise TimingFormatError("Missing corner group")
        return self.values[core_type * width:(core_type + 1) * width]


@dataclass(frozen=True)
class FanoutCounts:
    enum_to_index: tuple[int, ...]
    rows: tuple[tuple[int, ...], ...]


@dataclass(frozen=True)
class CommonModel:
    offset: int
    enum_to_index: tuple[int, ...]
    vectors: tuple[FloatVector, ...]
    fanout: FanoutCounts | None = None

    def variable(self, enum_id: int) -> FloatVector | None:
        if enum_id < 0 or enum_id >= len(self.enum_to_index):
            return None
        index = self.enum_to_index[enum_id]
        return None if index == -1 else self.vectors[index]


@dataclass(frozen=True)
class CommonTiming:
    preamble_hex: str
    offset: int
    end_offset: int
    file_size: int
    values_per_core: int
    last_core_type: int
    enum_to_index: tuple[int, ...]
    models: tuple[CommonModel, ...]

    def model(self, enum_id: int) -> CommonModel | None:
        if enum_id < 0 or enum_id >= len(self.enum_to_index):
            return None
        index = self.enum_to_index[enum_id]
        return None if index == -1 else self.models[index]

    def dff_records(self) -> dict[str, dict]:
        dff = self.model(2)
        if dff is None:
            return {}
        records = {}
        for enum_id in range(len(dff.enum_to_index)):
            vector = dff.variable(enum_id)
            if vector is None:
                continue
            name = DFF_NAMES[enum_id] if enum_id < len(DFF_NAMES) else f"enum_{enum_id}"
            records[name] = {
                "enum_id": enum_id,
                "offset": vector.offset,
                "raw_groups": [vector.group(core, self.values_per_core)
                               for core in range(self.last_core_type + 1)],
            }
        return records


class _Reader:
    def __init__(self, data: bytes, offset: int):
        self.data = data
        self.offset = offset

    def require(self, length: int):
        if length < 0 or self.offset + length > len(self.data):
            raise TimingFormatError(f"Truncated data at 0x{self.offset:x}: need {length} bytes")

    def take(self, fmt: str):
        length = struct.calcsize("<" + fmt)
        self.require(length)
        value = struct.unpack_from("<" + fmt, self.data, self.offset)[0]
        self.offset += length
        return value

    def indices(self, enums: int, count: int) -> tuple[int, ...]:
        self.require(enums * 2)
        result = tuple(self.take("h") for _ in range(enums))
        if any(index < -1 or index >= count for index in result):
            raise TimingFormatError("Out-of-range enum index")
        return result

    def vector(self, expected_length: int) -> FloatVector:
        length = self.take("h")
        if length != expected_length:
            raise TimingFormatError(f"Unsupported vector length {length}, expected {expected_length}")
        self.require(length * 4)
        offset = self.offset
        values = tuple(self.take("f") for _ in range(length))
        if not all(math.isfinite(value) for value in values):
            raise TimingFormatError("Non-finite timing value")
        return FloatVector(offset, values)


def inspect_common(data: bytes) -> CommonTiming:
    """Decode the witnessed 25A/25B layout; reject other layouts, do not guess.

    All integers/floats are explicitly little-endian. Section markers,
    enum indices, exact vector dimensions and fanout integer rows are checked.
    Unknown trailing bytes are reported, not silently accepted as decoded data.
    """
    if len(data) > MAX_FILE_SIZE:
        raise TimingFormatError("Timing file exceeds inspector size limit")
    reader = _Reader(data, COMMON_OFFSET)
    reader.require(COMMON_PREAMBLE_SIZE)
    # The vendor reader consumes but does not compare these bytes. A and B
    # files have different preambles; they are not a universal magic string.
    preamble_hex = data[reader.offset:reader.offset + COMMON_PREAMBLE_SIZE].hex()
    reader.offset += COMMON_PREAMBLE_SIZE
    if reader.take("I") != 55:
        raise TimingFormatError("Missing opening common-section marker")
    enum_count = reader.take("H")
    model_count = reader.take("H")
    width = reader.take("H")
    last_core = reader.take("I")
    if enum_count < 7 or width != 4 or last_core != 2:
        raise TimingFormatError("Unsupported common-model dimensions")
    indices = reader.indices(enum_count, model_count)
    # Every model has at least two u16 counts, even before its index/vector data.
    reader.require(model_count * 4)
    models = []
    for model_index in range(model_count):
        offset = reader.offset
        variable_enums = reader.take("H")
        variable_count = reader.take("H")
        variable_indices = reader.indices(variable_enums, variable_count)
        reader.require(variable_count * (2 + 4 * width * (last_core + 1)))
        vectors = tuple(reader.vector(width * (last_core + 1)) for _ in range(variable_count))
        fanout = None
        if model_index == indices[6]:
            fanout_enums = reader.take("H")
            row_count = reader.take("H")
            fanout_indices = reader.indices(fanout_enums, row_count)
            reader.require(row_count * (last_core + 1) * 2)
            rows = tuple(tuple(reader.take("h") for _ in range(last_core + 1)) for _ in range(row_count))
            fanout = FanoutCounts(fanout_indices, rows)
        models.append(CommonModel(offset, variable_indices, vectors, fanout))
    if reader.take("I") != 55:
        raise TimingFormatError("Missing closing common-section marker")
    return CommonTiming(preamble_hex, COMMON_OFFSET, reader.offset, len(data), width, last_core, indices, tuple(models))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="GW5A-25A/B .tm file; never modified")
    parser.add_argument("--all-common", action="store_true", help="include all raw common-model vectors, not only DFFs")
    args = parser.parse_args()
    if args.file.stat().st_size > MAX_FILE_SIZE:
        parser.error("Timing file exceeds inspector size limit")
    data = args.file.read_bytes()
    try:
        timing = inspect_common(data)
    except TimingFormatError as error:
        parser.error(str(error))
    result = {
        "file_sha256": hashlib.sha256(data).hexdigest(),
        "verdict": "RAW_SOURCE_INSPECTION_NOT_TIMING_SIGNOFF",
        "opaque_preamble_hex": timing.preamble_hex,
        "common_offset": timing.offset,
        "common_end_offset": timing.end_offset,
        "common_bytes": timing.end_offset - timing.offset,
        "uninterpreted_trailing_bytes": len(data) - timing.end_offset,
        "values_per_core": timing.values_per_core,
        "last_core_type": timing.last_core_type,
        "normalization": "NOT_APPLIED: raw values are not effective vendor STA arcs",
        "dff": timing.dff_records(),
    }
    if args.all_common:
        result["common"] = asdict(timing)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
