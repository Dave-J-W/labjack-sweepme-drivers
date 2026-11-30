# LabJack drivers for SweepMe!

Two [SweepMe!](https://sweep-me.net) Logger drivers for LabJack T-series DAQ
hardware (T4 / T7), kept together because they share three files verbatim.

| Driver | Reads | Notes |
|---|---|---|
| [`Logger-LJ_ADC_DJW`](Logger-LJ_ADC_DJW/) | Analog (AIN) and digital (DIO) inputs, including AIN extended functions | [README](Logger-LJ_ADC_DJW/README.md), [tests](Logger-LJ_ADC_DJW/tests/) |
| [`Logger-LJ_DJW_Counter`](Logger-LJ_DJW_Counter/) | PMT photon counting on the T7 high-speed counter: hardware-gated by stream differencing, with per-channel dead-time correction | [README](Logger-LJ_DJW_Counter/README.md), [tests](Logger-LJ_DJW_Counter/tests/) |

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

These three are byte-identical across both drivers:

- `Labjack_T_Series_BaseClass.py` — `LabjackBaseClass`: LJM session handling,
  pin IO, AIN extended functions, and the high-speed counter setup. **Identical
  to upstream.**
- `ljm_constants_wrapped.py` — pin-name tables, EF descriptors, per-model maps.
  **One character diverges from upstream** — see below.
- `libs/labjack/ljm/` — vendored LJM wrapper, `labjack-ljm==1.21.0`. **Identical
  to upstream.**

They are duplicated rather than shared on purpose: SweepMe! loads a driver
folder as a self-contained unit, and each driver deliberately loads its base
class under a *driver-name-qualified* module name so two drivers can carry
different base class versions without clobbering each other in `sys.modules`.

That is exactly why they live in one repository. Duplication that nothing
watches drifts silently; duplication in a single repo shows up in a diff. **If
you change one of these three, change it in both drivers in the same commit**,
or say plainly in the commit message why they now differ.

### The one divergence from upstream

`ALL_PIN_NAMES["T7"]` in `ljm_constants_wrapped.py` was missing a comma after
`'AIN13'`. Python concatenates adjacent string literals, so the list contained
`'AIN13CIO0'` and contained neither `'AIN13'` nor `'CIO0'`.

`write_pin()` is the only caller that validates against this table, so the
symptom was `write_pin("CIO0", …)` or `write_pin("AIN13", …)` refusing a
perfectly valid pin on a T7. It was latent for both drivers here —
`read_pin()`/`read_pins()` do not validate, `DIO_PINS` carries `CIO0 → 16`
correctly so `set_digital_IO()` was unaffected, and neither driver writes `CIO0`
by name — but it was wrong, and a silent adjacent-literal concatenation is
exactly the kind of typo that stays wrong for years.

Fixed identically in both drivers, with the reason recorded in the file at the
point of change. Both `tests/test_driver_loads.py` now assert that every name in
the table is well formed, has no duplicates, and resolves in `DIO_PINS` — which
is what would have caught it. Reintroducing the missing comma fails four checks
and names `AIN13CIO0` in the output.

If a future upstream sync overwrites this, re-apply it; the tests will say so.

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
scripts the numbers came from.

**Start with [`docs/README.md`](docs/README.md).** Four documents accumulated,
each superseding parts of the ones before it, and that file is the
reconciliation: which parameters actually govern, what is dead, and where the
documents are internally inconsistent or approximate. Communique 4
([`CLAUDE_CODE_CHANNELS.md`](docs/CLAUDE_CODE_CHANNELS.md)) is the authority on
dead time, model type, pins and rate limits.

## Tests

Neither driver's suite needs a LabJack or `LabJackM.dll` — the vendored LJM
wrapper reports the missing library and imports anyway, and the code that would
reach a device is driven by fakes.

```bash
python Logger-LJ_ADC_DJW/tests/test_load_source_shim.py
python Logger-LJ_ADC_DJW/tests/test_driver_loads.py
python Logger-LJ_ADC_DJW/tests/test_selftest_action.py
python Logger-LJ_DJW_Counter/tests/test_load_source_shim.py
python Logger-LJ_DJW_Counter/tests/test_driver_loads.py
python Logger-LJ_DJW_Counter/tests/test_measure.py
python Logger-LJ_DJW_Counter/tests/test_channels.py
python Logger-LJ_DJW_Counter/tests/test_frontends.py
python Logger-LJ_DJW_Counter/tests/test_t7_stream.py
python Logger-LJ_DJW_Counter/tests/test_deadtime.py
python Logger-LJ_DJW_Counter/tests/test_loopback_selftest.py
python Logger-LJ_DJW_Counter/tests/test_selftest_action.py
```

On this machine there is no `python` on PATH and the pure-logic suites want both
3.9 and 3.12; [`docs/TESTING.md`](docs/TESTING.md) has the interpreters, a
copy-pasteable run-all block, and the **bench validation** half that needs real
hardware.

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

**Both drivers now carry tiered hardware self-tests for that half**, split by
what has to be cabled. Each tier is a GUI checkbox under *End-of-run
self-tests*. A ticked tier runs once after a run's last point, on the run's own
connection. This follows the SR400 driver, where action buttons clicked outside
a run had no open port on SweepMe! 1.5.7.9. The tiers are also still exposed as
SweepMe! actions. The first tier of each needs
no cabling and drives nothing, and both still manage real known-answer tests,
because a T7 carries its own references: `CORE_TIMER` is a 40 MHz ramp in the
counter driver's scan list, and `AIN15`/`AIN14` are an internal ground and a die
temperature sensor for the ADC driver. Higher tiers add one jumper each —
FIO0 to a counter pin, or DAC0 to AIN0 — and probe for it rather than asking.
See each driver's README.

See each driver's README for what its own suite asserts, and for the
SweepMe!-version compatibility story behind the `load_source` shim in both
`main.py` files.
