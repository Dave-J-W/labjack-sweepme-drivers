# LabJack drivers for SweepMe!

Two [SweepMe!](https://sweep-me.net) Logger drivers for LabJack T-series DAQ
hardware (T4 / T7), kept together because they share three files verbatim.

| Driver | Reads | Notes |
|---|---|---|
| [`Logger-LJ_ADC_DJW`](Logger-LJ_ADC_DJW/) | Analog (AIN) and digital (DIO) inputs, including AIN extended functions | [README](Logger-LJ_ADC_DJW/README.md), [tests](Logger-LJ_ADC_DJW/tests/) |
| [`Logger-LJ_DJW_Counter`](Logger-LJ_DJW_Counter/) | High-speed counter pins, optionally converted to Hz | [README](Logger-LJ_DJW_Counter/README.md), [tests](Logger-LJ_DJW_Counter/tests/) |

Both derive from SweepMe! GmbH drivers in
[SweepMe/instrument-drivers](https://github.com/SweepMe/instrument-drivers),
with local modifications (DJW). MIT licensed — see each driver's `license.txt`.

## Installing

A SweepMe! driver is a folder. Copy the driver directory — not this repository
root — into your SweepMe! `Drivers` folder, or clone this repo and point
SweepMe! at it. Each driver folder is self-contained, including the vendored
LabJack LJM Python wrapper under `libs/`.

The **native LJM library must be installed on the host** before first run; the
bundled Python package is only a wrapper.
[Installer downloads](https://labjack.com/pages/support?doc=/software-driver/installer-downloads/ljm-software-installers-t4-t7-digit/)

`main.py` is the only entry point SweepMe! will load. `pysweepme`'s
`get_main_py_path()` tries `main_<pyver>_<bitness>.py` for an
architecture-specific build and then falls back to `main.py`; nothing else in a
driver folder is ever a candidate, whatever it is called.

## The shared files

These three are byte-identical across both drivers, and identical to upstream:

- `Labjack_T_Series_BaseClass.py` — `LabjackBaseClass`: LJM session handling,
  pin IO, AIN extended functions, and the high-speed counter setup
- `ljm_constants_wrapped.py` — pin-name tables, EF descriptors, per-model maps
- `libs/labjack/ljm/` — vendored LJM wrapper, `labjack-ljm==1.21.0`

They are duplicated rather than shared on purpose: SweepMe! loads a driver
folder as a self-contained unit, and each driver deliberately loads its base
class under a *driver-name-qualified* module name so two drivers can carry
different base class versions without clobbering each other in `sys.modules`.

That is exactly why they live in one repository. Duplication that nothing
watches drifts silently; duplication in a single repo shows up in a diff. **If
you change one of these three, change it in both drivers in the same commit**,
or say plainly in the commit message why they now differ.

## Why a Logger and not a Switch

Both drivers implement `measure()` and `call()` — Logger semantics. The
`# Type:` comment in upstream's `main.py` says `Switch` for both the ADC and
Counter drivers, and is unreliable in the other direction too
(`Switch-PC_Midi` and `Switch-Keithley_2700` upstream both declare
`# Type: Logger`). Treat that header as documentation, not as something the
loader reads: the folder-name prefix picks the module. Both drivers here are
corrected to `# Type: Logger`.

## Design documents

[`docs/`](docs/) holds the design material behind the counter driver's move from
command-response to hardware-clocked stream acquisition, plus the derivation
scripts the numbers came from. Start with
[`CLAUDE_CODE_BRIEF.md`](docs/CLAUDE_CODE_BRIEF.md).

One reconciliation to know about: the three documents quote different dead-time
uncertainties, and therefore different accuracy ceilings — ±32 ns / 308 kcps in
the brief, ±13 ns / 800 kcps in the loopback document, and `τ ≈ 110–130 ns` /
~1.5 Mcps in §2.6 of the spec. Since `∂n/∂τ = n²` exactly, the ceiling is just
`target/δτ`, so these are one model at three states of knowledge about τ rather
than three competing claims. §2.6 is the post-calibration case but doesn't say
so. **The brief governs** — it is marked final, and its numbers are the ones
`docs/analysis/apriori.py` reproduces.

## Tests

Neither driver's suite needs a LabJack or `LabJackM.dll` — the vendored LJM
wrapper reports the missing library and imports anyway, and the code that would
reach a device is driven by fakes.

```bash
python Logger-LJ_ADC_DJW/tests/test_load_source_shim.py
python Logger-LJ_ADC_DJW/tests/test_driver_loads.py
python Logger-LJ_DJW_Counter/tests/test_load_source_shim.py
python Logger-LJ_DJW_Counter/tests/test_driver_loads.py
python Logger-LJ_DJW_Counter/tests/test_channels.py
python Logger-LJ_DJW_Counter/tests/test_frontends.py
python Logger-LJ_DJW_Counter/tests/test_t7_stream.py
python Logger-LJ_DJW_Counter/tests/test_deadtime.py
python Logger-LJ_DJW_Counter/tests/test_loopback_selftest.py
```

Between them: module loading and the `load_source` shim on both pysweepme
generations, GUI-parameter parsing and unit labelling, 32-bit reconstruction and
rollover, gate extraction, the register orderings that throw if written wrong,
both channels' dead-time budgets recomputed from the design documents, the
paralyzable inversion round-tripped and cross-checked against scipy where it is
available, and every correction guard including the two that refuse to report.

They do **not** cover anything that talks to a device — `connect()`,
`configure()`, `measure()`, `eStreamStart` onward, and every EF register access
need the native library and real hardware. Passing means the drivers load and
compute correctly against known inputs, not that they measure correctly.

See each driver's README for what its own suite asserts, and for the
SweepMe!-version compatibility story behind the `load_source` shim in both
`main.py` files.
