# T7 PMT counting — the integrated picture

Four documents accumulated here, each superseding parts of the ones before it.
This file is the reconciliation: what actually governs, what is dead, and the
places where the documents are internally inconsistent or approximate.

**Read this first, then Communique 4.** If this file and a communique disagree,
this file is wrong and should be fixed — the communiques are the authority.

| Document | Role | Status |
|---|---|---|
| [`T7_PMT_counting_spec.md`](T7_PMT_counting_spec.md) | Full reasoning: gating, timing, dead-time theory, electrical interface | Background. Its §2.6 numbers are superseded |
| [`CLAUDE_CODE_BRIEF.md`](CLAUDE_CODE_BRIEF.md) | Communique 2 — acquisition and correction contract | Governs, except τ and pin choice |
| [`CLAUDE_CODE_LOOPBACK_TEST.md`](CLAUDE_CODE_LOOPBACK_TEST.md) | Communique 3 — PWM→counter loopback self-test | Governs. Offline maintenance action only |
| [`CLAUDE_CODE_CHANNELS.md`](CLAUDE_CODE_CHANNELS.md) | Communique 4 — per-channel dead time, as wired | **Governs τ, model, pins, limits** |
| [`CLAUDE_CODE_MONOTONICITY.md`](CLAUDE_CODE_MONOTONICITY.md) | Communique 5 — the turnover guard, and 9302 specs | **Governs the saturation guard**; supplies real 9302 numbers |
| [`CLAUDE_CODE_590A.md`](CLAUDE_CODE_590A.md) | Communique 6 — how bad the 590A actually is | **Governs channel B's ceiling and its error budget** |
| [`CLAUDE_CODE_LABJACK_LIMITS.md`](CLAUDE_CODE_LABJACK_LIMITS.md) | Communique 7 — what the T7 itself costs on channel A | Confirms the shipped channel A numbers. Its loopback figure is superseded by 8 |
| [`CLAUDE_CODE_REARM_TEST.md`](CLAUDE_CODE_REARM_TEST.md) | Communique 8 — how to actually measure τ_A | **Governs the re-arm measurement.** Not implemented — see status |
| [`analysis/`](analysis/) | Scripts the numbers came from | Reproduces the brief's tables |

## The parameter set that governs

Exactly one channel is active at a time. Communique 4 §4.

| | Channel A | Channel B |
|---|---|---|
| Detector | Hamamatsu H8259 counting head | Hamamatsu R7154 → ORTEC 590A |
| Pin | **CIO0 / DIO16** | **CIO1 / DIO17** |
| Model | type I (non-paralyzable) | **type II (paralyzable)** |
| τ min / nom / max | 55 / **67** / 80 ns | 800 / **1100** / 2200 ns |
| δτ | ±12.5 ns | ±700 ns |
| 1 % ceiling | ~800 kcps | **~10.8 kcps uncorrected** (Communique 6) |
| Hard cap | 1 Mcps | 100 kcps (nothing defensible above) |
| Correcting is | worth 4.2x more usable rate | **worth 0.6x -- it hurts** |
| Loopback clock | Clock**2** | Clock**1** |
| τ dominated by | the T7's re-arm, not the module | the 590A's shaping |

I reproduced every number in Communique 4's §2.3 and §3.2 budget tables
independently — `m`, loss, `C`, both ceilings, and both turnover rates all check
out. One column does not; see [approximations](#approximations-in-the-published-tables).

## What is superseded

**The counter pin.** Earlier documents specify DIO18 / CIO2, on the grounds that
it is the only T7 high-speed counter with no clock conflict. That is still true
in general, but this installation is wired to CIO0 and CIO1, and Communique 4
§1.1 shows the conflicts only bite when you need two counters *and* a clock
simultaneously — which one-channel-at-a-time operation avoids. **CIO2 is not
used.** Any code defaulting to DIO18 is wrong.

**A single global τ.** The brief's `W = 100 ns → τ_nom = 173 ns, δτ = ±32 ns`
budget assumed a shaped pulse and one set of parameters. The two channels differ
by a factor of 16 in τ and ~60 in usable rate, and by *model type*. They must
not share correction parameters.

**A single global model.** The brief defaults to `type1`. Channel B is type II
and turns over; applying type I to it would silently under-report.

**The accuracy ceilings.** Three different figures appear for "1 %":

| Source | δτ assumed | 1 % ceiling |
|---|---|---|
| Brief §2.3 | ±32 ns | 308 kcps |
| Loopback intro | ±13 ns (post-calibration) | 800 kcps |
| Spec §2.6 | ±10 ns implied | ~1.5 Mcps |
| **Communique 4, channel A** | **±12.5 ns** | **800 kcps** |
| **Communique 4, channel B** | **±700 ns** | **14 kcps** |

Because `∂n/∂τ = n²` exactly for type I, the ceiling is just `target / δτ` — so
these were never competing claims, only different states of knowledge about τ.
Channel A arrives at ±12.5 ns from datasheet reasoning alone (30 ns module pulse
plus a 25–50 ns T7 re-arm), which is why it lands on the same 800 kcps the
loopback document promised *after* calibration.

## The gate comes from the scan clock, not from CORE_TIMER

This is the one design choice most likely to be made the wrong way round, so it
is worth stating plainly. Communique 2 requires:

```python
dt_s   = scans_per_gate / scan_rate_actual        # the measurement
dt_chk = ((tic1 - tic0) % 2**32) / 40e6           # only a check
if abs(dt_chk - dt_s) > 1e-4 * dt_s:
    flags |= TIMING_FAULT
```

`CORE_TIMER` has 25 ns resolution against the scan clock's ~20 ppm, so it looks
like the better source. It is not, because it is a 32-bit counter that wraps
every 107.4 s: in the *primary* path a missing modulo silently corrupts one gate
every ~107 s, while in the *check* path the identical bug produces a loud
spurious `TIMING_FAULT`. Same bug, inverted consequence. Keep it in the scan
list — two samples per scan buys "the device agrees" rather than "the datasheet
says" — but never divide by it.

For scale: the timing requirement is ~50 µs out of 0.1 s (500 ppm) and the scan
clock delivers 20 ppm, a 25× margin, free. The dead-time systematic is 0.1–7 %,
i.e. **100–1000× larger than the entire timing budget.** Everything expensive
here is downstream of τ, not of the clock.

Two consequences that are easy to miss:

- **Never difference across a stream stop/start, or any gap of unknown length.**
  The modulo is only valid if fewer than 2³² true counts elapsed — 71 min at
  1 Mcps, 12 h at 100 kcps. Inside a running 1 kHz stream that margin is about
  four million fold, so the modulo is exact; across a pause it is a silent lie.
  `StreamCounter.start()` therefore drops any carried scans.
- **Persist the absolute `cnt` and `tic` per gate, not just the differences.**
  Two extra columns (`counter_abs`, `core_timer_abs`), and they make any wrap,
  gap or fault diagnosable offline and allow re-binning.

**Never reset either quantity.** `CORE_TIMER` is free-running and read-only, so
there is nothing to reset. Resetting the *counter* needs `READ_A_AND_RESET` or a
DIO_EF disable/enable, both of which discard 10–30 µs of live time — a 100–300 ppm
bias of unknown sign out of a 0.1 s gate, consuming a fifth to a half of the
entire timing budget, to protect against a modular-subtraction bug that cannot
occur inside a running stream. If an absolute time anchor is wanted, read a wall
clock once per sweep point (the host clock, or `RTC_TIME_S` on a T7-Pro with
firmware ≥ 1.0297) — one read per point, no effect on any gate.

## Channel B: correcting it is worse than not

Communique 6 is the most consequential revision so far, and its second rev
retracts part of its own first. Two things are true and neither is about knowing
tau better.

**A dead-time model is the wrong functional form for this chain.** There is a
pile-up *gain* term — a PMT counting single photons has ~30 % of real
photoelectrons below the LLD, and two of those inside the peaking time can sum
*over* threshold, creating a count that would not exist at low rate. It is first
order in `n·tau` with the **opposite sign** to the loss, so the raw data look
more linear than the physics is. The coefficient is `(1−eps)²·p_sum`, **not**
`(1−eps²)·p_sum`: the extra count needs *neither* pulse to clear the LLD alone.
That is 0.045 at eps = 0.7, roughly 5× smaller than an earlier draft claimed;
bracketed as `g ∈ [0.03, 0.30]`, nominal 0.15. And past ~0.3 shaped-pulse duty
the baseline restorer runs out of baseline, making detection efficiency itself
rate-dependent.

**But the decisive point is asymmetry, not magnitude.** The raw measured rate
errs *gently*: always low, by roughly `n·tau`, never blowing up. The paralyzable
inversion errs *violently*, because it diverges as `m·tau → 1/e`. Over-estimating
tau over-corrects catastrophically; under-estimating it stays small:

| True n | Raw error | Corrected, best tau edge | Corrected, worst tau edge |
|---|---|---|---|
| 10 kcps | −0.9 % | −0.1 % | +1.3 % |
| 60 kcps | −5.4 % | −0.8 % | **+9.3 %** |
| 100 kcps | −8.8 % | −1.3 % | +18.4 % |
| 200 kcps | −16.4 % | −2.3 % | **+119 %** |

Where the reported value is 10 % wrong:

| | 10 % error at |
|---|---|
| correcting, tau_used = 2.2 µs (band edge) | **64 kcps** |
| **not correcting at all** | **115 kcps** |
| correcting, tau known exactly | 290 kcps |

So **as shipped, the correction costs a factor of 0.6.** Break-even needs tau to
about ±45 %; the band is ±64 %. The pile-up gain barely matters by comparison
(g = 0 gives 72 kcps against 64 at g = 0.15) — **the tau band is what sets the
ceiling.** I reproduced all of this from `analysis/budget10b.py`.

What the driver does, per Communique 6 §3.2's explicit instruction:

| | |
|---|---|
| Channel B's default `deadtime_model` | **`"none"`** — the tau band is 127 % of nominal, past the 50 % break-even |
| Every gate flagged | `TAU_BAND_PAST_BREAKEVEN` — factual whether or not the correction was then applied |
| New advisory column | `loss_expected` — the fraction the raw rate is expected to be low by, from `m·tau·(1−g)`. Bounded, monotonic, and it cannot blow up |
| Explicit GUI override to `type2` | still honoured; the flag stays, and `correction_factor` shows whether it was applied |
| Above ~10.8 kcps (1 % uncorrected) | `RESPONSE_NOT_MODELLED` |
| Duty ≥ 0.3 | `BLR_DEGRADED` |
| tau floor | never below the 500 ns SCA output width, whatever the shaping |

`loss_expected` tracks the document's raw-error column: 0.28 / 0.93 / 2.73 /
8.53 % against a documented 0.3 / 0.9 / 2.8 / 8.8 %.

**Only a paralyzable chain can be made worse by correcting.** Type I has no
divergence, so channel A and the future 9302 chain always benefit — 4.2× and
7.1× more usable rate respectively. The gate is applied to `type2` only.

**The fix is not a better tau alone, but tau is where the leverage is.** Getting
δτ/τ from 64 % to 20 % moves the 10 % ceiling from 64 to 174 kcps and makes
correcting worth doing at all. Either measure an empirical response curve against
a calibrated attenuator ladder across the whole operating range — which also
avoids the Lambert-W divergence, since you never extrapolate — or retire the 590A
for the 9302, which moves the 10 % ceiling to ~6 Mcps, beyond anything else in
the chain.

## Things to get right, in order of how badly they bite

**1. The clock preamble, or nothing counts.** T7 firmware enables Clock0 by
factory default, and Clock0 blocks *both* CIO0 and CIO1. Neither channel counts
out of the box, and it fails silently. Every session must begin:

```text
DIO_EF_CLOCK0_ENABLE = 0        # MANDATORY
DIO_EF_CLOCK1_ENABLE = 0
DIO_EF_CLOCK2_ENABLE = 0
```

Then read back `DIO{n}_EF_ENABLE` after enabling the counter and abort if it is
0 — a clock conflict fails *at enable time*, silently.

**2. Channel A's termination. As built: 560 Ω, and it works.** Communique 4 §1.2
only considers 50 Ω versus open, and warns off 50 Ω. The rig actually runs 560 Ω
at the T7 end, which the arithmetic supports — the module is +2.0 V into 50 Ω,
i.e. 4.0 V open-circuit from a ~50 Ω source:

| Termination at the T7 | Amplitude at the pin | vs the ~2.1 V threshold |
|---|---|---|
| 50 Ω | 2.00 V | **0.95× — below threshold** |
| **560 Ω (installed)** | **3.67 V** | **1.75×** |
| open (Communique 4's advice) | 4.00 V | 1.90× |

So 560 Ω keeps most of the amplitude while damping the line better than leaving
it open, and 50 Ω remains the one thing not to do. Recorded as
`termination_ohm` on channel A.

This also voids the lumped-RC cable table in the brief §2.1 *for channel A* —
with a real 50 Ω driver into coax it is a transmission line, not a lumped load.
The residual is only the T7's own 180 Ω into ~15 pF ≈ 3.4 ns. The lumped analysis
still applies to the loopback test, whose source is the T7's own 550 Ω FIO pin.

**3. Whether 30 ns pulses are countable at all — treated as settled.** The H8259
emits 30 ns; the T7's minimum countable high time is unpublished and estimated at
25–50 ns. Communique 4 calls measuring this the single highest-value measurement
in the project, because if it lands above 30 ns then channel A loses counts in a
width-dependent, non-Poissonian way that no correction repairs.

Channel A is reported working with the 560 Ω termination above, so this is taken
as resolved and the width ladders are **not** run by default — the self-test's
default scope validates the acquisition chain only.

I earlier flagged that "counts appear at plausible rates" and "counts are
*complete*" are different claims. Communique 7 §6 narrows that usefully for
channel A: because the H8259 emits a fixed-amplitude, fixed-width digital pulse,
there is no mechanism for a partial width-dependent deficit — it either counts or
it does not. So the caution was overstated in that direction.

The genuinely *silent* failure on this channel is the opposite sign: **double
counting from ringing**, which adds counts in proportion to rate and looks like
negative dead time. A 50 Ω back-matched source into a high-impedance far end
should not produce it, but a T-connector, a mismatched cable, or a 50 Ω
terminator at the T7 would. It cannot be represented by any correction model, so
check for a super-linear response against an attenuator rather than trying to
fit it. The loopback's extra-edge check covers the T7 side of this.

**4. τ_B tracks the 590A shaping switch.** `τ_B ≈ 2.2 × shaping`. Make the
shaping a required parameter and record it per gate. A silently wrong τ_B by a
factor of 3 is the likeliest long-term data-quality failure here.

> **Implementation note — the GUI defaults this now.** It is still a required
> argument to `channels.resolve()` and still recorded per gate, but the GUI
> supplies the shortest switch position (0.5 µs, the reference the τ table is
> stated at) rather than blocking acquisition until it is set. The reason is
> Communique 6: the τ_B band is 127 % of nominal at *every* shaping setting —
> the scaling is multiplicative, so the fraction is invariant — which is past
> break-even, so the correction is withheld and the raw rate reported. A wrong
> shaping therefore scales **no reported rate**, only `tau_used_s`,
> `loss_expected` and `m_tau_max`. It regains teeth only if the model is forced
> back to `type2`, where it arms the ambiguity guard and the shortest setting is
> the most permissive — so `initialize()` logs which value is in force. See
> [the driver README](../Logger-LJ_DJW_Counter/README.md#why-the-shaping-defaults-now).

**5. Type II turns over, and inference cannot catch it.** Measured rate peaks at
`1/(eτ)` — 334 kcps at τ = 1.1 µs, 167 kcps at the 2.2 µs worst case — then
*falls*, so one measured rate maps to two true rates.

Communique 5 rejects the obvious guard. Flagging a decrease versus the previous
gate fires on noise about half the time for a stationary source: quieting it to
1 % false positives needs a 3.3σ threshold, which at 10 kcps on 0.1 s gates is a
**10.4 % decrease** — larger than the drift it was meant to catch. It also fires
on physics, since the swept variable is usually wavelength, position or delay,
where the rate legitimately rises and falls; it would trigger on the falling edge
of every emission peak. And two of the three chains are type I, which is
monotonic and bounded by `1/τ`, so arming it there is pure false-positive
generation. What is built instead:

- **Per-gate, passive:** `m_tau_max` as a data column, plus a soft
  `NEAR_TURNOVER` flag at `m·τ_max ≥ 0.15` — 68 kcps on channel B, where the
  systematic is already near 7 %. Armed **only** for `type2`.
- **Active, manual:** the `verify_deadtime_branch` action. It measures, you
  reduce the flux by a known factor, it measures again. Rate rose ⇒ `SATURATED`.
  Rate barely moved ⇒ near the turnover. Rate fell ⇒ principal branch confirmed.
  A positive test; everything else is inference.
- **Not wired to the sweep drive value**, which would add coupling for a test
  that is invalid whenever the swept quantity is not monotonic in flux.

**The residual blind spot, stated rather than papered over:** the hard guard uses
τ_max = 2.2 µs and so fires for any `m ≥ 167 kcps`. Working back up the upper
branch at τ_nom, the region that escapes detection is **true rates above
~2.4 Mcps on channel B** — about 24× the 100 kcps cap, and reachable with the
room lights on. The branch-verification action is the only protection there.

## What the T7 does not limit

Communique 7 §5 confirms four assumptions this design rests on, which is worth
recording because they are the things that get worried about first:

- **CPU per edge: zero.** The high-speed counter is hardware. The 70 k / 20 k
  edges-per-second ceiling belongs to the *interrupt* counter (`DIO_EF_INDEX = 8`),
  which this design deliberately does not use.
- **Stream load: irrelevant, and rate-independent.** Five samples per scan at
  1 kHz is 5 ksamples/s of a 100 ksamples/s budget, and it does not scale with
  count rate at all.
- **The 32-bit wrap is not a rate limit.** 72 min at 1 Mcps, 4.8 min even at the
  14.9 Mcps counter asymptote, sampled every 1 ms — the modular difference is
  never ambiguous *inside a running stream*. (Across a stop/start it is, which is
  why `start()` drops carried scans.)
- **Gate timing at 20 ppm** is three orders of magnitude below the dead-time
  error. Counts per gate are exact in float64 (94 k at 1 Mcps).

Channel A's δτ is worth one more line: **all ±12.5 ns of it is the T7's unknown
re-arm.** The module's own 35 ns pulse-pair resolution is subsumed by the
composite 55–80 ns, so its datasheet uncertainty does not propagate. Every part
of channel A's post-correction error is the LabJack's.

## Approximations in the published tables

**Channel B's `sys` column is linearised, and understates.** Both budget tables
compute `sys = n·δτ`, which is exact for type I. For type II,
`dn/dτ = n²/(1−nτ)`, so the true band carries an extra `1/(1−nτ)` and is
asymmetric:

| n | table `sys` | exact band | |
|---|---|---|---|
| 1e3 | 0.07 % | 0.07 % | agree |
| 1e4 | 0.70 % | 0.72 % | agree |
| 3e4 | 2.10 % | 2.26 % | +8 % |
| 1e5 | 7.00 % | **9.35 %** | +34 % |

The brief's §3 correction code already specifies `sys = 0.5·(n_hi − n_lo)`, "the
exact band, not the linearised n²·dtau", so the *implementation* is correct and
only the tables are approximate. At channel B's 14 kcps ceiling the inflation is
1.6 %, so the ceiling stands; the discrepancy only matters at rates B should not
be operating at anyway. Implement the exact band and do not reproduce the
linearised column as if it were the uncertainty.

**σ_stat for type II is not rigorously justified.** The rule
`σ_stat = n/√N_raw` rests on the raw counts being sub-Poissonian with Fano
factor `(1 − mτ)²`, whose reduction cancels the correction's variance inflation.
That derivation is type I. For a paralyzable system the variance differs, so on
channel B treat `n/√N_raw` as a serviceable approximation rather than an
identity, and do not claim better.

## What the loopback test is really worth

Its stated benefit is δτ ±32 → ±13 ns. But channel A is *already* at ±12.5 ns
from datasheet reasoning, so there is little τ left to win there — and channel B
is dominated by the amplifier, which the loopback cannot see at all.

Two things, and I had the second one wrong.

**`min_high`** — whether the H8259's 30 ns pulses get counted at all. Channel A
is reported working, so that is treated as settled and the width ladders are off
by default. Communique 7 §6 adds a reassurance: this mode fails *loudly*. The
H8259 output is fixed-amplitude and fixed-width, so there is no pulse-to-pulse
variation to produce a partial, plausible-looking deficit — either the
synchroniser clears or it does not, and the symptom is counts near zero.

**Pinning the T7's re-arm time, worth somewhere between 0.8× and 3.4×.** All of
channel A's ±12.5 ns is the T7's unknown re-arm — Communique 7 §3, and the
module's own 35 ns is entirely subsumed, so its datasheet uncertainty does not
propagate at all. Measuring it is therefore the only way to improve channel A.

How much it is worth has been revised twice and the third figure is the one to
use. I first wrote that there was little to win; Communique 7 said ±3 ns and
3.3 Mcps; **Communique 8 §5 corrects that to δτ ≈ ±4 to ±16 ns and a 1 % ceiling
of 0.6–2.7 Mcps**, because the measurement is quantised at one 12.5 ns tick
(±6.25 ns from quantisation alone) and the loopback's 550 Ω source makes it an
upper bound rather than a value:

| If `min_period` comes back as | τ_nom | δτ | 1 % ceiling |
|---|---|---|---|
| 62.5 ns | 58.8 ns | ±3.7 ns | 2.7 Mcps |
| 75.0 ns | 65.0 ns | ±10.0 ns | 1.0 Mcps |
| 87.5 ns | 71.2 ns | ±16.2 ns | 0.62 Mcps |

So it is a real gain in the good case and **worse than the a-priori estimate in
the bad one** — and a bad outcome is itself the signal to fit the 100 ns one-shot.
Not guaranteed, which is worth knowing before spending an afternoon on it. One
fast logic buffer (74LVC1G17) between FIO0 and the coax turns the bound into a
measurement and collapses δτ to the ±6.25 ns quantisation floor.

Beyond that the acquisition-chain validation stands on its own: plumbing, gate
scaling and rollover check the counter enable, the 32-bit reconstruction,
`scans_per_gate` and the modular difference against a count the crystal fixes
exactly. That is the default scope, about five seconds.

There is also a contingency in the `min_low` half. `tau_max` uses the measured
re-arm time while `tau_min` keeps the 25 ns synchroniser floor — correct, because
the loopback reads ~3× slow (730 Ω versus 230 Ω), but it means the band is
`(min_low + 35) − 35`:

| Measured `min_low` | δτ | |
|---|---|---|
| 25 ns | ±12.5 ns | the advertised result |
| 50 ns | ±25 ns | no better than the datasheet prior |
| ≥ 90 ns | ≥ ±32.5 ns | worse than not calibrating |

So keep the jumper short, and if `min_low` comes back large do not seed τ from
it. Run Test 8 (capacitor loading) instead, which separates the synchroniser
from the RC and yields a real number rather than a bound.

Per Communique 4, run the full ladder set on **channel A only**. Channel B needs
just Tests 1–3 (plumbing, gate scaling, rollover) to confirm the acquisition
path — its microsecond dead time makes the T7's nanosecond limits irrelevant.

## Implementation status

| Piece | Where | State |
|---|---|---|
| Per-channel parameters | [`channels.py`](../Logger-LJ_DJW_Counter/channels.py) | done |
| Swappable front ends, τ composition | `channels.py` | done |
| Clock preamble, counter enable + read-back verify | [`t7_stream.py`](../Logger-LJ_DJW_Counter/t7_stream.py) | done |
| Stream, 32-bit reconstruction, gate extraction | `t7_stream.py` | done |
| Loopback ladders, PWM sequencing, sidecar | [`loopback_selftest.py`](../Logger-LJ_DJW_Counter/loopback_selftest.py) | done |
| Dead-time correction, exact bands, flags, guards | [`deadtime.py`](../Logger-LJ_DJW_Counter/deadtime.py) | done |
| `m_tau_max` column + `NEAR_TURNOVER` soft flag | `deadtime.py` | done |
| `verify_deadtime_branch` action | `main.py` | done |
| Loopback self-test as a driver action | `main.py`, `loopback_selftest.py` | done |
| Absolute `counter_abs` / `core_timer_abs` anchors | `t7_stream.py` | done |
| Gate averaging + Fano variance diagnostic | `deadtime.py`, `main.py` | done |
| Communique 8's 2-D re-arm matrix | `loopback_selftest.py` | **not built** — see below |
| `measure()` on the stream path | [`main.py`](../Logger-LJ_DJW_Counter/main.py) | done |

All of it is wired: `measure()` runs on the stream path, and the old
command-response gate is gone. Nothing has yet run against a real T7.

### Communique 8 is filed but not implemented

It replaces Communique 3's Test 6 with a 2-D matrix — sweep `CONFIG_A` (high
time) *and* `ROLL` (period), 59 valid points, ~18 s — and the extra dimension is
the point: it separates the T7's **output** limitation from its **counter input**
limitation. At `CONFIG_A = 2` the FIO output has only 25 ns through 550 Ω to
reach full swing, so a failure there may be the driver rather than the counter.
`min_period` flat across columns means the counter is the limit and the result is
clean; `min_period` shortening as `CONFIG_A` grows means the narrow-pulse
failures were the output stage.

It also reframes the quantity: **don't measure "re-arm", measure τ_A directly** —
fix the high time at the module's 30 ns and shrink the period until counts stop
tracking. Re-arm is then `τ_A − 30 ns` if anyone wants it for a report, and
nothing in the driver uses it.

Four implementation points, the first two of which the existing
`low_time_ladder()` would get wrong:

- **Expected counts depend on `ROLL` only, never on `CONFIG_A`** — one rising
  edge per period whatever the duty. Sweeping `ROLL` changes the frequency, so
  `expected` must be recomputed per point. Test 5 has a constant 1000 per gate,
  and carrying that constant into a `ROLL` sweep is the easy mistake.
- **Writing `CONFIG_A` before `ROLL_VALUE` has loaded** throws error 2565, and
  since the sweep drives `ROLL` down *toward* `CONFIG_A` this is most of the
  sweep rather than a corner case. The existing teardown-and-rebuild `set_pwm()`
  already handles it.
- Pass criterion is `|measured − expected| ≤ 1 count`, **absolute, not a
  percentage**: at 2.67 M expected counts one count is 0.4 ppm, so an absolute
  criterion is far more sensitive at the high-rate end.
- `passed` must be monotonic in `ROLL` within a column. If it is not, the test is
  wrong rather than the hardware — worth an explicit assertion.

I verified its arithmetic before filing: 59 valid points, 18 s at 305 ms each,
±6.25 ns from one 12.5 ns tick, and all three outcome rows of the δτ table.
`analysis/rearm_matrix.py` reproduces the matrix.

**Deliberately not implemented, and this is the reason.** Seven communiques have
now revised each other's parameters — the counter pin, τ three times, the pile-up
coefficient by 5×, whether to correct channel B at all, and this loopback figure
twice. Meanwhile the acquisition path, which is fixed by the T7's registers
rather than by PMT physics, has not moved since it was written. There are 728
checks and zero hardware measurements: parameter refinement cannot converge from
the desk. Communique 8 is the item to build *when* the measurement is going to be
run, and its spec is complete enough to build from directly.

The correction layer carries **no scipy dependency**, as anticipated. Type II
needs Lambert W₀, but substituting `u = nτ`, `y = mτ` turns the inversion into
`u·e^(−u) = y` on `u ∈ [0, 1]`, monotonic from 0 to 1/e, so a bracketed solve
suffices. It agrees with `scipy.special.lambertw` to 5.8e-15 where scipy is
importable, and round-trips its own forward model to 1.1e-15 everywhere. Worth
keeping: `deadtime_model.py` in `analysis/` still imports scipy, and the scipy in
this machine's base conda environment is ABI-broken against its numpy — a runtime
dependency on it would have been a live failure, not a hypothetical one.

## Swappable front ends on channel B

The 590A is expected to be replaced by an ORTEC 9302, and later a Stanford
SR400. `channels.FRONTENDS` holds each, and τ is *composed* rather than tabulated:

> Series dead times do not add — the longer stage dominates and the shorter
> contributes nothing. The T7 stage's own dead time is the presented pulse width
> **plus** its re-arm, because it cannot see a new edge until the current pulse
> has gone low and the re-arm has elapsed. So
> `τ = max(front-end τ, presented_width + rearm)`, bound by bound, and the model
> type follows whichever stage wins.

That rule is not asserted, it is *checked*: it reproduces both documented
channels without being told their answers — H8259 gives [55, 80] ns nominal 67
and flips to type I, 590A gives [800, 2200] ns unchanged and stays type II with
the T7 contributing exactly zero.

| Front end | τ_nom as wired | Model | 1 % ceiling | Provenance |
|---|---|---|---|---|
| ORTEC 590A | 1100 ns | type II | 14 kcps | datasheet |
| ORTEC 9302 | 47 ns raw, 137 ns with a 100 ns one-shot | type I | 700-800 kcps | datasheet (Communique 5) |
| SRS SR400 | needs a stated output width | type I | 800 kcps | **provisional** |

Only the 590A and H8259 numbers come from the documents. The other two are
reasoned placeholders: resolving them requires `allow_provisional=True`, and
every gate measured through one carries `PROVISIONAL_TAU`, so data taken on an
unconfirmed τ stays identifiable rather than silently mixed in.

Two things about the 9302 hold regardless of its numbers, and both are
configuration errors rather than things a correction can repair:

- **Fast-negative NIM (−0.8 V into 50 Ω) never crosses the T7's ~2.1 V
  threshold.** A NIM→TTL converter is required. The spec's §3.1 already says
  this in general; it applies here specifically.
- **A ~10 ns output is far below the T7's 25–50 ns countable width.** A pulse
  stretcher is required. A non-retriggerable 74HC221 at ~100 ns also makes the
  stage type I by construction.

These are separate fixes and `resolve()` keeps them separate —
`presented_width_s` for a stretcher, `presented_amplitude_v` for a converter —
because fitting one does not imply the other.

**The SR400 is a different architecture, not a different τ.** It is a complete
two-channel gated counter with its own discriminators, gate and timebase, read
over GPIB/RS-232. Feeding its output into the T7 counter puts the T7's 25–50 ns
re-arm in series with a front end whose own resolution is nanoseconds, so the T7
becomes the limiting stage and the instrument's advantage is discarded. If it
arrives, read its counter directly — that is a separate driver, not a parameter
change here. It is selectable so the wiring can be modelled, and it is flagged
`FRONTEND_HAS_OWN_COUNTER` when used that way.

### A τ figure in Communique 4 that does not follow from its own rule

§1.3 says that inserting a ~100 ns one-shot makes `τ_A ≈ 110 ns`. But §2.2
composes channel A as `30 ns + [25, 50] ns = [55, 80] ns`, nominal 67 — i.e.
exactly `W + rearm` with a 37 ns nominal re-arm. Applying that same rule to
`W = 100 ns` gives **137 ns**, not 110. Communique 2's older budget
(`W + 73 ns`) would give 173. Three figures for one configuration.

The implementation uses the rule that reproduces both documented channels
exactly, so it reports 137 ns (bounds 125–150). If 110 is right, the re-arm
nominal in `channels.T7_REARM_NOM_S` is what needs changing, and channel A's
documented 67 ns would move with it.
