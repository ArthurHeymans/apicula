# NORbert experimental database

The `norbert-experimental` integration branch ships `apycula/GW5A-25A.msgpack.xz`
so the pinned open-source toolchain does not need a Gowin installation to build.
The generated database is intentionally absent from the upstream topic branches.
Only GW5A-25A is packaged by this integration branch.

SHA-256: `a5f9153446566c2217ce3c450a7889e2bc0fe823409d8f4759160951989cf7f2`

This is the cached database from the local GW5A experiments, not a freshly
regenerated database. It contains the `HAS_5A_IOREG` flag, the CE0/IOLOGICCE0
ports and 2880 RAM16-capable grid tiles. The integration tests check these
capabilities. Raw vendor input files are not distributed.

Apicula's `GWVERSION` specifies Gowin 1.9.10.03. Regeneration attempted with
Gowin Education 1.9.11.03 failed in `fse_parser.read_fse`; do not use that version
to regenerate this artifact without first addressing the format difference.
The vendor input version of this cached artifact has not been independently
re-established. A reproducible regeneration is still required before treating
the hardware-support branches as ready for upstream acceptance.

## Read-only GW5A timing provenance inspector

```sh
python -m apycula.tm_inspect /path/to/GW5A-25B.tm > timing-source.json
python -m unittest discover -s tests -p test_tm_inspect.py
```

`--all-common` includes every decoded common-model record. No vendor binary is
needed to run the inspector or its synthetic tests. No vendor timing files are
distributed. This is an opt-in **source inspector**, not a replacement timing
model: `tm_parser.read_tm`, chipdb generation, the packaged database and nextpnr
delays remain unchanged. Output values are raw and normalization is explicitly
**NOT_APPLIED**.

The witnessed 1.9.11.03 GW5A-25A/B layout contains an appended common-model
block at byte46656 (`3 × 15552`), ending at62163. It has sparse model/variable
indices,12-float vectors grouped four values per core type, and additional
integer fanout rows. The first15 bytes of the block are an **opaque preamble**,
not a shared magic string: A/B files differ there, and the vendor reader does
not compare those bytes. Opening/closing section markers are55. The inspector
checks bounds, dimensions, sparse indices, finite values and section markers;
it reports subsequent bytes as uninterpreted rather than guessing their
contents. Other devices/layouts are not established by this audit.

### Active FF data versus the legacy prefix

A bounded offline audit traced the vendor readers/getters and checked critical
operations against disassembly. Read-only mount-namespace experiments then
changed **copies** of precise fields; installed files remained byte-identical.
The decoded DFF model is common model enum2 (stored model index3), not the
legacy DFF block at byte0x240 used by the existing parser.

Important source enum IDs include:

| IDs | Records |
|---|---|
|0–3|DI_M setup/hold, positive/negative clock|
|4–7|DI_FS setup/hold, positive/negative clock|
|8–11|DI_OFX setup/hold, positive/negative clock|
|12–15|CE setup/hold|
|16–19|Synchronous LSR setup/hold|
|20–23|SEL synchronous LSR; absent in the inspected files|
|24/25|Positive/negative clock-to-Q|
|27–30|Asynchronous LSR recovery/removal-style constraints|

The default C1/I0 fixtures use common group1 for setup and group2 for hold.
Vendor code contains a device-dependent1.25 multiplier; in these fixtures the
slow FF group receives it, while the observed fast group does not. This is
**not a factor fitted to Fmax**, and multiplying the old legacy35 ps setup by
1.25 would still be wrong. Separate path modes, clock edges, signed constraints
and corner groups must be preserved.

For example, raw positive clock-to-Q slow values0.306/0.294 ns become the
reported approximately0.382/0.368 ns; fast0.144/0.141 ns remain unscaled. Raw
DI_M setup0.182/0.233 ns gives up to0.29125 ns, while DI_FS0.051/0.046 ns gives
up to0.06375 ns. This accounts for the earlier independent/LUT-fed discrepancy
without assigning the whole difference to a guessed mux delay.

Causal probes separately identified slow/fast and path-mode fields: an80 ps
slow clock-to-Q change produced about100 ps in setup reports, a40 ps fast
change produced40 ps in hold reports, and DI_M versus DI_FS setup changes
affected the expected distinct register inputs. A negative-clock control used
the separate CLK_QNeg record. Probe values are synthetic, never physical bounds.

One legacy input-buffer field was also identified: changing byte0x3288's
float by0.125 ns changed the selected RR setup increment0.683→0.808 ns without
changing FF increments. This is only a field-provenance/application check for
the declared fixture I/O standard—not a complete I/O model or a load/PVT bound.

The audit does not establish all transition semantics, other grades/devices,
output-load modeling, full I/O or generated-clock STA, or the cached artifact's
complete provenance. No model constants, database bytes, release pins or
calibrated images were changed. Full source traces, controls and reports are
retained locally at `/tmp/norbert-tm-provenance-EMh6CR/RESULTS.md`.

## Experimental FF timing export (separate from database generation)

```sh
python -m apycula.gw5a_ff_timing /path/to/GW5A-25A.tm \
    --profile GW5A25-V1.9.11.03-default-C1/I0 --output /tmp/ff-timing.json
python -m unittest discover -s tests -p test_gw5a_ff_timing.py
```

This **new opt-in producer** consumes `tm_inspect` records; the inspector itself
still returns raw, unapplied data. The producer accepts only the complete
SHA-256 identities of the two audited V1.9.11.03 sources and the explicit
witnessed default profile. Other files/profiles fail; there is no force option.
Output creation is exclusive (no evidence overwrite). Vendor inputs and their
normalized sidecars are not distributed. Synthetic unit tests require neither.

The versioned JSON sidecar targets only `GW5A-LV25MG121NC1/I0` with nextpnr's
`GW5A-25A` architecture, retaining raw DFF records/offsets, source hash/device,
normalization and unsupported coverage. Group1 ×1.25 supplies setup/recovery;
group2 unscaled supplies signed hold/removal. Four slots are enveloped rather
than guessing RF indexing. Integer ps pairs round outward, including negative
constraints. Clock-Q spans fast minimum through scaled slow maximum, separately
for positive/negative clocks. OFX/LSR_SEL/LSR_Q/pulse records are not enabled.
These are source-slot envelopes, **not validated physical/PVT bounds**.

The matching nextpnr opt-in `--vopt modern_ff_timing=/tmp/ff-timing.json`
overrides only supported fabric FF timing queries; its tests README documents
route/type restrictions and residual coverage. Without that option, timing is
unchanged. No `tm_parser`, chipdb generation, cached database bytes, release
pins, installed vendor resources, default recipes or calibrated images change.
This does not resolve the cached artifact's FSE/provenance problem, complete
I/O/load/generated-clock STA, or establish hardware timing acceptance.

## Read-only legacy I/O and ODDR source inspection

```sh
python -m apycula.tm_io_inspect /path/to/GW5A-25B.tm > io-source.json
python -m unittest discover -s tests -p test_tm_io_inspect.py
```

A subsequent bounded **offline** audit identifies five legacy pad records and
separate ODDR clock-Q slices. This does **not** enable I/O timing in nextpnr,
export a timing sidecar, change `tm_parser`, or regenerate the cached database.
The inspector checks the witnessed little-endian 64-bit layout, descriptor
words, common-model context, bounds and finite floats. It returns all three
legacy chunks **without assigning speed-grade names**. Only chunk0 was
causally exercised at default C1/I0 on25B; the A/B I/O blocks are byte-equal,
not whole-file provenance equality. Unknown hashes get no runtime provenance;
unknown layouts fail rather than being guessed. Signed/zero values survive,
missing common I/O models remain `null`, and opaque bytes are counted.

The I/O model starts at0x3278; records are0xf0 bytes apart, with a descriptor
word followed by a quartet at+8. Source quartet order is min-rise, min-fall,
max-rise, max-fall, **not validated physical/PVT bounds**:

| Record | First float | Witnessed getter behavior |
|---|---:|---|
|Pad_Paddis|0x3280|Input data/clock buffer quartet|
|Paddo_Pads|0x3370|Fabric-to-pad data quartet **plus2 ns**|
|Paddt_Pads|0x3460|Fabric OE-to-pad quartet; no2 ns data addition|
|Ioldo_Pads|0x3550|IOLOGIC data-to-pad quartet **plus2 ns**|
|Iolto_Pads|0x3640|IOLOGIC OE-to-pad quartet; no2 ns data addition|

`TmAnalyzer::setN2nDlyForOneInsTmEdge` directly selects the legacy buffer
getter for the audited GW5A25 device enums, as checked against the dispatch
predicate's disassembly/jump table. This is **not inferred merely from missing
modern records**: common I/O model enums9/10/11 are absent, but do not cause
that direct branch. The legacy initialization arithmetic is quartet/second
argument×first argument; the default probes witness unit response, **not the
modern FF1.25 factor**. The coded2 ns addition is separately confirmed by a
zero-quartet control returning2.000 ns. Its physical rationale/bounding role
is not established; do not remove it to fit measurements or call it board flight.

Legacy `IddrOddrTmModel` at0x4a0 supplies the separately traced positive and
negative ODDR clock-Q quartets at0x70c/0x71c. The observed values are1.289 and
1.273 ns respectively (each repeated four times); selective125 ps controls
change only the corresponding clock edge. These are **not fabric FF clock-Q**
and do not establish every IOLOGIC mode, RF branch, setup/hold/reset/pulse arc
or complete clock-to-pad latency. The inspector applies neither normalization
nor either output-data addition to any record.

Read-only kernel overlays causally isolate all five pad records, corner/edge
slots, and those ODDR fields. Explicit setup-fast/hold-slow requests select the
corresponding legacy I/O slots; this does not make all FF/LUT timing uniformly
follow the report's corner labels. Three-decimal reports can move by1 ps across
f32/decimal rounding thresholds; retain source floats and intermediate precision.

Electrical and clock limits remain unresolved:

- `set_load` and `set_input_transition` requests are **rejected by this vendor
  parser**, not successfully applied load/slew controls. Earlier DRIVE4/8
  report attributes were verified; SLEW requests emit ignore notices. An applied
  LVCMOS18 control changes pin-report voltage/standard but leaves the selected
  legacy pad increments unchanged. None establishes physical invariance.
- A simple forwarded-clock fixture exposes pad increments as an ordinary
  output path. Making that output a generated-clock target removes those
  ordinary paths; `report_clock_timing` is rejected. Missing clock-pad coverage
  is **not zero latency** or a validated propagated-clock analysis.
- Actual board/part identity, flight, load, transitions, OE turnaround,
  generated-clock early/late latency and PVT remain unknown. No I/O model or
  timing-sign-off capability follows from identifying these source fields.

Synthetic timing copies/bitstreams are never for programming, calibration or
physical bounds. The audit used private `/dev` namespaces and read-only installed
resources, with in-namespace hashes and host preservation checks; no board,
programmer, UART, SPI or SDRAM operations. Source/disassembly, rejected requests,
controls and full reports: `/tmp/norbert-io-provenance-7JkP3I/RESULTS.md`.
