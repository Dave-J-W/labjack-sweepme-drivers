# Logger-LJ_ADC_DJW

A [SweepMe!](https://sweep-me.net) **Logger** driver for reading analog (AIN) and
digital (DIO) inputs on LabJack T-series DAQ hardware (T4 / T7).

Derived from the SweepMe! GmbH `Logger-Labjack_T-Series-ADC` driver, 2023-11-01
revision, with local modifications (DJW). MIT licensed — see `license.txt`.

## What it does

- **Basic DIO read** — any digital pin by name (`FIO4`, `EIO0`, `DIO12`, ...).
- **Basic AIN read** — any analog input pin (`AIN0`, `AIN1`, ...).
- **AIN Extended Functions (EF)** — the LabJack on-device AIN EF modes
  (thermocouple, RTD, averaging, RMS, and so on), selected per driver instance
  and applied to every pin in that instance's analog read list.
- **T4 flex pins** — pins that can be either analog or digital are switched to
  the role implied by which read list they appear in.
- Conflict detection: a pin appearing in both the analog and digital read lists
  raises at `initialize()` rather than failing silently, including the case where
  the two lists name the same physical pin under different aliases.

Devices are addressed by serial number via the port string (`T4:SN440017833`),
so multiple LabJacks on one host are unambiguous.

One EF mode applies to a whole instance. To read two different EF modes from the
same device, add a second Logger instance in the sequencer with the same serial
number but a different read list and mode.

One upstream quirk to be aware of, since it reaches your saved column headers:
with the EF mode set to `None (disabled)`, analog variable names come out with a
trailing space — `"AIN1 "`, not `"AIN1"` — because that mode's descriptor
contributes an empty name suffix. Left as upstream has it, so column names stay
comparable with data already recorded.

**Counter input is not part of this driver.** Use the upstream
[`Logger-Labjack_T-Series-Counter`](https://github.com/SweepMe/instrument-drivers/tree/main/src/Logger-Labjack_T-Series-Counter)
driver for high-speed counter reads — see [Counters](#counters) below.

## Layout

| Path | Purpose |
|---|---|
| `main.py` | Driver entry point — the `Device` class SweepMe! instantiates |
| `Labjack_T_Series_BaseClass.py` | `LabjackBaseClass` — LJM session handling, pin IO, EF and counter setup |
| `ljm_constants_wrapped.py` | Pin-name tables, EF function descriptors, per-model pin maps |
| `html_docu.py` | The HTML description string shown in the SweepMe! GUI |
| `selftest.py` | The two hardware self-test tiers behind the actions, the `Report` accumulator, the busy-refusal rule and the save/restore of every AIN setting. Loaded separately so a fault in it costs two buttons rather than the driver |
| `libs/labjack/ljm/` | Vendored LabJack LJM Python wrapper (`labjack-ljm==1.21.0`), bundled so the driver folder is self-contained |
| `examples/test.py` | Standalone `pysweepme` usage example, no SweepMe! GUI needed |
| `tests/` | Load and configuration-parsing checks, no hardware needed — see [`tests/README.md`](tests/README.md) |
| `run.ini` | SweepMe! version metadata |

`main.py` is the only name SweepMe! will load. `pysweepme`'s `get_main_py_path()`
tries `main_<pyver>_<bitness>.py` for an architecture-specific build and then
falls back to `main.py`; nothing else in the folder is ever a candidate entry
point, whatever it is called.

The base class is loaded under a driver-name-qualified module name
(`load_source(driver_name + ".BaseClass", ...)`) so that several LabJack drivers
installed side by side can carry different base class versions without
clobbering each other.

## Requirements

1. **LabJack LJM software** must be installed on the host before first run — the
   bundled Python wrapper is only a wrapper, the native LJM library is not
   included. [Installer downloads](https://labjack.com/pages/support?doc=/software-driver/installer-downloads/ljm-software-installers-t4-t7-digit/)
2. **SweepMe! 1.5.6 or newer** (equivalently `pysweepme` 1.5.6.x or newer).
   There is no upper bound and no minimum beyond that — see
   [SweepMe! and Python compatibility](#sweepme-and-python-compatibility).
3. `numpy`.

## Use outside SweepMe!

`examples/test.py` drives the driver directly through `pysweepme.get_driver()`:

```python
import pysweepme
labjack = pysweepme.get_driver(driver_name, driver_path, "T4:SN440017833")
labjack.connect()
print(labjack.read_pins(pin_names=["AIN0", "AIN1"], auto_switch_to_input=True))
labjack.disconnect()
```

## Counters

The base class carries working counter support — `set_pins_to_hs_counter()` and
`read_counter_pins()` — but this driver deliberately exposes none of it.
Counting is the upstream Counter driver's job.

If you do call the base class methods directly, `override_clock` is the argument
that matters. The high-speed counter (DIO EF index 7) contends with the DIO_EF
clocks: per `CLOCK_DISABLE_FOR_COUNTER`, on both T4 and T7 `CIO0`/`DIO16` clash
with CLOCK1, and `CIO1`/`DIO17` clash with CLOCK2. With `override_clock=True`
(the default) the base class reads `DIO_EF_CLOCK0_ENABLE` and the pin's
conflicting clock register, writes 0 to whichever is enabled, and prints a
warning. With `override_clock=False` the clocks are left as they are and the
counter EF write fails with an LJM error instead. So it is a "clobber the clock,
or refuse to configure" switch, defaulting to clobber.

Counter pin names also need translating before use: `CIOx` is not accepted by
the counter and EF pin-set commands, so `EF_DIO_NAMES` maps `CIO0`–`CIO3` to
`DIO16`–`DIO19`.

Because a second driver instance on the same serial number opens its own LJM
handle to the same physical device, running this driver alongside the Counter
driver means the Counter driver's clock overrides and `set_digital_IO()` calls
can land underneath this instance's EF configuration. If you need AIN and
counters strictly simultaneously on one device, they belong in a single driver
instance rather than two.

## Divergence from upstream

`Labjack_T_Series_BaseClass.py` is byte-identical to the upstream
`Logger-Labjack_T-Series-ADC` driver, and `ljm_constants_wrapped.py` is
byte-identical apart from [one deliberate one-character
fix](../README.md#the-one-divergence-from-upstream). All local change is in
`main.py`:

- `# Type: Logger` in place of upstream's `# Type: Switch`, and the same
  correction in the class docstring. Upstream carries `# Type: Switch` in both
  its ADC and Counter drivers.

  Treat that header as documentation, not as a switch the loader reads. It is
  demonstrably unmaintained upstream in both directions: `Switch-PC_Midi` and
  `Switch-Keithley_2700` both declare `# Type: Logger`. What actually determines
  the module a driver belongs to is the folder-name prefix, and what it really
  is can be read off the semantic functions it implements — `measure()` and
  `call()` here, which is Logger behaviour, not Switch. The header is corrected
  so it agrees with both.
- An attribution line naming the 2023-11-01 base revision.
- Cosmetic comments on the GUI-parameter headings, and some whitespace.

A previously present `configure_counter()` method — a renamed copy of the
Counter driver's `configure()` — has been removed. It was unreachable, since
SweepMe! calls only semantic functions, and would have raised `AttributeError`
on `self.override_clock` if called, that attribute being set only by the Counter
driver's GUI parsing. Even repaired it would have been a no-op, because
`self.counter_pins` is `[]` and `set_pins_to_hs_counter()` returns immediately on
an empty list.

### SweepMe! and Python compatibility

The driver has to load the base class from a path, and the way to do that has
moved twice. The 2023-11-01 revision this came from used `imp.load_source`;
`imp` was removed from the standard library in **Python 3.12**. Upstream now
uses `pysweepme`'s own `load_source`; that symbol was only exported from the
`pysweepme` package at **v1.6.1.1**, and is absent from v1.5.8.4 and every
earlier release, including the whole 1.5.6 line that `run.ini` records.

Either choice alone therefore excludes one end of the range. `main.py` depends
on neither:

```python
try:
    from pysweepme import load_source          # pysweepme >= 1.6.1.1
except ImportError:
    ...                                        # local importlib equivalent
```

The fallback is the same handful of `importlib.machinery` calls `pysweepme`
itself uses, including the `sys.modules` registration the driver-name-qualified
base class load depends on. `importlib` has been stdlib since 3.4, so this works
on old and new SweepMe! alike and does not care whether `imp` exists.

Verified rather than assumed, on this hardware-free host — the vendored LJM
wrapper imports without `LabJackM.dll`, so everything up to GUI-parameter
parsing can be exercised:

| Environment | Result |
|---|---|
| Python 3.9.23 + real `pysweepme` 1.5.6.17 (the 1.5.6 line) | driver loads, 24/24 checks pass |
| Python 3.9.23 + real `pysweepme` 1.5.8.4 (newest on PyPI) | driver loads, 24/24 checks pass |
| Python 3.9.23 and 3.12.4, fallback exercised directly | 8/8 checks pass |

Under 1.5.6.17, `DeviceManager.get_main_py_path()` resolves this folder to
`main.py`, and the driver is confirmed to take the fallback branch rather than
`pysweepme._utils`. The 1.6.1.1+ branch is covered against a stub, since no
1.6.x release is published on PyPI.

Both suites live in [`tests/`](tests/README.md) and are committed, so this is
re-runnable after a SweepMe! upgrade or any change to the import block:

```bash
python tests/test_load_source_shim.py
python tests/test_driver_loads.py
```

The first needs only an interpreter; the second needs `pysweepme` and `numpy`,
and skips with a message if `pysweepme` is absent.

What is *not* covered anywhere: anything that talks to a LabJack. `connect()`,
`configure()`, `measure()` and the EF register writes need the native LJM
library and real hardware.

## Hardware self-test

`tests/` checks that the driver loads and that its GUI parsing and unit
labelling are right. It cannot check anything about a real device: that the range
and resolution registers take effect, that the resolution index buys any noise,
that a reading corresponds to a voltage at all. Two actions close that out.

| Action | Tier | Cabling | Drives anything? |
|---|---|---|---|
| `run_self_test` | 1 | **none** | **no** |
| `run_self_test_loopback` | 2 | jumper DAC0 → AIN0, optionally DAC1 → AIN1 | yes — DAC0, and DAC1 if jumpered |

Each writes a report to the `TEMP` folder and reports a pass count in a message
box. Each refuses rather than raising, and each restores every AIN range,
resolution and settling value it touched, plus both DACs.

**Restoring matters more here than on the counter driver.** Its `DIO_EF`
registers are acquisition scratch the driver rewrites before every measurement;
AIN range, resolution and settling are *user configuration* that persists in the
device, so a measurement following an unrestored self-test would silently inherit
whatever was left behind. Both DACs go back to the values they held on entry, not
to zero — zero is not a safe default if something was being driven deliberately.

### Running them: the end-of-run self-tests

The primary route to the tiers is two checkboxes under **End-of-run self-tests**
at the bottom of the Logger module, both unticked by default:
`Self-test tier 1 (no cabling)` and `Self-test tier 2 (DAC0 to AIN0 jumper)`.

Make the cabling, tick the tier, and start a short sequence (one point is
enough). The run measures as usual; then each ticked tier runs once, tier 1
first, in `deinitialize()`, on the run's own open handle. Each ends with its
usual pass-count message and report, and restores the AIN settings the run
configured.

- **Stop** skips them.
- **Untick tier 2 afterwards.** The checkboxes are saved with the sequence, so a
  tier left ticked runs again at the end of the next run, and tier 2 drives
  DAC0.
- The busy refusals still apply: tier 2 refuses if DAC0 or DAC1 is in
  `Analog read pins`.

**Why not the action buttons?** This was adopted from the SR400 driver. There,
on SweepMe! 1.5.7.9 (measured 2026-11-10), an action clicked outside a run ran
on a driver instance with neither a port name nor an open port, so it could not
reach the instrument. The same is expected here as an `open connection`
refusal — inferred, not yet observed on this driver. The two action buttons are
kept for versions that do hand an action the run's port.

### Tier 1 works because the T7 has internal references

It drives nothing and changes no pin direction, so it is safe on a rig you have
not re-cabled. It is still a real known-answer test, because two channels are
wired internally and brought out to no terminal:

- **`AIN15` is connected to GND.** A grounded channel reading ~0 V is the ADC's
  offset, measured with nothing plugged in and nothing external able to affect
  it.
- **`AIN14` is the die temperature sensor**, also readable as
  `TEMPERATURE_DEVICE_K`. A plausibility band, not a calibration — the T7 runs
  5–15 K above the room — but a reading near 0 K means the reference path is
  wrong, and that would corrupt every AIN reading too, since they share it.

The section with real physical content is **resolution index against measured
noise**. Repeated reads of the grounded channel measure the ADC's own noise, so a
higher index should be measurably *quieter* and measurably *slower*. Both are
checked, and the timing is the independent evidence: an index that changed
nothing would also cost nothing. If it is quiet-but-instant, the index is being
accepted and not acted on — which no single reading reveals.

Two more that are worth knowing:

- **Registers are read back after writing.** The device substitutes the nearest
  supported value rather than refusing, so a range that did not take is
  invisible — and it scales every reading on that channel.
- **DIO states come from the `DIO_DIRECTION` and `DIO_STATE` bitfields**, not
  from reading pins one by one. Reading a pin through the base class *switches it
  to input*, which would stop whatever it was driving. A test must not do that.

On a T4 the internal-reference sections are skipped, not failed: `AIN14`/`AIN15`
are T7-only.

### Tier 2 turns the device into its own voltage source

It probes for the jumper by stepping the DAC and watching the input follow.
Stepping is the point — a floating input can sit at any voltage, including one
that looks like a correct reading, so only a *change* proves the cable.

The probe asks **only whether the input responded**, deliberately not whether it
responded accurately. An earlier version required the response to be within 25 %
of the step, which meant a jumper that was present behind a half-gain fault got
reported as "no jumper" — sending you to check a cable that was fine while the
real fault went unnamed. Presence and accuracy are separate questions; the ladder
answers the second.

Then: a voltage ladder with a straight-line fit, so gain and offset are separated
rather than lumped into a residual; and **the same voltage read on two ranges**,
which is the check that the range register does anything. A range accepted but
not applied looks sane on the widest range and is wrong by the range ratio on any
other. With the optional second jumper, both channels are driven to opposite ends
and then swapped — a crossed pair passes one direction and fails the other, which
two independent readings would never show.

**Read tier 2's numbers as the DAC's, not the ADC's.** The DAC is the weaker half
of the loop: 12-bit over 0–5 V (1.22 mV/LSB) with percent-level absolute
accuracy, where the ADC on ±10 V resolves far finer. A gain error of a percent is
a normal DAC and is tolerated; a gain of 0.5 or 2.0 is a range or reference fault,
and that is what the bounds are set to catch.

What tier 2 still cannot do, stated rather than implied: **absolute accuracy.**
Both halves are the same device sharing one reference, so a reference error
cancels in this loop and is invisible. It also cannot reach the ranges below ±1 V
or any negative voltage, because the DAC is unipolar 0–5 V.

## Reference

- [T-series datasheet: digital IO](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/130-digital-io-t-series-datasheet/)
- [T-series datasheet: AIN extended features](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/141-ain-extended-features-t-series-datasheet/)
- [T-series datasheet: DIO extended features](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/132-dio-extended-features-t-series-datasheet/)
- [LJM error codes](https://labjack.com/pages/support/software/?doc=/software-driver/ljm-users-guide/error-codes/)
- [Upstream SweepMe! instrument drivers](https://github.com/SweepMe/instrument-drivers)
