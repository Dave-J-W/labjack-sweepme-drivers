# Communique 3 — PWM → Counter Loopback Self-Test

**Purpose.** Validate the whole acquisition chain and *measure* the terms currently estimated
in the τ budget, using only the T7 and one jumper wire. Source and gate share the same 80 MHz
crystal, so expected counts are an exact integer — there are no statistics to fight.

**This is an offline maintenance action, not a runtime feature.** Run it with the PMT cable
disconnected from the counter terminal and no measurement in progress. It needs a DIO_EF clock,
which conflicts with one of the counters, so nothing else should be counting while it runs.

**What it yields**

| Output | Replaces in the τ budget | Effect |
|---|---|---|
| `min_high_ns` | front-end RC recovery estimate | tells you whether your PMT's native pulse width will even be counted |
| `min_low_ns` | counter re-arm (25–50 ns estimate) | this *is* the counter's contribution to τ |
| `min_period_ns` | consistency check on the above two | |
| plumbing/gate checks | — | catches 32-bit reconstruction, rollover, and gate-length bugs |

After a successful run, `tau_unknown` collapses from ±32 ns to roughly ±13 ns (only the
discriminator's pulse-pair resolution remains unknown), which moves the 1 % accuracy ceiling
from ~308 kcps to ~800 kcps.

---

## 1. Pin selection — user-configurable, with validation

Both pins are user parameters. Neither list overlaps, so the pins can never collide, but the
**clock resources can**, and that must be validated before writing anything.

```python
PWM_CAPABLE_T7     = {0, 2, 3, 4, 5}        # FIO0, FIO2..FIO5 — DIO_EF_INDEX 0
COUNTER_CAPABLE_T7 = {16, 17, 18, 19}       # CIO0..CIO3 — DIO_EF_INDEX 7
```

PWM Out requires a clock source; the high-speed counter does not
(`DIO#_EF_CLOCK_SOURCE: not used`). But each hardware counter shares silicon with specific
clocks:

| Counter pin | Blocked by | Clock usable for PWM | Stream OK? |
|---|---|---|---|
| DIO16 / CIO0 | Clock0, Clock1 | **Clock2 only** (16-bit) | yes |
| DIO17 / CIO1 | Clock0, Clock2 | **Clock1 only** (16-bit) | yes |
| **DIO18 / CIO2** | nothing | **any — use Clock0** (32-bit) | yes |
| DIO19 / CIO3 | stream mode | any | **no — command-response only** |

```python
def resolve_clock(counter_dio):
    if counter_dio == 16: return 2          # Clock0 and Clock1 must stay disabled
    if counter_dio == 17: return 1          # Clock0 and Clock2 must stay disabled
    if counter_dio in (18, 19): return 0
    raise ValueError("not a T7 high-speed counter pin")

def validate(pwm_dio, counter_dio, use_stream):
    if pwm_dio not in PWM_CAPABLE_T7:
        raise ValueError(f"DIO{pwm_dio} cannot do PWM Out on a T7; use one of {sorted(PWM_CAPABLE_T7)}")
    if counter_dio not in COUNTER_CAPABLE_T7:
        raise ValueError(f"DIO{counter_dio} has no high-speed counter; use one of {sorted(COUNTER_CAPABLE_T7)}")
    if counter_dio == 19 and use_stream:
        raise ValueError("CIO3's counter is consumed by stream mode — pick CIO2, or run this test "
                         "in command-response mode with CORE_TIMER in the same packet")
    clk = resolve_clock(counter_dio)
    if clk != 0:
        info(f"DIO{counter_dio} forces Clock{clk} (16-bit, ROLL <= 65535) — "
             f"ample, every ladder below uses ROLL <= 8000.")
    if other_counter_enabled():
        raise RuntimeError(f"Clock{clk} will block another enabled counter. Disable all "
                           f"DIO_EF except DIO{counter_dio} before running the self-test.")
    return clk
```

Clock0 consumes the full 32-bit timer; Clock1 and Clock2 are its two 16-bit halves, so **Clock0
is mutually exclusive with Clock1/Clock2**. Explicitly write `DIO_EF_CLOCK#_ENABLE = 0` for the
two clocks you are not using before enabling the one you are — and check the returned error
rather than assuming, since a stale power-up default is the most common cause of a silent
failure here. Clock0's factory default is **enabled**, and it blocks both CIO0 and CIO1.

Defaults for this installation (per Communique 4): `pwm_dio = 0` (FIO0, on the screw terminals —
easiest jumper), `counter_dio = 16` for channel A with `clock = 2`, or `counter_dio = 17` for
channel B with `clock = 1`. Note the inversion — CIO0 is tested with Clock2 and CIO1 with
Clock1, because each counter is blocked by the *other* 16-bit clock.

Channel B (R7154 → 590A, τ ≈ 1.1 µs) has no need for this test: its dead time is set by the
amplifier's microsecond shaping, and the T7's nanosecond-scale limits are irrelevant there. Run
the full ladder set on **channel A only**; on channel B run just Tests 1–3 (plumbing, gate
scaling, rollover) to confirm the acquisition path.

---

## 2. Signal-path caveat — read before interpreting results

The loopback drives a T7 FIO output (≈550 Ω series) into a T7 CIO input (≈180 Ω series), so the
edge sees ≈730 Ω into the pin capacitance. A real 50 Ω line driver sees ≈230 Ω. The loopback is
therefore **~3× slower than the production path**:

| Added C at counter pin | RC term, loopback (730 Ω) | RC term, real driver (230 Ω) |
|---|---|---|
| 0 (short jumper, ~30 pF) | 22 ns | 7 ns |
| 100 pF | 96 ns | 30 ns |
| 470 pF | 369 ns | 116 ns |
| 1000 pF | 761 ns | 240 ns |

(Threshold-crossing time = `R·C·ln(V_drive/(V_drive − V_IH))` = 1.012·RC for 3.3 V into a 2.1 V
threshold.)

**Consequence:** treat `min_high_ns` and `min_low_ns` as **conservative upper bounds**. Set
`tau_max` from them; keep `tau_min` at the pure-synchronizer floor (~25 ns). Do not report the
loopback number as *the* dead time. Test 8 below separates the two contributions if you want a
real value rather than a bound.

Also note the loopback measures the **round trip**: at very small `CONFIG_A` the T7's own output
stage may fail to produce a full-swing pulse before the input stage even sees it. A failure
cannot be attributed to input or output — which is fine for a bound, not for attribution.

---

## 3. Safe PWM reconfiguration (this is where sweeps break)

`DIO_EF_CLOCK#_ROLL_VALUE` takes up to one PWM period to load, and writing `CONFIG_A` greater
than the not-yet-updated roll value throws **error 2565 `EF_VALUE_GREATER_THAN_PERIOD`**. For a
sweep, do not try to be clever with glitch-free updates — tear down and rebuild every point:

```python
def set_pwm(pwm_dio, clk, divisor, roll, config_a):
    assert 1 <= config_a < roll
    write(f"DIO{pwm_dio}_EF_ENABLE", 0)
    write(f"DIO_EF_CLOCK{clk}_ENABLE", 0)
    write(f"DIO_EF_CLOCK{clk}_DIVISOR", divisor)        # 1,2,4,8,16,32,64,256
    write(f"DIO_EF_CLOCK{clk}_ROLL_VALUE", roll)
    write(f"DIO_EF_CLOCK{clk}_ENABLE", 1)
    write(f"DIO{pwm_dio}_EF_INDEX", 0)                  # PWM Out
    write(f"DIO{pwm_dio}_EF_CLOCK_SOURCE", clk)         # formerly _OPTIONS
    write(f"DIO{pwm_dio}_EF_CONFIG_A", config_a)
    write(f"DIO{pwm_dio}_EF_ENABLE", 1)
```

* `DIO#_EF_INDEX` may only be written while `DIO#_EF_ENABLE = 0`.
* Leave the test's own stream **running** across the whole sweep and reconfigure the PWM by
  command-response between points rather than restarting the stream each time; C-R is permitted
  during stream (only analog inputs are blocked). This exercises the exact production code path.
* After each `set_pwm`, wait ≥ 5 ms, then **discard the next 2 gates** before measuring.
* Geometry reminder: PWM sets the line HIGH at clock count 0 and LOW at `CONFIG_A`, so
  `high = CONFIG_A·tick`, `low = (ROLL − CONFIG_A)·tick`, `f = 80e6/(DIVISOR·ROLL)`, and there
  is **exactly one rising edge per period regardless of duty cycle**. That last point is what
  makes the width sweeps clean: expected counts never change.

Metric for every point: `R = counts_measured / counts_expected`, with
`counts_expected = f_actual · dt_s` where `f_actual = 80e6/(DIVISOR·ROLL)` and `dt_s` comes
from `CORE_TIMER`. Tolerance is `±1 count` from gate/PWM phase — nothing else.

---

## 4. Test ladders (exact register values, DIVISOR = 1, tick = 12.5 ns)

### Test 1 — Plumbing. `ROLL=800, CONFIG_A=400` → 100 kHz, 50 % duty.
Expect exactly **10 000 counts** per 0.1 s gate, ±1. Validates counter enable, stream
differencing, `STREAM_DATA_CAPTURE_16` reconstruction, and gate length in one shot.
A result of ~0 means wrong pin or clock conflict; ~5000 or ~20000 means the 32-bit
recombination is wrong; drifting by a fixed fraction means you used the requested scan rate
instead of `ScanRate_actual`.

### Test 2 — Gate scaling. Same PWM, gates of 0.01 / 0.1 / 1 / 10 s.
Expect 1 000 / 10 000 / 100 000 / 1 000 000 ±1. Validates `scans_per_gate` arithmetic.

### Test 3 — Rollover. Same PWM, run ≥ 200 s continuously.
`CORE_TIMER` wraps every 107.4 s at 40 MHz, so this exercises the modular-difference path for
real. Any single gate that deviates by more than ±1 count is a rollover bug. (Counter rollover
at 2^32 needs ~12 h at 100 kHz — cover that with a unit test on synthetic arrays instead.)

Since `CORE_TIMER` is a fault *check* rather than the source of `dt` (Communique 2), a rollover
bug here shows up as a spurious `TIMING_FAULT` roughly every 107 s, not as a corrupted gate. Run
this test once to confirm the check is clean; it is a nuisance-suppression test, not a
data-integrity test, so it is lower priority than Tests 1 and 2.

### Test 4 — Frequency sweep → `min_period_ns`. 50 % duty.

| ROLL | CONFIG_A | f_actual | high | low | counts/0.1 s |
|---|---|---|---|---|---|
| 8000 | 4000 | 10 kHz | 50 µs | 50 µs | 1 000 |
| 800 | 400 | 100 kHz | 5 µs | 5 µs | 10 000 |
| 80 | 40 | 1 MHz | 500 ns | 500 ns | 100 000 |
| 40 | 20 | 2 MHz | 250 ns | 250 ns | 200 000 |
| 16 | 8 | 5 MHz | 100 ns | 100 ns | 500 000 |
| 10 | 5 | 8 MHz | 62.5 ns | 62.5 ns | 800 000 |
| 8 | 4 | 10 MHz | 50 ns | 50 ns | 1 000 000 |
| 5 | 2 | 16 MHz | 25 ns | 37.5 ns | 1 600 000 |
| 4 | 2 | 20 MHz | 25 ns | 25 ns | 2 000 000 |
| 2 | 1 | 40 MHz | 12.5 ns | 12.5 ns | 4 000 000 |

Report the smallest period with `R ≥ 0.999` and with `R ≥ 0.99`.

### Test 5 — High-time sweep → `min_high_ns`. **The important one.**
Fix `ROLL = 8000` (10 kHz, so the low time is always ~100 µs and cannot be the limit) and walk
`CONFIG_A` down. Expected counts are **1 000 per 0.1 s gate at every point**.

`CONFIG_A` ∈ {800, 400, 200, 100, 80, 64, 48, 32, 24, 16, 12, 8, 6, 4, 3, 2, 1}
→ high time = {10 µs, 5 µs, 2.5 µs, 1.25 µs, 1 µs, 800, 600, 400, 300, 200, 150, 100, 75, 50,
37.5, 25, 12.5 ns}

`min_high_ns` = smallest high time with `R ≥ 0.999`. **Then require the production shaped pulse
width `W ≥ 3 × min_high_ns`** — at exactly `min_high` the pulse only just crosses threshold, so
detection becomes amplitude-dependent and no dead-time model applies at all.

Run this test **twice**: once with a short jumper, once with the production cable in place. The
difference is the cable's capacitive penalty, and it is often the largest single term.

### Test 6 — Low-time sweep → `min_low_ns` (the counter's re-arm time).
Fix `CONFIG_A = 16` (200 ns high — comfortably above `min_high` for any sane result) and shrink
the period so the *gap* shrinks:

| ROLL | low time | f_actual | counts/0.1 s |
|---|---|---|---|
| 8000 | 99.8 µs | 10 kHz | 1 000 |
| 800 | 9.8 µs | 100 kHz | 10 000 |
| 200 | 2.3 µs | 400 kHz | 40 000 |
| 100 | 1.05 µs | 800 kHz | 80 000 |
| 64 | 600 ns | 1.25 MHz | 125 000 |
| 48 | 400 ns | 1.667 MHz | 166 667 |
| 40 | 300 ns | 2 MHz | 200 000 |
| 36 | 250 ns | 2.222 MHz | 222 222 |
| 32 | 200 ns | 2.5 MHz | 250 000 |
| 28 | 150 ns | 2.857 MHz | 285 714 |
| 24 | 100 ns | 3.333 MHz | 333 333 |
| 22 | 75 ns | 3.636 MHz | 363 636 |
| 20 | 50 ns | 4 MHz | 400 000 |
| 18 | 25 ns | 4.444 MHz | 444 444 |

`min_low_ns` = smallest low time with `R ≥ 0.999`. **This is the quantity that enters τ**: with a
shaped pulse of width `W`, the counter needs a gap of `min_low` before it will see the next
pulse, so `τ ≈ W + min_low + (discriminator pair resolution)`.

Consistency check: `min_high + min_low ≈ min_period` from Test 4, within one tick. If they
disagree badly, something is duty-cycle dependent — suspect ringing.

### Test 7 — Extra-edge / ringing check. Runs for free on every point above.
Any `R > 1 + 1/counts_expected` means **double counting**. With an internal PWM source the only
plausible cause is reflection or coupling on the jumper. Fix with a short lead or a small RC at
the counter pin (LabJack's own suggestion for this failure mode). This matters because double
counting looks like *negative* dead time — a super-linear response that no correction model can
represent, so the driver must detect it rather than fit it.

### Test 8 — Optional: separate the synchronizer from the RC.
Repeat Test 5 with a known capacitor from the counter pin to GND: C_added ∈ {0, 100, 470,
1000 pF}. Fit

```
min_high(C) = t_sync + 1.012 · R_eff · (C_added + C_stray)
```

Slope gives `R_eff` (expect ~730 Ω for the loopback), intercept gives `t_sync`, the irreducible
counter synchronizer time. Then scale to the production path with `R_eff → 230 Ω` and the real
cable capacitance. This is the only way to get a genuine τ rather than an upper bound without
an external pulse generator, and it takes four repeats of one ladder.

---

## 5. Output artifact

Write a JSON sidecar next to the driver config; the driver reads it at startup and, if present
and matching the current device serial + pin assignment, uses it to seed the τ bounds.

```json
{
  "schema": "t7_loopback_selftest/1",
  "timestamp_utc": "...",
  "device": {"serial": 0, "firmware": "1.0xxx", "model": "T7"},
  "pins": {"pwm_dio": 0, "counter_dio": 18, "clock": 0},
  "cable": "short_jumper | production",
  "stream": {"scan_rate_requested": 1000.0, "scan_rate_actual": 1000.0,
             "scans_per_gate": 100, "gate_s_measured": 0.1000000},
  "tests": {
    "plumbing":      {"expected": 10000, "measured": 10000, "pass": true},
    "gate_scaling":  {"pass": true, "worst_abs_error_counts": 1},
    "rollover":      {"duration_s": 210, "core_timer_wraps": 1, "pass": true},
    "extra_edges":   {"max_ratio": 1.00002, "pass": true}
  },
  "measured": {
    "min_period_ns": 0.0,
    "min_high_ns": 0.0,
    "min_low_ns": 0.0,
    "sweep_raw": [{"roll": 0, "config_a": 0, "f_hz": 0.0,
                   "high_ns": 0.0, "low_ns": 0.0,
                   "expected": 0, "measured": 0, "ratio": 0.0}]
  },
  "recommendations": {
    "tau_unknown_min_ns": 25.0,
    "tau_unknown_nom_ns": 0.0,
    "tau_unknown_max_ns": 0.0,
    "min_shaped_pulse_width_ns": 0.0,
    "note": "loopback source impedance ~730 ohm vs ~230 ohm for a real 50 ohm driver; "
            "min_high/min_low are conservative upper bounds"
  }
}
```

Mapping into the driver's τ parameters (from Communique 2):

```
tau_nom = W + min_low_ns + 20 ns        # 20 ns = assumed discriminator pair resolution
tau_min = W + 25 ns      + 10 ns        # synchronizer floor + best-case discriminator
tau_max = W + min_low_ns + 35 ns
```

If Test 8 was run, replace `min_low_ns` with the scaled value and drop `tau_max` accordingly.

**Refuse to seed τ from a run whose `pins`, `cable`, or `device.serial` differ from the current
configuration.** A τ measured on a short jumper and applied to a 6 ft coax installation is
worse than no calibration at all, because it biases confidently in the wrong direction.

---

## 6. Failure triage

| Symptom | Likely cause |
|---|---|
| counts ≈ 0 everywhere | jumper missing; wrong `counter_dio`; clock conflict (CIO0/CIO1 with Clock0 enabled) |
| error 2565 during sweep | `CONFIG_A` written before `ROLL_VALUE` settled — use the teardown/rebuild sequence |
| `EF_PIN_TYPE_MISMATCH` | `pwm_dio` not in {0,2,3,4,5}, or `counter_dio` not in {16..19} |
| error on `DIO#_EF_INDEX` write | wrote it while `ENABLE = 1` |
| counts exactly ½ or 2× expected | 32-bit LSW/MSW recombination wrong, or `STREAM_DATA_CAPTURE_16` misplaced in the scan list |
| counts high by a constant ppm | used requested scan rate rather than `ScanRate_actual` |
| `R > 1` | ringing / double counting on the jumper |
| `min_high` implausibly large (> 200 ns) | long or capacitive jumper; retry with a 2 in. wire before believing it |
| single gate wildly wrong every ~107 s | `CORE_TIMER` rollover not handled |
| sporadic `-9999` in the data | device buffer overflow — increase `STREAM_BUFFER_SIZE_BYTES` or `ScansPerRead` |

---

## 7. References

* PWM Out — T7 pins DIO0/2/3/4/5, index 0, `CONFIG_A` semantics, error 2565, glitch-free update rules: <https://support.labjack.com/docs/13-2-2-pwm-out-t-series-datasheet>
* EF Clock Source — 80 MHz core, valid divisors, Clock0 32-bit vs Clock1/2 16-bit: <https://support.labjack.com/docs/13-2-1-ef-clock-source-t-series-datasheet>
* High-Speed Counter — pins, index 7, clock-resource conflicts, stream owns CounterD: <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>
* Stream mode — 32-bit registers and `STREAM_DATA_CAPTURE_16`: <https://support.labjack.com/docs/3-2-stream-mode-t-series-datasheet>
* Digital I/O — thresholds ~0.9 V / ~2.1 V, FIO ≈550 Ω vs EIO/CIO/MIO ≈180 Ω: <https://support.labjack.com/docs/13-0-digital-i-o-t-series-datasheet>, <https://support.labjack.com/docs/a-2-digital-i-o-t-series-datasheet>
* Extra-edge diagnosis and RC filtering advice: <https://support.labjack.com/docs/configuring-reading-frequency>
