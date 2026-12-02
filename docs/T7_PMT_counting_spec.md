# LabJack T7 PMT Photon Counting — Design Spec for the SweepMe! Driver

**Scope.** Two deliverables: (1) a jitter-free 0.1 s gating architecture using only the T7's
internal clock, and (2) a dead-time model with deterministic correction multipliers and
recommended maximum count rates.

**Summary of decisions**

| Question | Answer |
|---|---|
| Which counter? | `DIO_EF INDEX=7` (High-Speed Counter, hardware). CIO2 is the conflict-free pin in general; **this installation uses CIO0 and CIO1, one at a time** — see Communique 4 |
| Stream or Lua? | **Stream.** Lua is not required and is worse (float precision trap) |
| Gate definition | Difference the cumulative counter across *N* hardware-clocked stream scans |
| Reset the counter? | **Never.** `READ_A_AND_RESET` has a 10–30 µs blind window |
| Dead-time correction | Needed above ~10 kcps for 0.1 % work; multiplier `C = 1/(1 − mτ)` |
| Error bar on corrected rate | `σ/n = 1/√N_raw` (exactly, for type I) |
| Recommended ceiling | `mτ ≤ 0.2` with a calibrated τ; `nτ ≤ 0.001` if uncorrected |

---

## Part 1 — Gating and timing

### 1.1 Counter selection and resource conflicts

The T7 has four hardware ("high-speed") rising-edge counters on DIO16–DIO19 (CIO0–CIO3),
selected with `DIO#_EF_INDEX = 7`. They are **not** subject to the firmware interrupt-service
limits that cripple the interrupt counter. They share silicon with other features:

| Counter | Pin | Conflict on T7 | Verdict |
|---|---|---|---|
| CounterA | DIO16 / CIO0 | EF Clock0 & Clock1 | avoid (Clock0 needed for PWM self-test) |
| CounterB | DIO17 / CIO1 | EF Clock0 & Clock2 | avoid |
| **CounterC** | **DIO18 / CIO2** | **none — always available on T7** | **USE THIS** |
| CounterD | DIO19 / CIO3 | **used by stream mode** | unusable in this design |

Source: <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>

**In this installation** the two PMT chains are wired to CIO0 and CIO1 and are used one at a
time, which makes that pair workable: with only one counter enabled, the clock conflicts only
matter during the offline loopback self-test, where CIO0 is tested with Clock2 and CIO1 with
Clock1. The mandatory step is disabling Clock0 — its factory default is *enabled*, and it blocks
both CIO0 and CIO1. See Communique 4 for per-channel dead-time parameters.

**Do not use the Interrupt Counter (`INDEX=8`).** Firmware services every edge; the aggregate
limit is 70 k edges/s, dropping to **20 k edges/s when stream is active**, and it counts both
edges internally. Each ISR can take up to 14 µs.
Source: <https://support.labjack.com/docs/13-2-9-interrupt-counter-t-series-datasheet>

### 1.2 Why not `READ_A_AND_RESET`

LabJack documents a 10–30 µs window between the read and the clear during which edges are
lost. At 1 Mcps that is 10–30 counts thrown away **per gate** — a 0.01–0.03 % systematic at
T = 0.1 s, and it scales with rate, so it masquerades as extra dead time. LabJack's own
recommendation is to keep a "virtual reset" value in software and subtract. Do that.

### 1.3 Recommended architecture: hardware-clocked stream + differencing

Stream scans are triggered by the device's crystal-derived clock. LabJack states this
plainly: ask for a scan every 50 µs and you get one exactly every 50 µs, with no notable
jitter — only the *host read* timing varies, and that is irrelevant because the data are
buffered on-device.
Sources: <https://support.labjack.com/docs/stream-scan-timing>,
<https://support.labjack.com/docs/3-2-1-stream-timing-t-series-datasheet>

Because the counter is cumulative and free-running, the gate is defined *entirely* by which
two scans you subtract. USB start/stop jitter cannot enter the measurement.

#### Configuration

```text
# --- counter ---
DIO18_EF_ENABLE   = 0
DIO18_EF_INDEX    = 7        # high-speed counter
DIO18_EF_ENABLE   = 1

# --- stream ---
STREAM_RESOLUTION_INDEX = 0
STREAM_BUFFER_SIZE_BYTES = 32768        # T7 max; 16384 16-bit samples
STREAM_CLOCK_SOURCE = 0                 # internal crystal
scan list = [ CIO_STATE,                # 0xFFFF guard -- MUST be first; discarded
              DIO18_EF_READ_A,          # LSW of 32-bit count
              STREAM_DATA_CAPTURE_16,   # MSW of the preceding 32-bit register
              CORE_TIMER,               # 32-bit, 40 MHz  (= core clock / 2)
              STREAM_DATA_CAPTURE_16 ]  # MSW of CORE_TIMER
ScanRate  = 1000.0   # Hz  -> 5000 samples/s = 5 % of the T7's 100 ksample/s budget
ScansPerRead = 100   # one 0.1 s gate per read; or 1000 for lower call overhead
```

**The leading guard channel.** The `CIO_STATE` entry was not in this spec as
first written, and the stream will not start without it. When the device scan
buffer overruns, the firmware marks the gap with `0xFFFF` and LJM inspects *the
first channel only* to locate it. `DIO#_EF_READ_A`, `CORE_TIMER` and
`STREAM_DATA_CAPTURE_16` can all return `0xFFFF`; the analogue inputs and the
`*_STATE` registers cannot. Leading with a free-running counter's low half is
the worst case available, since it crosses `0xFFFF` every 65536 counts.
Measured 2026-12-02 on T7 SN470029281, firmware 1.0299, USB: `eStreamStart`
refused with error 1320, `LJME_DIGITAL_AUTO_RECOVERY_ERROR_DETECTED`, from a
clean device with all clocks disabled. Do not reach for
`LJM_STREAM_DIGITAL_AUTO_RECOVERY_ERROR_DETECTION_DISABLED` instead — it
suppresses the refusal, not the hazard, and lets LJM insert dummy scans at the
wrong offset, which moves a gate boundary with no diagnostic.
Source: <https://support.labjack.com/docs/ljm-stream-configs>

**32-bit registers in stream.** A streamed 32-bit register returns only its lower 16 bits;
the upper 16 are latched into `STREAM_DATA_CAPTURE_16`, which must appear in the scan list
*immediately after* each 32-bit channel (it may appear multiple times). Reconstruct with
`value = LSW + 65536*MSW`.
Source: <https://support.labjack.com/docs/3-2-stream-mode-t-series-datasheet>
(Streamable timer registers and the capture register were added in T7 firmware 1.0071 —
require ≥ 1.0071, and practically ≥ 1.0283 for the Lua/watchdog fixes.)

**Scan-rate quantisation.** For scan rates above 152.588 Hz the actual scan interval is a
multiple of 100 ns (internal roll value = `80e6/(8·ScanRate) − 1`). Both 1000 Hz and 10 Hz
land exactly. Still, **always use the actual scan rate returned by `eStreamStart`**
(`STREAM_SCANRATE_HZ_ACTUAL`), never the requested value.

**Why 1 kHz rather than 10 Hz.** Same measurement, but you can re-bin to any multiple of
1 ms after the fact, you get intra-gate diagnostics (drift, light-source flicker, arcing),
and you stay far from the 0.0157 Hz minimum scan rate and its packet-timeout quirks. Cost is
5 ksamples/s of a 100 ksample/s budget (four data channels plus the leading
0xFFFF guard -- see the scan list above).

#### Gate extraction

```python
# raw stream arrays, one element per scan
cnt = (lsw_c + 65536.0*msw_c)          # cumulative counts, 32-bit unsigned
tic = (lsw_t + 65536.0*msw_t)          # CORE_TIMER ticks, 32-bit unsigned @ 40 MHz

k = scans_per_gate                      # 100 for 0.1 s at 1 kHz
i0, i1 = j*k, (j+1)*k                   # gate j boundaries

N_raw = (cnt[i1] - cnt[i0]) % 2**32     # exact integer count in the gate
dt    = ((tic[i1] - tic[i0]) % 2**32) / 40e6   # gate length, device clock, ~25 ns resolution
m     = N_raw / dt                      # measured rate
```

* Modular subtraction handles rollover: the counter wraps every 4295 s at 1 Mcps;
  `CORE_TIMER` wraps every 107.4 s. Sampling at 1 kHz makes both unambiguous.
* Do the arithmetic in float64 on the host. `2^32 < 2^53`, so counts are exact.
* Cross-check `dt` against `k / ScanRate_actual`. They must agree to a few clock ticks; a
  disagreement means dropped scans. Also monitor `DeviceScanBacklog` / `LJMScanBacklog` and
  screen for LJM's `-9999` overflow sentinel.
* `CORE_TIMER` is belt-and-braces: the stream clock already defines `dt` exactly. Keep it —
  it is 2 samples/scan and it turns "I trust the datasheet" into "I measured it."

### 1.4 Timing error budget for a 0.1 s gate

| Method | Gate-length error | Rate error | Verdict |
|---|---|---|---|
| C-R read + host timestamps | ±0.3–1 ms (USB/OS scheduling) | **0.3–1 %** | unacceptable |
| C-R read + `CORE_TIMER` in the same Modbus packet | ±0.3–1 ms (but *measured*) | < 0.01 % | acceptable fallback |
| Lua `LJ.IntervalConfig` + `CORE_TIMER` | ±30 µs jitter, no cumulative drift | < 0.01 % | works, but see 1.6 |
| **Stream + differencing** | **0 jitter; 20 ppm crystal** | **0.002 %** | **recommended** |

USB command-response benchmarks: ~0.26 ms mean iteration on USB 3.0, ~0.43 ms on USB 2.0,
with occasional long tails — that is the jitter to be avoided
(<https://support.labjack.com/docs/high-speed-command-response-sample-rates>).
Lua interval jitter is typically ±30 µs with no overall error
(<https://support.labjack.com/docs/25-3-labjack-library>).
T7 crystal accuracy ≈ 20 ppm at room temperature, ≈ 72 ms/hour of drift
(<https://support.labjack.com/docs/3-2-1-stream-timing-t-series-datasheet>).

If a gate must be *exactly* 0.1 s of wall-clock time, note that the 20 ppm crystal error is
a scale factor, not jitter, and it cancels in any ratio measurement. Calibrate it once
against a GPS-disciplined or rubidium reference if absolute rate accuracy below 20 ppm ever
matters (it will not — dead time is 3–4 orders of magnitude larger).

### 1.5 Fallback: command-response with `CORE_TIMER`

LabJack's documented idiom, adequate whenever the gate need not be uniform:

```text
read [ DIO18_EF_READ_A , CORE_TIMER ]  in ONE eNames/Modbus packet
rate = ΔREAD_A / (ΔCORE_TIMER / 40e6)
```

Both registers are latched inside one packet, so the (fixed) internal offset between them
cancels in the difference. USB jitter then changes only the *length* of each gate, not the
rate. This is the right mode for a quick "read the counter now" driver action; stream is the
right mode for a swept measurement with uniform dwell.

### 1.6 Is a Lua script required? No — and there is a trap

Lua would only be justified for: standalone operation with no host, on-board gating tied to
an external hardware trigger, or logging to the microSD card. It is **not** needed for
timing, and it carries a serious hazard:

> T7 Lua uses 32-bit single-precision floats. Integers above 2^24 (16 777 216) cannot be
> represented exactly — only ~23 bits survive the float→int conversion.
> Source: <https://support.labjack.com/docs/25-3-labjack-library>

A 32-bit counter passes 2^24 after 17 s at 1 Mcps, after 168 s at 100 kcps. Any Lua-side
arithmetic on raw counter values silently loses counts from then on. Workarounds (read the
two 16-bit halves via `MB.RA`, or reset periodically) reintroduce complexity or blind
windows. The host has float64. Let the host do the arithmetic.

### 1.7 Free self-test: loop the T7's own PWM into the counter

This validates the whole chain (counter, stream, differencing, gate length) with zero extra
hardware, using the same crystal for source and gate:

```text
DIO_EF_CLOCK0_ENABLE = 0
DIO_EF_CLOCK0_DIVISOR = 1          # 80 MHz base
DIO_EF_CLOCK0_ROLL_VALUE = R       # f_out = 80e6 / R
DIO_EF_CLOCK0_ENABLE = 1
DIO0_EF_ENABLE = 0
DIO0_EF_INDEX  = 0                 # PWM out on FIO0
DIO0_EF_OPTIONS = 0                # Clock0
DIO0_EF_CONFIG_A = W               # high time = W ticks of 12.5 ns
DIO0_EF_ENABLE = 1
# jumper FIO0 -> CIO2
```

Expected counts per gate = `f_out × dt`, exact to the crystal. Two sweeps to run:

1. **Frequency sweep** at 50 % duty: find where measured counts fall below expected. Gives
   the counter's minimum resolvable *period* for periodic input.
2. **Pulse-width sweep** at fixed low frequency (say 10 kHz), reducing `CONFIG_A` from
   1000 ticks down to 2 ticks: find the minimum high time that is still counted reliably.
   This is the number that matters for narrow PMT pulses.

Both numbers are properties of *your* T7, cabling, and firmware — measure them rather than
trusting a table. Note that the T7 datasheet's DIO_EF table footnotes that inputs up to
40 MHz reach the pin but are heavily filtered
(<https://support.labjack.com/docs/a-2-digital-i-o-t-series-datasheet>), which is exactly
why the pulse-width sweep is the informative one.

---

## Part 2 — Dead time

### 2.1 Where the dead time comes from

The system dead time is a *chain*, and the driver only ever sees the end of it:

```
PMT anode pulse (~few ns)  ->  preamp/discriminator  ->  [pulse shaper]  ->  T7 DIO input
     ~1-5 ns SER width         pulse-pair resolution      width W set by you    filter + edge
                               τ ≈ 10-30 ns typical                            detect, ~25-100 ns
```

To first order in `nτ` all stages simply add:

```
τ_total ≈ Σ τ_i        and        fractional loss ≈ n·τ_total
```

(verified numerically for a paralyzable stage in series with a non-paralyzable stage;
agreement to better than 2 % of the loss at n·τ = 0.01).

**Key design lever:** deliberately make one stage dominate, and make it a stage you control.
Insert a **non-retriggerable** monostable (e.g. 74HC221/74AHC221, or the discriminator's
non-updating output-width mode) set to `W ≈ 100 ns`. Then:

* `W` comfortably exceeds the T7's filtered-input minimum pulse width, so no amplitude- or
  edge-rate-dependent count loss at the pin;
* the surviving pulses are separated by ≥ W, so the T7's own dead time contributes nothing;
* non-retriggerable ⇒ the system is **type I (non-paralyzable)**, which is monotonic and
  invertible in closed form. A *retriggerable* shaper gives type II, which turns over and is
  double-valued. Choose non-retriggerable.

The remaining ~10–30 ns of analog pulse-pair resolution upstream is a small paralyzable
addition; it inflates `τ_total` by 10–30 % of `W` and is absorbed into the calibrated τ.

### 2.2 The two models

Standard treatment: Knoll, *Radiation Detection and Measurement*, 4th ed., §4.VII;
Müller, *Dead-time problems*, Nucl. Instrum. Methods **112** (1973) 47.

**Type I — non-paralyzable / non-extending.** Each recorded event blocks the next τ; events
arriving in the dead window are lost but do not extend it.

```
m = n / (1 + n·τ)              n = m / (1 − m·τ)
C ≡ n/m = 1 / (1 − m·τ)        loss = n·τ/(1 + n·τ) = m·τ
```

Monotonic, invertible, bounded: `m → 1/τ` as `n → ∞`.

**Type II — paralyzable / extending.** Every arrival, recorded or not, restarts the dead
window.

```
m = n·e^(−n·τ)                 n = −W₀(−m·τ)/τ        (Lambert W, principal branch)
loss = 1 − e^(−n·τ)
```

Non-monotonic. `m` peaks at `n = 1/τ`, `m_max = 1/(e·τ)`, then *falls*. Two true rates give
the same reading — e.g. at τ = 100 ns, m = 3.0 Mcps is consistent with n = 4.89 Mcps **or**
n = 17.8 Mcps. Never operate a type-II system above `m = 1/(e·τ)`.

**Model-choice error.** Expanding both, `m/n = 1 − nτ + (nτ)² · {1 or ½} − …`, so using the
wrong model costs

```
relative error ≈ (n·τ)² / 2 ≈ L²/2
```

0.5 % at 10 % loss, 2 % at 20 % loss. **If you have not verified which model applies, keep
loss ≤ 10 %.**

### 2.3 How much correction is needed — numbers

**Table A. Maximum true rate n [cps] for a given *uncorrected* count loss** (type I; type II
differs by < 5 % for L ≤ 0.2).

| τ [ns] | L = 0.1 % | L = 1 % | L = 5 % | L = 10 % | L = 20 % | 1/(eτ) (type-II turnover) |
|---|---|---|---|---|---|---|
| 25 | 4.00e4 | 4.04e5 | 2.11e6 | 4.44e6 | 1.00e7 | 1.47e7 |
| 50 | 2.00e4 | 2.02e5 | 1.05e6 | 2.22e6 | 5.00e6 | 7.36e6 |
| **100** | **1.00e4** | **1.01e5** | **5.26e5** | **1.11e6** | **2.50e6** | **3.68e6** |
| 200 | 5.01e3 | 5.05e4 | 2.63e5 | 5.56e5 | 1.25e6 | 1.84e6 |
| 500 | 2.00e3 | 2.02e4 | 1.05e5 | 2.22e5 | 5.00e5 | 7.36e5 |
| 1000 | 1.00e3 | 1.01e4 | 5.26e4 | 1.11e5 | 2.50e5 | 3.68e5 |

**Table B. Behaviour at τ = 100 ns, T = 0.1 s.**

| n [cps] | m (type I) | loss I | m (type II) | loss II | C = 1/(1−mτ) | N_raw | 1/√N | model error (nτ)²/2 |
|---|---|---|---|---|---|---|---|---|
| 1e3 | 999.9 | 0.010 % | 999.9 | 0.010 % | 1.00010 | 100 | 10.00 % | 0.000 % |
| 1e4 | 9 990 | 0.100 % | 9 990 | 0.100 % | 1.00100 | 999 | 3.16 % | 0.000 % |
| 1e5 | 99 010 | 0.990 % | 99 005 | 0.995 % | 1.01000 | 9 901 | 1.01 % | 0.005 % |
| 2e5 | 1.961e5 | 1.96 % | 1.960e5 | 1.98 % | 1.02000 | 19 608 | 0.71 % | 0.020 % |
| 5e5 | 4.762e5 | 4.76 % | 4.756e5 | 4.88 % | 1.05000 | 47 619 | 0.46 % | 0.125 % |
| 1e6 | 9.091e5 | 9.09 % | 9.048e5 | 9.52 % | 1.10000 | 90 909 | 0.33 % | 0.500 % |
| 2e6 | 1.667e6 | 16.7 % | 1.638e6 | 18.1 % | 1.20000 | 166 667 | 0.25 % | 2.000 % |
| 3e6 | 2.308e6 | 23.1 % | 2.223e6 | 25.9 % | 1.30000 | 230 769 | 0.21 % | 4.500 % |

**Table C. Residual systematic after correction**, from imperfect knowledge of τ. Exactly

```
δn/n = (n·τ) · (δτ/τ) ≈ L · (δτ/τ)
```

| loss L | δτ/τ = 2 % | 5 % | 10 % | 20 % |
|---|---|---|---|---|
| 1 % | 0.020 % | 0.051 % | 0.101 % | 0.202 % |
| 5 % | 0.105 % | 0.263 % | 0.526 % | 1.053 % |
| 10 % | 0.222 % | 0.556 % | 1.111 % | 2.222 % |
| 20 % | 0.500 % | 1.250 % | 2.500 % | 5.000 % |
| 30 % | 0.857 % | 2.143 % | 4.286 % | 8.571 % |

This is the headline result: **correction is cheap and forgiving.** A 10 % loss corrected
with a τ known only to 10 % leaves a 1.1 % systematic; the same 10 % loss left uncorrected
is a 10 % error.

**Table D. When does dead time matter more than counting statistics?** The uncorrected bias
`nτ` equals the single-gate Poisson noise `1/√(nT)` at

```
n* = (τ² T)^(−1/3)
```

| | τ=25 ns | 50 | 100 | 200 | 500 | 1000 |
|---|---|---|---|---|---|---|
| T = 0.01 s | 5.4e5 | 3.4e5 | 2.2e5 | 1.4e5 | 7.4e4 | 4.6e4 |
| **T = 0.1 s** | 2.5e5 | 1.6e5 | **1.0e5** | 6.3e4 | 3.4e4 | 2.2e4 |
| T = 1 s | 1.2e5 | 7.4e4 | 4.6e4 | 2.9e4 | 1.6e4 | 1.0e4 |

Below `n*` a single 0.1 s gate is noise-dominated and dead time is cosmetic. Above it —
**and always when gates are averaged over a sweep, which is the SweepMe! use case** — dead
time is the dominant error and must be corrected.

### 2.4 Uncertainty propagation (important, and non-obvious)

Dead time makes the raw counts **sub-Poissonian**. The gated counter is a renewal process
with interarrival `τ + Exp(n)`, mean `μ = τ + 1/n`, variance `σ² = 1/n²`, so asymptotically
`Var(N)/T = σ²/μ³` and the Fano factor is

```
F ≡ Var(N)/E[N] = 1/(1 + n·τ)² = (1 − m·τ)²
```

| n (τ=100 ns) | mτ | F | σ_N / √N |
|---|---|---|---|
| 1e4 | 0.0010 | 0.998 | 0.999 |
| 1e5 | 0.0099 | 0.980 | 0.990 |
| 5e5 | 0.0476 | 0.907 | 0.952 |
| 1e6 | 0.0909 | 0.826 | 0.909 |
| 2e6 | 0.167 | 0.694 | 0.833 |

Now propagate through the correction. With `n̂ = N/(T − Nτ)`:

```
dn̂/dN = T/(T − Nτ)²    ⇒    σ_n̂ = √(m/T)/(1 − mτ)
```

and since `n = m/(1 − mτ)`,

```
σ_n̂ / n̂  =  1 / √N_raw        (exactly, type I)
```

The variance reduction in the raw counts and the variance inflation from the correction
cancel exactly. **Practical rule for the driver: report the relative uncertainty of the
corrected rate as `1/√N_raw`, using the raw counts.** Using `1/√N_corrected` underestimates
it by `√(1 − mτ)`. Verified by Monte Carlo (4000 gates of 0.1 s): at n = 1e6, τ = 100 ns,
simulated Fano = 0.783 (predicted 0.826) and `sd(n̂)/mean(n̂) = 0.323 %` vs `1/√⟨N⟩ = 0.332 %`.

For type II the same quantity is `(1/√N)·√(1 − 2nτe^{−nτ})/(1 − nτ)`, which stays within 1 %
of `1/√N` for `nτ ≤ 0.1` and reaches +6 % at `nτ = 0.3`. Reference for the exact type-I/II/III
moments: Yu & Fessler, *Mean and variance of single photon counting with deadtime*,
Phys. Med. Biol. **45** (2000) 2043 —
<https://web.eecs.umich.edu/~fessler/papers/files/jour/00/pre/pmb,mav.pdf>

### 2.5 Measuring τ

Three methods, in increasing order of effort and fidelity. **τ must be measured with
random (Poisson) arrivals.** A periodic 1 MHz square wave counts perfectly while a 1 Mcps
Poisson train loses ~10 %; a periodic test tells you the counter's period resolution, not its
dead time.

**(a) Periodic self-test — bounds only (§1.7).** Gives the T7's minimum resolvable period and
pulse width. Use it to confirm the shaper width `W` is safely above the pin's limit. Do not
use it as τ.

**(b) Two-lamp method (optical analogue of the classic two-source method).** Two independent
light sources A and B, e.g. two LEDs on separate drivers. Measure `m_A`, `m_B`, `m_AB`, and
background `m_bg`. The familiar linearised formula

```
τ ≈ (m_A + m_B − m_AB) / (2·m_A·m_B)
```

is biased low — 1 % at 10 % loss, 8 % at 50 % loss, 14 % at 100 % loss. Instead solve the
exact type-I relation numerically for τ:

```
n(m_A) + n(m_B) = n(m_AB),   with  n(m) = m/(1 − mτ)
```

Bracket τ in a physical range (say 1–1000 ns) and check `m·τ < 1`; the equation admits
spurious roots outside that range. Statistical precision (Monte Carlo, τ = 100 ns, equal
sources, per-configuration integration time):

| n_A = n_B | 1 s each | 10 s each | 100 s each |
|---|---|---|---|
| 1e5 cps | ±31 % | ±10 % | ±3.2 % |
| 3e5 cps | ±6.0 % | ±1.9 % | ±0.6 % |
| 1e6 cps | ±1.0 % | ±0.3 % | ±0.1 % |

So: **run the two-lamp calibration at high rate** (≥ 3e5 cps, ideally near your intended
ceiling) for ~10 s per configuration and you get τ to a few percent — which per Table C is
plenty. Calibrating at low rate is nearly useless, because you are trying to measure a small
loss.

**(c) Attenuator-ladder fit (best, and it also identifies the model).** Illuminate with a
stable source and step a calibrated attenuator (NDs, or a variable aperture, or a linear
polariser pair). True rate is `n = n₀·A_k` with known relative transmissions `A_k`. Fit
`m_k` versus `A_k` with both models and one free `n₀`; the residuals discriminate type I from
type II — a distinction worth `L²/2` in accuracy (§2.2), i.e. it starts to matter above ~10 %
loss. Span at least a decade of rate, up past your intended ceiling.

**Also budget for:**
* **Dark counts.** The correction is nonlinear, so order matters: correct the *total*
  measured rate first, then subtract the (separately dead-time-corrected) dark rate.
* **Afterpulsing.** PMT afterpulses add counts correlated with real ones, partially masking
  dead-time loss and inflating variance above the Fano prediction. If the measured Fano
  factor exceeds `(1 − mτ)²` significantly at high rate, suspect afterpulsing and measure
  the interarrival-time histogram.
* **PMT linearity.** Anode current and dynode-chain linearity usually limit the useful rate
  before the T7 counter does. Check the tube's rated max count rate.

### 2.6 Recommended operating limits

Let `τ` be the calibrated system dead time and `m` the measured rate.

| Regime | Condition | Action |
|---|---|---|
| Green | `m·τ ≤ 0.001` (loss ≤ 0.1 %) | correction optional; apply anyway, it's free |
| Normal | `m·τ ≤ 0.05` | apply type-I correction; residual < 0.3 % with τ to 5 % |
| Caution | `0.05 < m·τ ≤ 0.20` | correct, **and** require the model type to be verified (§2.5c) and τ known to ≤ 5 %; flag the gate |
| Refuse | `m·τ > 0.20` | flag as out of range; reduce light. Model error alone is ≥ 2 % |
| Hard stop (type II only) | `m ≥ 1/(e·τ)` | reading is ambiguous; refuse to report a rate |

**Concrete numbers for a shaper set to W = 100 ns (τ_total ≈ 110–130 ns):**

* uncorrected, 0.1 % accuracy → **≤ ~8 kcps**
* corrected, ≤ 0.5 % total accuracy → **≤ ~400 kcps**
* corrected, ≤ 1 % total accuracy → **≤ ~1.5 Mcps**
* absolute ceiling → **~2 Mcps**; above that reduce W (at the cost of pin-level margin) or
  use a dedicated counting module.

If the application genuinely needs multi-Mcps with sub-1 % accuracy, the T7's filtered DIO
input is the wrong front end; that is a job for a dedicated photon-counting card or a TDC.

---

## Part 3 — Implementation notes for the driver

### 3.1 Electrical interface (get this right first)

* T7 DIO are 3.3 V logic, 5 V tolerant. Input thresholds: low below ≈ 0.9 V, high above
  ≈ 2.1 V (device-specific values in Appendix A-2).
  <https://support.labjack.com/docs/13-0-digital-i-o-t-series-datasheet>
* **NIM levels will not work.** A NIM fast-negative output (−0.8 V into 50 Ω) never crosses
  the T7's high threshold. Use a NIM→TTL converter.
* On the T7, FIO lines have ≈ 550 Ω series impedance and EIO/CIO/MIO ≈ 180 Ω. CIO2 is
  therefore also the better choice electrically for fast edges. CIO lines are on the DB15 —
  use a CB15 breakout, keep the lead short, and series-terminate at the driver.
* **Watch for double counting from ringing.** LabJack's own troubleshooting note is that
  noisy/fast edges can produce multiple counted edges per real pulse, and suggests exactly
  this test: feed the signal to CIO2 with a high-speed counter and see whether you get more
  counts than expected; a small RC (e.g. 1 kΩ + 10 nF for a 16 kHz corner — scale to your
  pulse width) fixes it.
  <https://support.labjack.com/docs/configuring-reading-frequency>
  A double-counting fault looks like *negative* dead time (super-linear response), so include
  a linearity check that can detect slope > 1.
* Verify the pulse at the CIO2 terminal with a scope (≥ 200 MHz, ≥ 10× probe), not at the
  discriminator output. The pin's series R plus cable capacitance is where narrow pulses die.

### 3.2 Driver data model

Always persist the raw, uncorrected quantities so that corrections stay reversible:

| Field | Type | Notes |
|---|---|---|
| `counts_raw` | int | exact integer from the modular difference |
| `dt_s` | float | from `CORE_TIMER`, and/or `k / ScanRate_actual` |
| `rate_measured` | float | `counts_raw / dt_s` |
| `tau_s` | float | calibration parameter, user-settable, default 0 = no correction |
| `deadtime_model` | enum | `none` \| `type1` \| `type2` |
| `correction_factor` | float | `C`, recorded per gate |
| `rate_corrected` | float | `C · rate_measured` |
| `rate_sigma` | float | `rate_corrected / sqrt(counts_raw)` |
| `flags` | bitfield | loss>5 %, loss>20 %, ambiguous (type II), scan backlog, LJM −9999 seen, dt mismatch |

### 3.3 Correction routine

```python
def correct(counts_raw, dt_s, tau_s, model="type1"):
    m = counts_raw / dt_s
    if tau_s <= 0 or model == "none":
        return m, m / max(counts_raw, 1)**0.5, 0
    flags = 0
    x = m * tau_s                       # = fractional loss for type I
    if x > 0.05:  flags |= LOSS_GT_5
    if x > 0.20:  flags |= LOSS_GT_20
    if model == "type1":
        if x >= 1.0:
            raise ValueError("m*tau >= 1: unphysical, tau or wiring is wrong")
        n = m / (1.0 - x)
    else:                               # type II
        if x >= 1/math.e:
            flags |= AMBIGUOUS          # do not report a rate
            return None, None, flags
        n = -lambertw(-x, 0).real / tau_s
    return n, n / math.sqrt(counts_raw), flags
```

Note `σ = n/√N_raw`, not `√N_corrected`.

### 3.4 Firmware / configuration checklist

* T7 firmware ≥ 1.0071 for streamable `CORE_TIMER` and `STREAM_DATA_CAPTURE_16`;
  ≥ 1.0283 recommended overall.
* Do not enable any interrupt-based DIO_EF concurrently — it steals processor time and caps
  edges at 20 k/s during stream.
* Streaming takes exclusive control of the analog subsystem: analog inputs cannot be read
  via command-response while a stream runs. If the sweep also needs an AIN, put it in the
  same scan list — and note that an AIN is itself a legal guard channel, so one
  added at the head of the list replaces `CIO_STATE` rather than adding to it.
* Prefer Ethernet over USB for large `ScansPerRead`; USB is fine at 5 ksamples/s.
* Set `DIO18_EF_INDEX = 7` only while `DIO18_EF_ENABLE = 0`; changing the index of an enabled
  DIO_EF throws an error.

---

## References

**LabJack documentation**
1. High-Speed Counter (DIO_EF index 7): <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>
2. Interrupt Counter and edge-rate limits: <https://support.labjack.com/docs/13-2-9-interrupt-counter-t-series-datasheet>
3. Stream Mode, 32-bit registers, `STREAM_DATA_CAPTURE_16`: <https://support.labjack.com/docs/3-2-stream-mode-t-series-datasheet>
4. Stream Timing, clock accuracy, buffers: <https://support.labjack.com/docs/3-2-1-stream-timing-t-series-datasheet>
5. Stream Scan Timing ("no notable jitter"): <https://support.labjack.com/docs/stream-scan-timing>
6. Stream data rates, minimum scan rate 0.0157 Hz: <https://support.labjack.com/docs/a-1-1-stream-data-rates-t-series-datasheet>
7. Special stream modes (external clock on CIO3, triggers): <https://support.labjack.com/docs/3-2-2-special-stream-modes-t-series-datasheet>
8. EF Clock Source (Clock0/1/2, 80 MHz base): <https://support.labjack.com/docs/13-2-1-ef-clock-source-t-series-datasheet>
9. Digital I/O overview, logic thresholds: <https://support.labjack.com/docs/13-0-digital-i-o-t-series-datasheet>
10. Appendix A-2 Digital I/O specifications: <https://support.labjack.com/docs/a-2-digital-i-o-t-series-datasheet>
11. Lua library, interval jitter, 32-bit float limitation: <https://support.labjack.com/docs/25-3-labjack-library>
12. Lua script performance: <https://support.labjack.com/docs/25-4-lua-script-performance>
13. Command-response speed benchmarks: <https://support.labjack.com/docs/high-speed-command-response-sample-rates>
14. `eStreamStart` (LJM): <https://support.labjack.com/docs/estreamstart-ljm-user-s-guide>
15. Counter/frequency troubleshooting, extra-edge test: <https://support.labjack.com/docs/configuring-reading-frequency>
16. Hardware overview, `CORE_TIMER` = core clock / 2: <https://support.labjack.com/docs/4-0-hardware-overview-t-series-datasheet>

**Dead time and counting statistics**
17. G. F. Knoll, *Radiation Detection and Measurement*, 4th ed. (Wiley, 2010), §4.VII — the
    canonical derivation of both models and the two-source method.
18. J. W. Müller, "Dead-time problems," *Nucl. Instrum. Methods* **112** (1973) 47–57.
    <https://doi.org/10.1016/0029-554X(73)90773-8> — renewal-theory treatment; interval
    distributions and the resulting counting statistics.
19. J. W. Müller, "Some formulae for a dead-time-distorted Poisson process,"
    *Nucl. Instrum. Methods* **117** (1974) 401–404.
    <https://doi.org/10.1016/0029-554X(74)90295-9>
20. J. W. Müller, "Generalized dead times," *Nucl. Instrum. Methods A* **301** (1991) 543.
    <https://doi.org/10.1016/0168-9002(91)90021-H> — dead times in series.
21. D. F. Yu and J. A. Fessler, "Mean and variance of single photon counting with deadtime,"
    *Phys. Med. Biol.* **45** (2000) 2043–2056. <https://doi.org/10.1088/0031-9155/45/7/324>
    Preprint: <https://web.eecs.umich.edu/~fessler/papers/files/jour/00/pre/pmb,mav.pdf>
    Exact means and variances for type I, II, and pile-up (type III) systems.
22. S. Pommé, "Uncertainty of nuclear counting," *Metrologia* **52** (2015) S3.
    <https://doi.org/10.1088/0026-1394/52/3/S3> — uncertainty on loss-corrected counts;
    open access.
23. S. Pommé, "Time-interval distributions and counting statistics with a non-paralysable
    spectrometer," *Nucl. Instrum. Methods A* **437** (1999) 481–489.
    <https://doi.org/10.1016/S0168-9002(99)00789-6>
24. S. Usman and A. Patil, "Radiation detector deadtime and pile up: a review of the status
    of science," *Nucl. Eng. Technol.* **50** (2018) 1006–1016.
    <https://doi.org/10.1016/j.net.2018.06.014> — survey including hybrid models.
25. G. Vannucci and M. C. Teich, "Effects of dead time on photocounting distributions,"
    *Appl. Opt.* **17** (1978) 2861. <https://doi.org/10.1364/AO.17.002861> — photon-counting
    (rather than nuclear) framing of the same problem.
26. R. M. Corless et al., "On the Lambert W function," *Adv. Comput. Math.* **5** (1996) 329.
    <https://doi.org/10.1007/BF02124750> — for the type-II inversion; `scipy.special.lambertw`.
