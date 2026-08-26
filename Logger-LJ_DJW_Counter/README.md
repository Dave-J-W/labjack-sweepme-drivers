# Logger-LJ_DJW_Counter

A [SweepMe!](https://sweep-me.net) **Logger** driver for the high-speed counter
pins on LabJack T-series DAQ hardware (T4 / T7), with optional conversion of
counts to a rate in Hz.

Derived from the SweepMe! GmbH `Logger-Labjack_T-Series-Counter` driver, with
local modifications (DJW). MIT licensed — see `license.txt`.

## What it does

Configures the selected pins to the LabJack high-speed counter (DIO EF index 7),
then on each measurement reads every counter, waits the gate time, reads them
again, and reports the difference. Reading before and after rather than
read-and-reset is what avoids losing the counts that fall in the ~30 µs bus
round-trip.

GUI fields:

| Field | Meaning |
|---|---|
| `Counter read pins` | Pins to count on, e.g. `CIO0` or `CIO0, CIO1` |
| `Count time s` | Gate time. `measure()` blocks for this long |
| `Correct counting to Hz` | Divide by the gate time to report a rate rather than a total |
| `Bus time correction in s` | Allowance for the two bus round-trips, default 30 µs |
| `Override clock` | Free a conflicting DIO_EF clock rather than failing — see below |

Devices are addressed by serial number via the port string (`T4:SN440017833`),
so multiple LabJacks on one host are unambiguous.

## Counts, rates, and the gate time

With `Correct counting to Hz` set, `measure()` divides the count by
`Count time s` and the columns are labelled `Hz`. Unset, the raw count is
reported with a blank unit.

Dividing by `Count time s` rather than by `Count time s - Bus time correction`
is deliberate and correct. The base class sleeps for the *difference*, on the
premise that the two bus round-trips consume the remainder, so the interval
actually spanned by the two reads is `Count time s`. The bus correction is
already accounted for by the time the count arrives here.

That does mean the accuracy of a reported rate rests on the bus correction being
about right for your host. If you need rates to be trustworthy at short gate
times, measure the round-trip on your own machine rather than keeping the 30 µs
default.

## Override clock

The high-speed counter contends with the DIO_EF clocks. Per
`CLOCK_DISABLE_FOR_COUNTER`, on both T4 and T7 `CIO0`/`DIO16` clash with CLOCK1
and `CIO1`/`DIO17` clash with CLOCK2.

- **Set** (the default): the base class reads `DIO_EF_CLOCK0_ENABLE` and the
  pin's conflicting clock register, writes 0 to whichever is enabled, and prints
  a warning.
- **Unset**: the clocks are left alone and the counter EF write fails with an
  LJM error instead.

So it is a "clobber the clock, or refuse to configure" switch, defaulting to
clobber. Leave it set unless something else on the device is relying on those
clocks, in which case you want the error.

Counter pin names are translated before use: `CIOx` is not accepted by the
counter and EF pin-set commands, so `EF_DIO_NAMES` maps `CIO0`–`CIO3` to
`DIO16`–`DIO19`. Your chosen names are what appear as data columns; the
translation happens in `configure()` and does not leak into the column headers.

## Requirements

1. **LabJack LJM software** installed on the host — the bundled Python wrapper
   under `libs/` is only a wrapper.
   [Installer downloads](https://labjack.com/pages/support?doc=/software-driver/installer-downloads/ljm-software-installers-t4-t7-digit/)
2. **SweepMe! 1.5.6 or newer** (equivalently `pysweepme` 1.5.6.x or newer).
   No upper bound — see [compatibility](#sweepme-and-python-compatibility).
3. `numpy`.

## Divergence from upstream

`Labjack_T_Series_BaseClass.py`, `ljm_constants_wrapped.py` and `libs/` are
byte-identical to upstream, and to the sibling
[`Logger-LJ_ADC_DJW`](../Logger-LJ_ADC_DJW/) driver. **Change them in both or
say why not** — see the [root README](../README.md#the-shared-files).

All local change is in `main.py`:

- **`Correct counting to Hz`**, the substantive addition: a checkbox that turns
  the count into a rate.
- Default counter pin `CIO0` rather than upstream's `CIO1, CIO2`, and shortname
  `LJ Counter` rather than `Labjack Tx Counter`.
- `# Type: Logger` in place of upstream's `# Type: Switch`, and the same
  correction in the class docstring. That header is unreliable upstream in both
  directions — `Switch-PC_Midi` and `Switch-Keithley_2700` both declare
  `# Type: Logger` — so treat it as documentation, not as something the loader
  reads. The folder prefix picks the module, and `measure()`/`call()` are Logger
  semantics.
- The `load_source` shim described below.

Two things fixed after the initial import, both worth knowing about if you have
data recorded with the earlier version:

- **Rates were labelled as if they were counts.** `self.units` was set to `[""]`
  before `Correct counting to Hz` had been parsed, so with the box ticked the
  values were divided but the unit column stayed blank — nothing in a saved file
  distinguished a rate from a total. Units are now `Hz` or `""` to match.
- `self.variables` was an alias of `self.counter_pins` rather than a copy. It
  happened to behave, because `configure()` rebinds rather than mutates, but an
  in-place edit there would have silently renamed the columns to `DIO16`-style
  names. It is a copy now, and a test pins that down.

### SweepMe! and Python compatibility

The driver loads its base class from a path, and the supported way to do that
has moved twice. The revision this came from used `imp.load_source`; `imp` was
removed from the standard library in **Python 3.12**. Upstream now uses
`pysweepme`'s own `load_source`; that was only exported from the `pysweepme`
package at **v1.6.1.1**, and is absent from v1.5.8.4 and everything earlier,
including the whole 1.5.6 line that `run.ini` records.

Either choice alone excludes one end of the range, so `main.py` depends on
neither — it prefers `pysweepme.load_source` when present and otherwise carries
a local `importlib` equivalent, including the `sys.modules` registration the
driver-qualified base class load needs. Identical to the sibling driver's shim.

## Tests

No LabJack hardware and no `LabJackM.dll` needed — the vendored wrapper imports
without them, and the two base class methods that reach the device are stubbed
where a test needs to inspect what they were passed.

```bash
python tests/test_load_source_shim.py
python tests/test_driver_loads.py
```

8 and 27 checks. Between them they cover the shim on both pysweepme
generations, module loading, every GUI field, unit labelling in both modes, the
empty-pin-list guard, the `CIO`→`DIO` translation leaving columns alone, and the
Hz arithmetic in `measure()`.

Not covered: anything that talks to a LabJack. `connect()`, the counter EF
register writes, and the real `read_counter_pins()` need the native library and
hardware. Passing means the driver loads and computes correctly, not that it
counts correctly.
