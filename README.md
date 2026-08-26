# Logger-LJ_ADC_DJW

A [SweepMe!](https://sweep-me.net) **Logger** driver for reading analog (AIN) and
digital (DIO) inputs on LabJack T-series DAQ hardware (T4 / T7).

Derived from the SweepMe! GmbH LabJack T-series driver dated 2023-11-01, with
local modifications (DJW). MIT licensed — see `license.txt`.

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

## Layout

| Path | Purpose |
|---|---|
| `main.py` | Driver entry point — the `Device` class SweepMe! instantiates |
| `Logger-LJ_ADC_DJW.py` | Byte-identical copy of `main.py` (see note below) |
| `Labjack_T_Series_BaseClass.py` | `LabjackBaseClass` — LJM session handling, pin IO, EF and counter setup |
| `ljm_constants_wrapped.py` | Pin-name tables, EF function descriptors, per-model pin maps |
| `html_docu.py` | The HTML description string shown in the SweepMe! GUI |
| `libs/labjack/ljm/` | Vendored LabJack LJM Python wrapper (`labjack-ljm==1.21.0`), bundled so the driver folder is self-contained |
| `examples/test.py` | Standalone `pysweepme` usage example, no SweepMe! GUI needed |
| `run.ini` | SweepMe! version metadata |

The base class is loaded under a driver-name-qualified module name
(`imp.load_source(driver_name + ".BaseClass", ...)`) so that several LabJack
drivers installed side by side can carry different base class versions without
clobbering each other.

## Requirements

1. **LabJack LJM software** must be installed on the host before first run — the
   bundled Python wrapper is only a wrapper, the native LJM library is not
   included. [Installer downloads](https://labjack.com/pages/support?doc=/software-driver/installer-downloads/ljm-software-installers-t4-t7-digit/)
2. SweepMe! (for GUI use), or `pip install pysweepme` (for scripted use).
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

## Notes on the current state

Recorded here rather than silently fixed:

- `main.py` and `Logger-LJ_ADC_DJW.py` are byte-identical. SweepMe! loads
  `main.py`; the folder-named copy is redundant and will drift out of sync the
  first time only one of them is edited.
- The header comment in both reads `# Type: Switch`, but this is a Logger
  driver (it implements `measure()` / `call()`, not switch semantics).
- `Device.configure_counter()` reads `self.override_clock`, which is never
  assigned in either this class or the base class — calling it as written would
  raise `AttributeError`. `self.counter_pins` does exist (base class,
  initialised to `[]`), and the counter machinery itself
  (`set_pins_to_hs_counter`, `read_counter_pins`) is present and used by other
  drivers built on the same base class.
- Thermocouple EF modes are rejected for non-T7 models at parse time.

## Reference

- [T-series datasheet: digital IO](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/130-digital-io-t-series-datasheet/)
- [T-series datasheet: AIN extended features](https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/141-ain-extended-features-t-series-datasheet/)
- [LJM error codes](https://labjack.com/pages/support/software/?doc=/software-driver/ljm-users-guide/error-codes/)
