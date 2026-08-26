# Communique 8 — Implementing the Re-Arm Measurement

Clarifying Test 6 of Communique 3, because the way it was written invites two bugs and measures a
decomposed quantity when what you want is the composite one.

## 1. Reframe: don't measure "re-arm". Measure τ_A directly.

"Re-arm time" is an inferred internal quantity. What the driver needs is **τ_A: the minimum period
the counter can follow when fed pulses of the module's actual width (30 ns).** That is measurable
end to end with no decomposition and no model:

```
fix the HIGH time at the module's pulse width
shrink the PERIOD until counts stop tracking the PWM frequency
tau_A = the shortest period that still tracks
```

If you later want the re-arm number for a report, it is `τ_A − 30 ns`. But nothing in the driver
uses it, so don't build the measurement around it.

## 2. PWM geometry — the two facts that cause bugs

```
tick      = DIVISOR/80e6                       DIVISOR=1 -> 12.5 ns, the finest available
high time = CONFIG_A * tick
low  time = (ROLL - CONFIG_A) * tick
f_pwm     = 80e6 / (DIVISOR * ROLL)
constraint: 1 <= CONFIG_A < ROLL
```

**Bug 1 — the expected count changes at every point.** There is exactly **one rising edge per
period regardless of duty cycle**, so expected counts depend on `ROLL` only, never on `CONFIG_A`.
When you sweep `ROLL`, the frequency changes, so `expected = (80e6/(DIVISOR·ROLL)) · dt` must be
recomputed per point. This is unlike Test 5 (high-time sweep at fixed `ROLL = 8000`), where the
expected count is a constant 1000 per 0.1 s gate. Test 6 as originally written swept `ROLL` and it
is easy to carry the constant over by accident.

**Bug 2 — writing `CONFIG_A` before `ROLL_VALUE` has loaded** throws error 2565
`EF_VALUE_GREATER_THAN_PERIOD`. Since the sweep drives `ROLL` down toward `CONFIG_A`, this is not a
corner case, it is most of the sweep. Use the full teardown/rebuild per point from Communique 3 §3.

## 3. The measurement: a 2-D matrix, not a 1-D sweep

Sweep `CONFIG_A` (high time) *and* `ROLL` (period). The extra dimension is what separates the T7's
**output** limitation from its **counter input** limitation — at `CONFIG_A = 2` the FIO output has
only 25 ns through 550 Ω to reach full swing, so a failure there may be the driver, not the
counter. If `min_period` is flat across `CONFIG_A`, the counter is the limit and you have your
answer. If `min_period` shortens as `CONFIG_A` grows, the narrow-pulse failures were the output
stage and you must read τ_A from the widest column that still brackets 30 ns.

DIVISOR = 1, gate = 0.1 s. Cells are expected counts (a function of `ROLL` alone):

| ROLL | period | f_pwm | expected counts | low time @ A=2 | @ A=3 | @ A=4 | @ A=8 |
|---|---|---|---|---|---|---|---|
| 8000 | 100 µs | 10 kHz | 1 000 | 99.98 µs | 99.96 | 99.95 | 99.90 |
| 800 | 10 µs | 100 kHz | 10 000 | 9.98 µs | 9.96 | 9.95 | 9.90 |
| 80 | 1000 ns | 1.000 MHz | 100 000 | 975 ns | 963 | 950 | 900 |
| 40 | 500 ns | 2.000 MHz | 200 000 | 475 | 463 | 450 | 400 |
| 32 | 400 ns | 2.500 MHz | 250 000 | 375 | 363 | 350 | 300 |
| 24 | 300 ns | 3.333 MHz | 333 333 | 275 | 263 | 250 | 200 |
| 20 | 250 ns | 4.000 MHz | 400 000 | 225 | 213 | 200 | 150 |
| 16 | 200 ns | 5.000 MHz | 500 000 | 175 | 163 | 150 | 100 |
| 12 | 150 ns | 6.667 MHz | 666 667 | 125 | 113 | 100 | 50 |
| 10 | 125 ns | 8.000 MHz | 800 000 | 100 | 87.5 | 75 | 25 |
| 9 | 112.5 ns | 8.889 MHz | 888 889 | 87.5 | 75 | 62.5 | 12.5 |
| 8 | 100 ns | 10.00 MHz | 1 000 000 | 75 | 62.5 | 50 | — |
| **7** | **87.5 ns** | 11.43 MHz | 1 142 857 | 62.5 | 50 | 37.5 | — |
| **6** | **75.0 ns** | 13.33 MHz | 1 333 333 | 50 | 37.5 | 25 | — |
| **5** | **62.5 ns** | 16.00 MHz | 1 600 000 | 37.5 | 25 | 12.5 | — |
| 4 | 50.0 ns | 20.00 MHz | 2 000 000 | 25 | 12.5 | — | — |
| 3 | 37.5 ns | 26.67 MHz | 2 666 667 | 12.5 | — | — | — |

`CONFIG_A ∈ {2, 3, 4, 8}` = 25, 37.5, 50, 100 ns high. The module's 30 ns sits between the first
two columns, so **A = 2 and A = 3 bracket it**; A = 4 and A = 8 are the diagnostic columns.
Bolded rows are where the answer is expected (τ_A ≈ 67 ns a priori).

**59 valid points × ~305 ms (5 ms settle + 2 discarded gates + 1 measured) = 18 s.** Run the whole
matrix; there is no reason to be clever about early termination.

### Pass criterion

`|measured − expected| ≤ 1 count`. Not a percentage. The PWM source and the stream gate both come
from the same 80 MHz crystal, so the count is deterministic to ±1 — the ambiguity is only gate
phase (at ROLL = 3 the gate holds 2 666 666.67 periods, so counts alternate between two integers).
An absolute criterion is far more sensitive than a ratio at the high-rate end: at 2.67 M expected
counts, one count is 0.4 ppm.

Record the full matrix, not just the extracted minimum. The shape of the boundary is the evidence.

## 4. Optional 1-D variant that isolates re-arm cleanly

If you do want re-arm as a separate number, there is a cleaner experiment than sweeping `ROLL`:
**hold the frequency fixed and sweep the duty cycle upward.**

```
DIVISOR = 1, ROLL = 8000  (10 kHz, expected exactly 1000 counts per 0.1 s gate, always)
CONFIG_A = 4000, 7600, 7920, 7960, 7968, 7976, 7980, 7984, 7988, 7992, 7994, 7996, 7997, 7998, 7999
low time =  50µs, 5µs, 1µs, 500, 400, 300, 250, 200, 150, 100,  75,  50, 37.5,  25, 12.5 ns
```

One swept variable, constant expected count, no frequency confound: any deficit is unambiguously a
low-time failure. Caveat — the high time here is ~100 µs, so the input node is fully charged before
each falling edge, making the recovery the worst case. This *over*-estimates the re-arm time
relevant to 30 ns pulses. Useful for understanding, conservative for τ.

## 5. What resolution to expect, and a correction to Communique 7

One tick is 12.5 ns and that is the finest the 80 MHz core clock allows, so the period is bracketed
to one tick. Taking the midpoint between the last passing and first failing `ROLL` gives
**δτ = ±6.25 ns from quantisation alone** — versus ±12.5 ns a priori.

But the loopback drives from the T7's own 550 Ω FIO output, roughly 3× slower than the module's
50 Ω driver, so `min_period` is an **upper bound** on the real τ_A. Keep `tau_min` at the a-priori
floor (30 + 25 = 55 ns) and set `tau_max = min_period`:

| If min_period comes back as | τ_nom | δτ | 1 % ceiling |
|---|---|---|---|
| 62.5 ns | 58.8 ns | ±3.7 ns | 2.7 Mcps |
| 75.0 ns | 65.0 ns | ±10.0 ns | 1.0 Mcps |
| 87.5 ns | 71.2 ns | ±16.2 ns | 0.62 Mcps |

**Communique 7 claimed the loopback gets δτ to ±3 ns and the 1 % ceiling to 3.3 Mcps.** That is
only true in the most favourable outcome. The honest range is δτ ≈ ±4 to ±16 ns and a 1 % ceiling
of 0.6–2.7 Mcps — still a real gain over ±12.5 ns / 800 kcps, but not guaranteed, and a *bad*
outcome (min_period ≥ 87.5 ns) would leave you worse off than the a-priori estimate and would
itself be the signal to add the 100 ns one-shot.

### Turning the bound into a measurement

Put a fast logic buffer between FIO0 and the coax — a 74LVC1G17 Schmitt buffer or a 74AC04 section,
one part, output impedance ~10–30 Ω. The loopback source then resembles the module's driver and
`min_period` becomes a measurement rather than an upper bound, collapsing δτ to the ±6.25 ns
quantisation floor and the 1 % ceiling to ~1.6 Mcps with confidence. Mount it on the same scrap of
board as the contingency 74HC221 one-shot, since you may need that anyway.

## 6. Procedure

```python
def measure_tau_A(pwm_dio=0, counter_dio=16, clock=2, gate_s=0.1):
    # counter on CIO0 -> Clock2 is the only free clock (CIO0 is blocked by Clock0 & Clock1)
    results = {}
    start_stream(counter_dio, scan_rate=1000.0, scans_per_gate=int(gate_s*1000))
    for cfg in (2, 3, 4, 8):
        for roll in (8000,800,80,40,32,24,20,16,12,10,9,8,7,6,5,4,3):
            if cfg >= roll:
                continue
            set_pwm(pwm_dio, clock, divisor=1, roll=roll, config_a=cfg)  # full teardown/rebuild
            sleep(0.005)
            discard_gates(2)
            n_meas   = measure_one_gate()
            f_actual = 80e6/roll
            expected = f_actual * gate_s          # RECOMPUTE per point
            results[(cfg, roll)] = dict(
                high_ns=cfg*12.5, period_ns=roll*12.5, low_ns=(roll-cfg)*12.5,
                expected=expected, measured=n_meas,
                passed=abs(n_meas - expected) <= 1)
    stop_stream()
    disable_clock(clock)
    return results
```

Then, per `CONFIG_A` column, `min_period[cfg]` = the shortest period with `passed`. Report:

* `tau_A_upper = min(min_period[2], min_period[3])` — the columns bracketing 30 ns
* `min_high` from Test 5, independently
* the flatness of `min_period` across columns, as evidence for which stage limited
* the whole matrix, for the sidecar

## 7. Failure modes specific to this test

| Symptom | Cause |
|---|---|
| Every point fails, including ROLL = 8000 | not the counter — jumper, pin, or Clock0/Clock1 still enabled |
| `min_period` improves steadily as `CONFIG_A` grows | the FIO **output** could not make the narrow pulse; read τ_A from the A = 3 column and consider the buffer |
| `min_period` flat across all `CONFIG_A` | clean result, the counter is the limit |
| Counts *exceed* expected by more than 1 | ringing on the jumper causing double counting — shorten the lead, add a small RC at the counter pin, retest |
| Passes at ROLL = 5 but fails at ROLL = 8 | non-monotonic, physically impossible; suspect the expected-count bug (constant carried over from Test 5) |
| Error 2565 partway down each column | `CONFIG_A` written before `ROLL_VALUE` loaded |

The non-monotonic row is worth an explicit assertion in the code: `passed` must be monotonic in
`ROLL` within a column. If it is not, the test is wrong, not the hardware.

---

## References

* PWM Out geometry, `CONFIG_A` semantics, error 2565, glitch-free update rules: <https://support.labjack.com/docs/13-2-2-pwm-out-t-series-datasheet>
* EF Clock Source — 80 MHz core, valid divisors, Clock0 32-bit vs Clock1/2 16-bit: <https://support.labjack.com/docs/13-2-1-ef-clock-source-t-series-datasheet>
* High-speed counter pin/clock conflicts: <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>
* H8259 output pulse width 30 ns, +2.0 V into 50 Ω: <https://www.hamamatsu.com/content/dam/hamamatsu-photonics/sites/documents/99_SALES_LIBRARY/etd/PMTmodules_TPMO1113E.pdf>
