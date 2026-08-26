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
| 1 % ceiling | ~800 kcps | **~14 kcps** |
| Hard cap | 1 Mcps | 100 kcps |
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

Worth keeping in mind, once, in case a rate ever looks low: "counts appear at
plausible rates" and "counts are *complete*" are different claims. A partial
width-dependent loss still produces plausible counts; distinguishing them needs
either Test 5 or an independent reference. The full ladder scope is still there
if that question ever comes up.

**4. τ_B tracks the 590A shaping switch.** `τ_B ≈ 2.2 × shaping`. Make the
shaping a required parameter and record it per gate. A silently wrong τ_B by a
factor of 3 is the likeliest long-term data-quality failure here.

**5. Type II turns over.** Measured rate peaks at `1/(eτ)` — 334 kcps at
τ = 1.1 µs, 167 kcps at the 2.2 µs worst case — and then *falls*. Above it, one
measured rate maps to two true rates. Refuse to report, and add a sweep-level
monotonicity check that raises `SATURATED` when measured rate falls as
excitation rises.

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

Its actual value would have been **`min_high`** — whether the H8259's 30 ns
pulses get counted at all. Channel A is reported working, so that is treated as
settled and the width ladders are off by default. What remains genuinely useful
is the acquisition-chain validation: the plumbing, gate-scaling and rollover
tests check the counter enable, the 32-bit reconstruction, `scans_per_gate` and
the modular difference against a count known exactly from the crystal. That is
the default scope, and it takes about five seconds.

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
| Sweep-level monotonicity / `SATURATED` | `deadtime.py` | done |
| `measure()` on the stream path | [`main.py`](../Logger-LJ_DJW_Counter/main.py) | done |
| Loopback self-test as a driver action | `main.py`, `loopback_selftest.py` | done |

All of it is wired: `measure()` runs on the stream path, and the old
command-response gate is gone. Nothing has yet run against a real T7.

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
| ORTEC 9302 | 47 ns raw, 137 ns with a 100 ns one-shot | type I | 800 kcps | **provisional** |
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
