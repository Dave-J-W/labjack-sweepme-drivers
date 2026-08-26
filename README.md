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

## Tests

Each driver carries load and configuration-parsing checks that need no LabJack
hardware, because the vendored LJM wrapper imports without `LabJackM.dll`:

```bash
python Logger-LJ_ADC_DJW/tests/test_load_source_shim.py
python Logger-LJ_ADC_DJW/tests/test_driver_loads.py
python Logger-LJ_DJW_Counter/tests/test_driver_loads.py
```

They cover loading, GUI-parameter parsing, and unit labelling. They do **not**
cover anything that talks to a device — `connect()`, `configure()`, `measure()`
and every EF register access need the native library and real hardware.

See each driver's README for what its own suite asserts, and for the
SweepMe!-version compatibility story behind the `load_source` shim in both
`main.py` files.
