# Handoff Brief — LabJack T7 PMT Counter for SweepMe!

No calibration data available. Dead time is estimated from T7 specifications and standard
digital-input physics, carried as a **nominal value plus explicit bounds**, and the bounds are
propagated into a reported systematic uncertainty. Everything is a configurable parameter
with the defaults below.

**Timing requirement: gate length reliable to ~50 µs out of 0.1 s (500 ppm).** The stream clock
delivers 20 ppm, a 25× margin, at no cost — so no effort should go into timing beyond using the
scan clock correctly. For scale, the dead-time systematic is 0.1–7 % depending on channel and
rate, i.e. **100–1000× larger than the entire timing budget.** Everything expensive in this
project is downstream of τ, not of the clock.

---

## 1. Acquisition: stream + differencing (final)

```text
# clocks — MANDATORY. Clock0's factory default is ENABLED and it blocks the CIO0 and CIO1
# counters. Without this, neither channel counts, and it fails silently.
DIO_EF_CLOCK0_ENABLE = 0
DIO_EF_CLOCK1_ENABLE = 0
DIO_EF_CLOCK2_ENABLE = 0

# counter — n = 16 (CIO0, channel A) or 17 (CIO1, channel B). One at a time; leave the
# other channel's DIO_EF disabled. See Communique 4 for the per-channel parameters.
DIO{n}_EF_ENABLE = 0
DIO{n}_EF_INDEX  = 7          # high-speed hardware counter, rising edge
DIO{n}_EF_ENABLE = 1

# stream
STREAM_CLOCK_SOURCE     = 0          # internal crystal
STREAM_RESOLUTION_INDEX = 0
STREAM_BUFFER_SIZE_BYTES = 32768
scan_list = [DIO{n}_EF_READ_A, STREAM_DATA_CAPTURE_16,
             CORE_TIMER,       STREAM_DATA_CAPTURE_16]
ScanRate     = 1000.0        # Hz; exact (roll = 80e6/(8*1000)-1 = 9999)
ScansPerRead = 100           # = one 0.1 s gate
```

Rules that are not optional:

* Never write `DIO{n}_EF_INDEX` while `DIO{n}_EF_ENABLE = 1` (throws).
* Never use `READ_A_AND_RESET` (10–30 µs blind window). Difference the free-running counter.
* Never use the Interrupt Counter (`INDEX = 8`): 20 k edges/s cap while streaming.
* CIO3/DIO19's counter is unusable — stream mode owns it.
* Enable exactly one counter. Read back `DIO{n}_EF_ENABLE` and abort if it is 0: a
  clock conflict fails at enable time, and silently.
* Use `ScanRate_actual` returned by `eStreamStart`, not the requested value.
* Reconstruct 32-bit: `val = LSW + 65536*MSW`; `STREAM_DATA_CAPTURE_16` must immediately
  follow each 32-bit channel.
* Rollover: `(c1 - c0) % 2**32` for the counter (wraps every 71 min at 1 Mcps, 12 h at
  100 kcps) and for `CORE_TIMER` (40 MHz, wraps every 107.4 s).
* Float64 on the host only. Do not do counter arithmetic in Lua (23-bit integer limit).
* Monitor `DeviceScanBacklog` / `LJMScanBacklog`; screen for LJM's `-9999` sentinel.
* **Never difference across a stream stop/start or a gap of unknown duration.** `% 2**32` is only
  valid if fewer than 2^32 true counts elapsed between the two samples — 71 min at 1 Mcps, 12 h at
  100 kcps. Within a running stream at 1 kHz that margin is ~4 million×, so the modulo is exact.
  Across a paused stream it is a silent lie. Start every stream session with a fresh baseline.
* **Persist the absolute `cnt` and `tic` values per gate, not only the differences.** Two extra
  columns, and they make any wrap, gap, or fault diagnosable offline and allow re-binning.

Per gate — **`dt` comes from the scan clock, not from `CORE_TIMER`**:

```python
N_raw = (cnt[i1] - cnt[i0]) % 2**32
dt_s  = scans_per_gate / scan_rate_actual        # exact, crystal-locked, no rollover
m     = N_raw / dt_s

# CORE_TIMER is a fault detector, not the measurement
dt_chk = ((tic[i1] - tic[i0]) % 2**32) / 40e6
if abs(dt_chk - dt_s) > 1e-4 * dt_s:
    flags |= TIMING_FAULT                        # dropped scans, or wrong scan rate used
```

This ordering matters. The stream clock gives a gate that is uniform by construction and
accurate to the crystal's ~20 ppm — 2 µs on a 0.1 s gate. `CORE_TIMER` is 25 ns-resolution but
it is a 32-bit quantity that wraps every 107.4 s, so putting it in the *primary* data path means
a missing `% 2**32` silently corrupts one gate every ~107 s. Putting it in the *check* path
inverts the risk: the same bug then produces a loud spurious `TIMING_FAULT` instead of a bad
number. Keep it in the scan list — it costs 2 samples per scan — but never divide by it.

**Do not periodically reset either quantity.** `CORE_TIMER` (address 61520) is a free-running
read-only 32-bit system timer at half core clock, i.e. 40 MHz; there is nothing to reset.
Resetting the *counter* is possible only via `READ_A_AND_RESET` or a DIO_EF disable/enable, both
of which discard 10–30 µs of live time. Out of a 0.1 s gate that is a **100–300 ppm bias of
unknown magnitude** — it consumes a fifth to a half of the entire 500 ppm timing budget, once per
reset, in exchange for protecting against a modular-subtraction bug that cannot occur inside a
running stream. Free-running counters plus modular arithmetic is the robust design; periodic
resets replace a provably correct one-liner with a second code path and a race.

For an absolute time anchor — which is the legitimate version of this instinct — read a wall
clock once per sweep point, not a device counter: the host clock, or on a T7-Pro `RTC_TIME_S`
(address 61500, requires firmware ≥ 1.0297). One read per point, no effect on any gate.

---

## 2. Dead-time estimate from specs (no testing)

### 2.1 Front-end constraint — check this before anything else

T7 CIO/EIO/MIO lines have ≈180 Ω series protection resistance (FIO ≈550 Ω, which is why the
counters live on CIO).
Thresholds are ≈0.9 V low / ≈2.1 V high on 3.3 V logic. With load capacitance `C` at the pin
the input is a single-pole RC:

| Cable to counter pin | C | RC | rise to 2.1 V | fall to 0.9 V | f_3dB | **min usable pulse width** |
|---|---|---|---|---|---|---|
| short jumper | 30 pF | 5.4 ns | 5.5 ns | 7.0 ns | 29.5 MHz | ~16 ns |
| 1 ft ribbon | 50 pF | 9.0 ns | 9.1 ns | 11.7 ns | 17.7 MHz | **~27 ns** |
| 3 ft RG-174 | 120 pF | 21.6 ns | 21.9 ns | 28.1 ns | 7.4 MHz | ~65 ns |
| 6 ft RG-174 | 210 pF | 37.8 ns | 38.2 ns | 49.1 ns | 4.2 MHz | ~115 ns |

(Min usable width ≈ 3·RC, i.e. 3 time constants of margin above the 2.1 V threshold. At
exactly 1·RC the pulse only just reaches threshold, so detection becomes amplitude-dependent
and no dead-time model applies.) This reconstruction is consistent with the T7 datasheet
footnote that 40 MHz inputs reach the pin but are heavily filtered.

**Hard requirement:** input pulse width `W ≥ 3·RC` for the actual cable used. If the PMT
module emits 10–20 ns TTL pulses (typical for photon-counting heads), that is **not** safe
even on a short jumper — add a pulse stretcher. Preferred: a **non-retriggerable** monostable
(74HC221 / 74AHC221) set to `W = 100 ns`. Non-retriggerable also forces type-I
(non-paralyzable) behaviour, which is monotonic and invertible in closed form.

### 2.2 τ budget

```
tau = W + tau_unknown
```

| Component | min | nom | max | basis |
|---|---|---|---|---|
| shaped pulse width `W` | W | W | W | you set it; known exactly |
| counter re-arm | 25 | 37 | 50 ns | 2–4 periods of the 80 MHz core clock |
| front-end RC recovery (1 ft) | 10 | 16 | 25 ns | table above |
| discriminator pair resolution | 10 | 20 | 35 ns | typical fast-PMT front end |
| **`tau_unknown` total** | **45** | **73** | **110 ns** | |

**Defaults to ship: `W = 100 ns` → `tau_nom = 173 ns`, `tau_min = 145 ns`, `tau_max = 210 ns`
(δτ = ±32 ns), `model = type1`.**

### 2.3 The identity that makes this work

For type I, `n = m/(1 − mτ)` gives `∂n/∂τ = n²` exactly, so

```
δn/n = n · δτ
```

The post-correction relative error depends only on the **absolute** uncertainty of τ, not on τ
itself. Verified numerically (τ=150 ns, δτ=40 ns: predicted 0.400 % vs exact 0.402 % at
100 kcps; 4.00 % vs 4.17 % at 1 Mcps). Consequences:

* Choosing a **larger `W` costs nothing in accuracy** after correction — it only lowers the
  rate ceiling (via the loss limit) and it *reduces* δτ/τ, which suppresses the second-order
  model-type term. Larger W is the safe choice.
* With δτ = 32 ns fixed, the accuracy ceiling is set once and for all:

| target post-correction systematic | max true rate |
|---|---|
| 0.1 % | 31 kcps |
| 0.2 % | 62 kcps |
| 0.5 % | 154 kcps |
| **1 %** | **308 kcps** |
| 2 % | 615 kcps |
| 5 % | 1.54 Mcps |

### 2.4 Full error budget, shipped defaults (W=100 ns, τ_nom=173 ns, T=0.1 s)

| n [cps] | m [cps] | loss | C | sys = n·δτ | model L²/2 | stat 1/√N | total |
|---|---|---|---|---|---|---|---|
| 1e4 | 9 983 | 0.17 % | 1.0017 | 0.033 % | 0.000 % | 3.165 % | 3.17 % |
| 3e4 | 29 845 | 0.52 % | 1.0052 | 0.097 % | 0.001 % | 1.830 % | 1.83 % |
| 1e5 | 98 299 | 1.70 % | 1.0173 | 0.325 % | 0.014 % | 1.009 % | 1.06 % |
| 2e5 | 1.933e5 | 3.34 % | 1.0346 | 0.650 % | 0.056 % | 0.719 % | 0.97 % |
| 5e5 | 4.602e5 | 7.96 % | 1.0865 | 1.625 % | 0.317 % | 0.466 % | 1.72 % |
| 1e6 | 8.525e5 | 14.8 % | 1.1730 | 3.250 % | 1.088 % | 0.342 % | 3.44 % |
| 2e6 | 1.486e6 | 25.7 % | 1.3460 | 6.500 % | 3.304 % | 0.259 % | 7.30 % |

Sweet spot is 1–3 × 10⁵ cps, where total error bottoms out near 1 % per 0.1 s gate. Below
that, statistics dominate and the dead-time estimate is irrelevant. Above ~6 × 10⁵ cps the τ
ignorance dominates and only a calibration can improve it.

---

## 3. Driver contract

### Configurable parameters

| Name | Default | Notes |
|---|---|---|
| `counter_dio` | 16 or 17 | CIO0 = channel A, CIO1 = channel B; one at a time |
| `scan_rate_hz` | 1000.0 | hardware clock; 100.0 is also fine (10 ms re-bin granularity, 10× less data) |
| `gate_s` | 0.1 | → `scans_per_gate = round(gate_s * scan_rate_actual)` |
| `deadtime_model` | `"type1"` | `none` \| `type1` \| `type2` |
| `tau_nom_s` | 173e-9 | |
| `tau_min_s` | 145e-9 | |
| `tau_max_s` | 210e-9 | |
| `warn_loss` | 0.05 | |
| `max_loss` | 0.20 | |

### Per-gate outputs (persist all of them; corrections must stay reversible)

`counts_raw` (int), `dt_s`, `rate_measured`, `tau_used_s`, `correction_factor`,
`rate_corrected`, `sigma_stat`, `sigma_sys`, `flags`.

### Correction

```python
def correct(N_raw, dt_s, cfg):
    m = N_raw / dt_s
    flags = 0
    if cfg.model == "none" or cfg.tau_nom <= 0:
        n = m
        sys = 0.0
    elif cfg.model == "type1":
        if m * cfg.tau_max >= 1.0:
            flags |= TAU_INCONSISTENT          # tau or wiring is wrong; do not report
            return None
        n     = m / (1 - m * cfg.tau_nom)
        n_lo  = m / (1 - m * cfg.tau_min)
        n_hi  = m / (1 - m * cfg.tau_max)
        sys   = 0.5 * (n_hi - n_lo)            # exact band, not the linearised n^2*dtau
    else:                                      # type II
        x = m * cfg.tau_nom
        if x >= 1 / math.e:
            flags |= AMBIGUOUS                 # m is double-valued; refuse
            return None
        n    = -lambertw(-x, 0).real / cfg.tau_nom
        n_lo = -lambertw(-m*cfg.tau_min, 0).real / cfg.tau_min
        n_hi = -lambertw(-m*cfg.tau_max, 0).real / cfg.tau_max
        sys  = 0.5 * (n_hi - n_lo)

    loss = 1 - m / n if n > 0 else 0.0
    if loss > cfg.warn_loss: flags |= LOSS_HIGH
    if loss > cfg.max_loss:  flags |= LOSS_OUT_OF_RANGE
    stat = n / math.sqrt(max(N_raw, 1))        # NOTE: raw counts, not corrected
    return n, stat, sys, 1/(1-m*cfg.tau_nom), flags
```

**`sigma_stat = n / sqrt(N_raw)`, not `sqrt(N_corrected)`.** Dead time makes the raw counts
sub-Poissonian with Fano factor `(1 − mτ)²`; that reduction cancels exactly against the
correction's variance inflation, leaving relative uncertainty `1/√N_raw`. Using the corrected
counts underestimates the error bar by `√(1 − mτ)`.

Report `sigma_stat` and `sigma_sys` as separate columns. `sigma_sys` is fully correlated
across a sweep (it is a scale error, not noise) and must not be added in quadrature when
averaging gates — it does not average down.

### Guards

| Condition | Action |
|---|---|
| `loss > 0.05` | flag `LOSS_HIGH` |
| `loss > 0.20` | flag `LOSS_OUT_OF_RANGE`; still report, but mark unreliable |
| `m*tau_max >= 1` (type I) | `TAU_INCONSISTENT`; refuse to report a corrected rate |
| `m*tau >= 1/e` (type II) | `AMBIGUOUS`; refuse |
| corrected rate super-linear vs. attenuation | suspect double counting from ringing — add RC snubber at the counter pin |
| `CORE_TIMER` check vs `scans/scan_rate` mismatch > 0.01 % | `TIMING_FAULT` — dropped scans, or a missing `% 2**32` in the check path |

---

## 4. Optional, costs nothing, needs no extra hardware

Loopback self-test using the T7's own PWM (FIO0 → jumper to the counter pin; Clock2 for CIO0,
Clock1 for CIO1) validates the
counter, stream, differencing and gate length against the same crystal, and a duty-cycle
sweep measures the actual minimum pulse width your board+cable will count. Worth wiring as a
driver diagnostic action even if never run in production, because it converts `tau_unknown`
from ±32 ns to a measured number and unlocks the 0.1 % regime.

```text
DIO_EF_CLOCK0_ENABLE=0; DIO_EF_CLOCK0_DIVISOR=1; DIO_EF_CLOCK0_ROLL_VALUE=R  # f=80e6/R
DIO_EF_CLOCK0_ENABLE=1
DIO0_EF_ENABLE=0; DIO0_EF_INDEX=0; DIO0_EF_OPTIONS=0; DIO0_EF_CONFIG_A=W_ticks  # 12.5 ns/tick
DIO0_EF_ENABLE=1
```

Expected counts per gate = `f_out * dt_s`, exact to the 20 ppm crystal.

---

## 5. Key references

* High-Speed Counter, pin conflicts, reset caveat: <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>
* Stream mode, 32-bit + `STREAM_DATA_CAPTURE_16`: <https://support.labjack.com/docs/3-2-stream-mode-t-series-datasheet>
* Stream timing / no jitter / 20 ppm clock: <https://support.labjack.com/docs/3-2-1-stream-timing-t-series-datasheet>, <https://support.labjack.com/docs/stream-scan-timing>
* Digital I/O thresholds and series impedance: <https://support.labjack.com/docs/13-0-digital-i-o-t-series-datasheet>, <https://support.labjack.com/docs/a-2-digital-i-o-t-series-datasheet>
* Interrupt counter edge limits: <https://support.labjack.com/docs/13-2-9-interrupt-counter-t-series-datasheet>
* Lua 23-bit integer limit: <https://support.labjack.com/docs/25-3-labjack-library>
* Dead-time models: Knoll, *Radiation Detection and Measurement* 4th ed. §4.VII; Müller, *Nucl. Instrum. Methods* **112** (1973) 47, <https://doi.org/10.1016/0029-554X(73)90773-8>
* Exact means/variances with dead time: Yu & Fessler, *Phys. Med. Biol.* **45** (2000) 2043, <https://doi.org/10.1088/0031-9155/45/7/324>
