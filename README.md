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
| `libs/labjack/ljm/` | Vendored LabJack LJM Python wrapper (`labjack-ljm==1.21.0`), bundled so the driver folder is self-contained |
| `examples/test.py` | Standalone `pysweepme` usage example, no SweepMe! GUI needed |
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
2. **`pysweepme >= 1.6.1.1`**, or a SweepMe! release bundling it. `main.py` uses
   `from pysweepme import load_source`, and that symbol was first exported from
   the `pysweepme` package at v1.6.1.1 — it is absent from v1.5.8.4 and earlier.
   See [Python version floor](#python-version-floor) below, because `run.ini`
   records testing against an older SweepMe! than that.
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

`Labjack_T_Series_BaseClass.py` and `ljm_constants_wrapped.py` are byte-identical
to the upstream `Logger-Labjack_T-Series-ADC` driver. All local change is in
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

### Python version floor

`run.ini` records `version = 1.5.6.30`, and the `__pycache__` artefacts were
built by CPython 3.9 — that is, this folder was last actually run under a
SweepMe! older than the `pysweepme >= 1.6.1.1` that `main.py` now requires.

The 2023-11-01 revision this driver came from used `imp.load_source`, which
works on Python 3.9 but was removed from the standard library in Python 3.12.
Upstream replaced it with `pysweepme`'s own `load_source`, and this driver now
follows suit. If the SweepMe! install here is still on the 1.5.x line, that
import will fail; the fix is to upgrade SweepMe!, or failing that to revert the
two import lines to `imp`.

## Reference

- [T-series datasheet: digital IO](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/130-digital-io-t-series-datasheet/)
- [T-series datasheet: AIN extended features](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/141-ain-extended-features-t-series-datasheet/)
- [T-series datasheet: DIO extended features](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/132-dio-extended-features-t-series-datasheet/)
- [LJM error codes](https://labjack.com/pages/support/software/?doc=/software-driver/ljm-users-guide/error-codes/)
- [Upstream SweepMe! instrument drivers](https://github.com/SweepMe/instrument-drivers)
