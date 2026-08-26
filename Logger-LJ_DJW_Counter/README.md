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

## Streamed acquisition (in progress)

`measure()` currently reads by command-response and times the gate with
`time.sleep()`, which puts USB and OS scheduling jitter — 0.3–1 ms, with long
tails — directly into the rate. At a 1 s gate that is tolerable; at 0.1 s it is a
0.3–1 % error, and it is the dominant error term below ~100 kcps.

The replacement is hardware-clocked stream plus counter differencing: the
device's crystal triggers every scan, the counter free-runs, and the gate is
defined entirely by *which two scans get subtracted*. Host timing cannot enter
the measurement, and nothing is ever reset so there is no blind window.
Rationale and register-level detail in [docs/](../docs/).

Three modules are in place, with the driver still on the old path for now:

| Module | Contents |
|---|---|
| [`channels.py`](channels.py) | Per-channel dead-time and pin parameters, the 590A shaping scaling, and the derived ceilings and turnover rates |
| [`t7_stream.py`](t7_stream.py) | Pure arithmetic — 32-bit reconstruction, wrapped differences, gate extraction — plus `StreamCounter`: clock preamble, counter enable with read-back, channel switching, and `eStreamStart`/`eStreamRead` with the LJM module injected so it can be tested against a fake |
| [`loopback_selftest.py`](loopback_selftest.py) | PWM→counter loopback: pin/clock validation, the three test ladders, the teardown-and-rebuild PWM sequence, and the JSON calibration sidecar |

All three live here rather than in `Labjack_T_Series_BaseClass.py` deliberately.
SweepMe! loads a driver folder as a self-contained unit, so a module at the
repository root would simply not exist once the folder is copied into the
`Drivers` directory — and the base class stays byte-identical to upstream and to
the sibling ADC driver, which is worth keeping true.

Still to come: the dead-time correction layer with its nine per-gate columns, and
wiring `measure()` onto `StreamCounter`.

### Two channels, one at a time

Per [Communique 4](../docs/CLAUDE_CODE_CHANNELS.md), which governs τ, model and
pins over the earlier documents:

| | Channel A | Channel B |
|---|---|---|
| Detector | Hamamatsu H8259 counting head | Hamamatsu R7154 → ORTEC 590A |
| Pin | CIO0 / DIO16 | CIO1 / DIO17 |
| Model | type I | **type II — paralyzable, turns over** |
| τ | 55 / **67** / 80 ns | 800 / **1100** / 2200 ns |
| 1 % ceiling | ~800 kcps | **~14 kcps** |
| Loopback clock | Clock**2** | Clock**1** |

They differ by 16× in τ and ~56× in usable rate, and by model type, so they
cannot share correction parameters. Note the clock inversion — CIO0 is tested
with Clock2 and CIO1 with Clock1, because each counter is blocked by the *other*
16-bit clock.

Three things that bite, in order:

1. **The clock preamble is mandatory.** T7 firmware enables Clock0 by factory
   default and Clock0 blocks *both* CIO0 and CIO1, so without disabling it
   neither channel counts — with no error, just zeros. `configure_counter()`
   runs the preamble first and then reads `DIO#_EF_ENABLE` back, because a clock
   conflict fails at enable time and is otherwise silent.
2. **Do not 50 Ω terminate channel A at the T7.** The H8259 gives +2.0 V into
   50 Ω against a ~2.1 V threshold, so a terminated pulse sits at or below
   threshold — amplitude-dependent loss that no dead-time model can describe.
   Leave it open; the far end sees ~4 V, within the T7's 5 V tolerance.
3. **τ_B tracks the 590A shaping switch** (`τ_B ≈ 2.2 × shaping`). `channels.py`
   makes the shaping a required argument for channel B and refuses to default
   it, because a silently wrong τ_B by a factor of 3 is the likeliest long-term
   data-quality failure here.

### What the loopback test is actually worth

Less than its headline suggests for τ, and more than its headline suggests
overall.

The stated benefit is δτ ±32 → ±13 ns, lifting the 1 % ceiling to ~800 kcps. But
channel A is *already* at ±12.5 ns from datasheet reasoning alone — 30 ns module
pulse plus a 25–50 ns T7 re-arm — so there is little τ left to win, and channel B
is dominated by the amplifier, which the loopback cannot see at all.

Its real prize is **`min_high`**: finding out whether the H8259's 30 ns pulses
are countable at all. The T7's minimum countable high time is unpublished and
estimated at 25–50 ns. If it lands above 30 ns, channel A loses counts in a
width-dependent, non-Poissonian way that no correction repairs. Communique 4
calls this the single highest-value measurement in the project. If
`min_high > 10 ns`, insert a non-retriggerable 74HC221 one-shot at ~100 ns near
the T7: τ_A becomes ~110 ns, type I by construction, and the ceiling moves to
~500 kcps — a modest price for removing an unmodellable failure mode.

There is also a contingency in the `min_low` half. `tau_max` uses the measured
re-arm time while `tau_min` keeps the 25 ns synchroniser floor — correct, because
the loopback drives an FIO output (≈550 Ω) into a CIO input (≈180 Ω) and so reads
~3× slower than a real 50 Ω driver, making the measurement an upper bound. But it
means the band is `(min_low + 35) − 35`:

| Measured `min_low` | Resulting δτ | Verdict |
|---|---|---|
| 25 ns (at the floor) | ±12.5 ns | the advertised result |
| 37.5 ns | ±18.8 ns | still worthwhile |
| 50 ns | ±25 ns | no better than the datasheet prior |
| ≥ 90 ns | ≥ ±32.5 ns | worse than not calibrating |

So keep the jumper genuinely short, and if `min_low` comes back large, don't seed
τ from it — either shorten the lead and re-run, or run Test 8 (capacitor loading)
to separate the synchroniser from the RC and get a real number rather than a
bound.

Run the full ladder set on **channel A only**. Channel B needs just Tests 1–3
(plumbing, gate scaling, rollover) to confirm the acquisition path; its
microsecond dead time makes the T7's nanosecond limits irrelevant. The test is an
**offline maintenance action** — it needs a clock that blocks the other counter,
so `validate()` refuses to run while another counter is enabled.

## Tests

No LabJack hardware and no `LabJackM.dll` needed — the vendored wrapper imports
without them. Base class methods that reach the device are stubbed where a test
needs to inspect what they were passed, and `StreamCounter` takes a fake LJM that
records writes and serves synthetic scans.

```bash
python tests/test_load_source_shim.py
python tests/test_driver_loads.py
python tests/test_channels.py
python tests/test_t7_stream.py
python tests/test_loopback_selftest.py
```

8, 27, 59, 86 and 104 checks. Between them: the `load_source` shim on both
pysweepme generations; module loading; every GUI field; unit labelling in both
modes; the `CIO`→`DIO` translation leaving columns alone; the Hz arithmetic;
every per-channel τ, model, pin and clock asserted against Communique 4, with
the ceilings and turnover rates recomputed; the 590A shaping scaling and its
refusal to be defaulted; 32-bit reconstruction and rollover for both the counter
and `CORE_TIMER`; gate extraction including the carried boundary scan across
successive reads; timing fault and dummy-sample detection; the clock preamble
ordering and the read-back that catches a silent clock conflict; the channel
switch tearing down the outgoing counter and discarding straddling gates; the
counter and PWM register orderings that throw if written wrong; the ladder values
checked against the tables in `docs/CLAUDE_CODE_LOOPBACK_TEST.md`; and the
sidecar's refusal to seed τ from a run whose device, pins or cable differ.

Not covered: anything that talks to a LabJack. `connect()`, the real
`read_counter_pins()`, `eStreamStart` onward, and every EF register access need
the native library and hardware. Passing means the driver loads, and computes
correctly against known inputs — not that it counts correctly.
