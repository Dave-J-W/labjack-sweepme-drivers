# Logger-LJ_DJW_Counter

A [SweepMe!](https://sweep-me.net) **Logger** driver for PMT photon counting on
a LabJack T7, hardware-gated by stream differencing with per-channel dead-time
correction.

Derived from the SweepMe! GmbH `Logger-Labjack_T-Series-Counter` driver, with
local modifications (DJW). MIT licensed — see `license.txt`.

## What it does

Counts PMT pulses on the T7 high-speed counter (DIO_EF index 7) and defines the
gate by differencing the free-running counter across a fixed number of
hardware-clocked stream scans. The counter is never reset, so there is no blind
window, and the gate is timed by the T7's crystal rather than by the host.

A dead-time correction is applied per gate and its uncertainty propagated, with
every raw quantity recorded alongside so the correction stays reversible.

**T7 only**, and firmware 1.0071 or newer — streamable `CORE_TIMER` and
`STREAM_DATA_CAPTURE_16` are what the gate depends on. `initialize()` checks.

Exactly one channel counts at a time; devices are addressed by serial number via
the port string (`T7:SN470012345`).

**Three GUI fields take data** — channel, counting time, and the switch that
says the counting time governs. Everything else is an override under an
`Advanced` heading with a default that suits this rig as wired. See
[GUI parameters](#gui-parameters-and-what-happened-to-the-old-ones) below; the
five command-response parameters this driver used to have are gone, and that
section says what replaced each.


## Requirements

1. **LabJack LJM software** installed on the host — the bundled Python wrapper
   under `libs/` is only a wrapper.
   [Installer downloads](https://labjack.com/pages/support?doc=/software-driver/installer-downloads/ljm-software-installers-t4-t7-digit/)
2. **SweepMe! 1.5.6 or newer** (equivalently `pysweepme` 1.5.6.x or newer).
   No upper bound — see [compatibility](#sweepme-and-python-compatibility).
3. `numpy`.

## Divergence from upstream

`Labjack_T_Series_BaseClass.py`, `ljm_constants_wrapped.py` and `libs/` are
byte-identical to the sibling [`Logger-LJ_ADC_DJW`](../Logger-LJ_ADC_DJW/)
driver. The base class and `libs/` are also identical to upstream;
`ljm_constants_wrapped.py` carries [one deliberate one-character
divergence](../README.md#the-one-divergence-from-upstream). **Change any of them
in both drivers or say why not** — see the
[root README](../README.md#the-shared-files).

`main.py` has been rewritten around the stream path and no longer resembles
upstream's. What remains of the original shape:

- `# Type: Logger` in place of upstream's `# Type: Switch`, and the same
  correction in the class docstring. That header is unreliable upstream in both
  directions — `Switch-PC_Midi` and `Switch-Keithley_2700` both declare
  `# Type: Logger` — so treat it as documentation, not as something the loader
  reads. The folder prefix picks the module, and `measure()`/`call()` are Logger
  semantics.
- Shortname `LJ Counter` rather than `Labjack Tx Counter`.
- The `load_source` shim described below.

The command-response acquisition, the `Correct counting to Hz` checkbox, the bus
time correction and the multi-pin counter list are all gone; see
[GUI parameters](#gui-parameters-and-what-happened-to-the-old-ones) for what
replaced each. Two bugs fixed along the way are worth knowing about if you have
data from the earlier version: rates were divided but left with a blank unit, so
nothing in a saved file distinguished a rate from a total; and `self.variables`
aliased `self.counter_pins` rather than copying it, which would have renamed the
data columns to `DIO16`-style names had `configure()` ever mutated in place.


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

## Streamed acquisition

`measure()` runs on the stream path. It used to read by command-response and time
the gate with `time.sleep()`, which put USB and OS scheduling jitter — 0.3–1 ms,
with long tails — directly into the rate: 0.3–1 % at a 0.1 s gate, and the
dominant error term below ~100 kcps.

Now the device's crystal triggers every scan, the counter free-runs, and the gate
is defined entirely by *which two scans get subtracted*. Host timing cannot enter
the measurement, and nothing is ever reset so there is no blind window. `dt_s` comes from the
scan clock, with `CORE_TIMER` kept as an independent check on it. Rationale and register-level detail
in [docs/](../docs/).

### The scan list, and why it leads with a channel we throw away

```text
CIO_STATE                 # guard: discarded on arrival
DIO16_EF_READ_A           # LSW of the 32-bit count   (DIO17 on channel B)
STREAM_DATA_CAPTURE_16    # MSW of the register above
CORE_TIMER                # LSW of the 32-bit 40 MHz ramp
STREAM_DATA_CAPTURE_16    # MSW of CORE_TIMER
```

Five channels at 1000 scans/s is 5 ksamples/s, 5 % of the T7's 100 ksample/s
budget.

Two separate ordering rules apply, and both are load-bearing:

**`STREAM_DATA_CAPTURE_16` must immediately follow each 32-bit register.** A
streamed 32-bit register returns only its low half; the high half is latched
into the capture register, so the capture register has to be read while that
latch still holds. Misplace it and the reconstructed value is wrong by a factor
of thousands rather than a percent — which is what tier 1's `CORE_TIMER` check
is for.

**The first channel must be one that can never return `0xFFFF`.** When the
device's scan buffer overruns, the firmware marks the gap with `0xFFFF` and LJM
inspects *the first channel only* to find where the gap is, so it can insert
dummy scans there. LabJack divides the registers into those that can never
return `0xFFFF` — the analogue inputs and the `*_STATE` registers — and those
that can: `DIO#_EF_READ_A`, `CORE_TIMER` and `STREAM_DATA_CAPTURE_16`. That
second list is every channel this driver actually wants.

The driver originally led with `DIO16_EF_READ_A`, which is the pathological
case rather than a corner one: a free-running 32-bit counter's low half passes
through `0xFFFF` once every 65536 counts. On 2 December 2026, on T7 SN470029281
at firmware 1.0299 over USB, LJM refused the stream outright at `eStreamStart`
with error 1320, `LJME_DIGITAL_AUTO_RECOVERY_ERROR_DETECTED` — from a clean
device, with all three clocks disabled and neither counter enabled, so none of
the usual suspects applied. LabJack's own documentation describes 1320 as an
`eStreamRead` error; on this LJM it arrives at start, before a single scan.

`CIO_STATE` is on the never-`0xFFFF` list, costs one 16-bit sample per scan, and
is discarded the moment it arrives. The alternative fix, setting
`LJM_STREAM_DIGITAL_AUTO_RECOVERY_ERROR_DETECTION_DISABLED`, is deliberately not
used: it suppresses the refusal without removing the hazard, leaving LJM free to
place dummy scans in the wrong position after a real overrun. A dummy scan in
the wrong position moves a gate boundary silently, and silently is the one way
this driver is not allowed to be wrong.

Five modules do the work:

| Module | Contents |
|---|---|
| [`channels.py`](channels.py) | Per-channel dead-time and pin parameters, the swappable front ends and τ composition, the 590A shaping scaling, and the derived ceilings and turnover rates |
| [`t7_stream.py`](t7_stream.py) | Pure arithmetic — 32-bit reconstruction, wrapped differences, gate extraction, and `plan_gates()`, which turns one counting time into a gate and a gate count — plus `StreamCounter`: clock preamble, counter enable with read-back, gate-boundary control, and `eStreamStart`/`eStreamRead` with the LJM module injected so it can be tested against a fake |
| [`deadtime.py`](deadtime.py) | Type I and type II correction, exact uncertainty bands, the thirteen per-gate columns, and the per-gate guards |
| [`loopback_selftest.py`](loopback_selftest.py) | PWM→counter loopback: pin/clock validation, the three test ladders, the teardown-and-rebuild PWM sequence, and the JSON calibration sidecar |
| [`selftest.py`](selftest.py) | The three hardware self-test tiers behind the actions, the `Report` accumulator that writes the report file, the busy-refusal rule and the safe-state teardown. Loaded separately from the rest so a fault in it costs three buttons rather than the driver |

All five live here rather than in `Labjack_T_Series_BaseClass.py` deliberately.
SweepMe! loads a driver folder as a self-contained unit, so a module at the
repository root would simply not exist once the folder is copied into the
`Drivers` directory — and the base class stays byte-identical to upstream and to
the sibling ADC driver, which is worth keeping true.

The base class's own `set_pins_to_hs_counter()` and `read_counter_pins()` are no
longer used by this driver — they are the command-response path. They stay
untouched, because that file is byte-identical to upstream.

### GUI parameters, and what happened to the old ones

Three fields take data. Everything else sits under an `Advanced` heading, has a
default that is correct for this rig as wired, and does not have to be touched.
SweepMe! has no collapsible sections, so "advanced" is expressed by ordering and
labelling rather than by hiding.

| Field | Notes |
|---|---|
| `Channel` | `A_H8259` (CIO0) or `B_R7154_590A` (CIO1). Selects pin, τ and model together |
| `Counting time in s` | Total integration per point, and the only timing number needed. Split into a gate and a gate count automatically — see below. Wall clock is about `(1 + 1/K)` × this for a K-gate plan — ~5 % over at the default. See [what a point costs](#what-a-point-actually-costs-in-wall-clock) |
| `Simple mode` | On, the counting time governs. Off, `Gate time in s` and `Gates to average` do, verbatim |

*Advanced — gate timing.* Read only when `Simple mode` is off, except the scan
rate, which governs in both.

| Field | Notes |
|---|---|
| `Gate time in s` | Integration time per gate, capped at 1 s |
| `Gates to average` | How many gates per point. >1 adds the variance diagnostic |
| `Scan rate in Hz` | Stream rate; the device's achieved rate is read back and used. In simple mode it bounds how finely the counting time can be diced |

*Advanced — signal path.* Channel B's electronics, defaulting to the 590A as
installed.

| Field | Notes |
|---|---|
| `Front end` | Channel B's electronics |
| `Shaping time in us` | The switch position, defaulting to the shortest. Worth matching to the front panel, but with the correction withheld it moves only the advisory columns — see below. Ignored for front ends without a shaping control |
| `Pulse width at the T7 in ns` | What the counter pin actually sees, when a stretcher or converter is interposed. Blank or `as configured` takes the front end's own |
| `Pulse amplitude at the T7 in V` | Likewise for the level. Separate from the width, because the two fixes are |
| `Dead-time model` | Defaults to the channel's own, except that channel B withholds it — see below. `none` records uncorrected rates |
| `Allow provisional tau` | Required for the SR400 |

*Advanced — loopback self-test.* Inputs to the two loopback actions; no effect on
a measurement. `Self-test scope` is gone — there is one action per tier now, see
[the self-test tiers](#the-self-test-tiers).

Five parameters were removed, each because the stream path makes it unnecessary
rather than because it was dropped:

- **`Counter read pins`** → replaced by `Channel`. Communique 4 requires exactly
  one counter enabled at a time, so a multi-pin list is no longer meaningful; and
  the pin now arrives with its τ and model attached, which is the point.
- **`Correct counting to Hz`** → gone as a toggle. Rates are always per second
  now, in columns labelled `1/s`, so the ambiguity the old blank unit created
  cannot recur.
- **`Bus time correction in s`** → gone. It existed to patch up a host-timed
  gate; the gate is now crystal-locked, so there is nothing to patch.
- **`Count time s`** → renamed `Gate time in s`, and then demoted: `Counting
  time in s` is the field to reach for now, and the gate is derived from it.
- **`Override clock`** → no longer optional. The preamble disables all three
  clocks unconditionally, because Clock0's factory default is enabled and blocks
  both CIO0 and CIO1.

And one was renamed:

- **`590A shaping in us`** → `Shaping time in us`, and it now has a default
  instead of blocking — see [the shaping default](#why-the-shaping-defaults-now).
  Channel B's front end is expected to change, so naming the field after one
  amplifier was going to age badly.

### One counting time in, a gate and a gate count out

`Counting time in s` is the total integration per point. `t7_stream.plan_gates()`
turns it into the two numbers the acquisition layer actually needs, under three
constraints in decreasing order of how hard they are:

1. **A gate may not exceed 1 s.** Hard — past it LJM's host-side buffering is the
   limit and it is not characterised here.
2. **Aim for 20 gates**, so the variance diagnostic has something to work with.
   Ten is where it starts to mean anything (`√(2/(K−1))` is still 47 % at K = 10),
   so 20 sits inside the useful range rather than on its boundary. A preference.
3. **Keep at least ten scans in a gate**, so the rounding in
   `scans_per_gate_for()` does not become the dominant error. Also a preference,
   and the first one given up — a counting time shorter than one such gate simply
   becomes a single short gate, because a short measurement is not wrong.

`gate_s × n_gates` is exactly the counting time asked for; the split changes only
how it is diced. Both the total and the split are recorded in the data file
(`counting_time_s`, `gate_s`, `gates_averaged`, `simple_mode`), so a file can be
re-binned or compared without knowing which mode produced it.

| Counting time, at 1 kHz | Gates × gate |
|---|---|
| 5 ms | 1 × 5 ms — under one ten-scan gate |
| 100 ms | 10 × 10 ms — the ten-scan floor binds |
| 1 s (the default) | 20 × 50 ms — the target binds |
| 20 s | 20 × 1 s — target and cap coincide |
| 60 s | 60 × 1 s — the cap binds |

Unchecking `Simple mode` hands the gate and the gate count to the two `Advanced —
gate timing` fields verbatim instead. In simple mode those two are never read, so
a stale or impossible value left in either cannot block a measurement — which is
the whole reason it is a boolean rather than a sentinel value in the counting
time.

### Long integrations, and the diagnostic they buy

Gates are capped at 1 s. A longer integration is built by averaging gates rather
than by lengthening one: the statistics are identical, LJM's host-side buffering
stays out of the way, and the spread across gates becomes a free check on τ and
the wiring. In simple mode this happens by itself; with `Simple mode` off, set
`Gates to average`.

Dead time makes the raw counts **sub-Poissonian**, with Fano factor
`F = (1 − mτ)²`. Averaging exposes two extra columns, `fano_measured` and
`fano_predicted`, and `F ≈ prediction` is a real check — it is sensitive to
things a rate measurement cannot see.

Three properties worth knowing:

- **It is one-sided.** Excess variance means double counting, afterpulsing or a
  drifting source. A *deficit* means essentially nothing, since nothing plausible
  makes counting quieter than Poisson-with-dead-time. Only excess raises
  `VARIANCE_EXCESS`.
- **The threshold is in units of the sampling error**, not a fixed percentage.
  The relative standard error of a variance from K samples is `√(2/(K−1))` — 71 %
  at K = 5, 14 % at K = 100 — so a fixed threshold would fire constantly on small
  averages.
- **Below K = 10 it will not flag at all**, and that is honest rather than
  cautious: at K = 5 the estimate cannot resolve even a real 3× excess. The
  numbers are still reported. **Don't average five gates and conclude the check
  passed.**

`fano_predicted` is NaN unless the model is `type1`: the `(1 − mτ)²` result is
derived for a non-paralyzable system and does not carry over.

And the one that is easy to get wrong: **`sigma_stat` improves as
`1/√(total counts)`, `sigma_sys` does not improve at all.** It is a scale error,
fully correlated across gates; averaging cannot reduce it, and treating it as if
it could would understate the error bar by `√K`.

### What a point actually costs in wall clock

`measure()` resets the gate boundary once, then reads its gates. The stream runs
continuously, so whatever is already buffered spans the settling after the last
sweep change; discarding it means every gate that follows lies wholly inside the
settled dwell.

The reset costs **one priming read**: a gate needs the scan at both of its edges,
and the reset throws away the carried closing scan that would have been the next
opening edge. With `scans_per_read` equal to one gate, that priming read is one
gate long. So:

> **K gates cost K + 1 reads, not 2K.** Wall clock ≈ counting time × (1 + 1/K).

| Counting time, at 1 kHz | Plan | Wall clock |
|---|---|---|
| 1 s (the default) | 20 × 50 ms | ~1.05 s |
| 100 ms | 10 × 10 ms | ~110 ms |
| 60 s | 60 × 1 s | ~61 s |
| manual, 1 × 0.1 s gate | 1 × 100 ms | ~200 ms |

The reset is deliberately **once per point, not once per gate.** Per gate it
would re-pay the priming read K times over — 40 reads instead of 21 at the
default — and it would leave a gap between averaged gates where the source could
drift, which is exactly what the variance diagnostic is trying to measure.
`_measure_one_gate()` (reset, then read) remains for gates that must start after
something changed: the first of a point, and either side of the attenuator move
in `verify_deadtime_branch`.

The residual 1/K overhead could be cut further by making `scans_per_read` a
fraction of a gate, since only the priming read is affected — at the cost of more
`eStreamRead` round-trips and less device-buffer margin. Not done; at K = 20 the
overhead is already 5 %.

`initialize()` prints the plan and the wall-clock figure rather than leaving them
to be discovered while waiting.

If several gates have accumulated (a slow host), the freshest is used and
`DEVICE_BACKLOG` is flagged rather than the older ones being silently dropped.

### Dead-time correction

Nine columns per gate, per the brief: `counts_raw`, `dt_s`, `rate_measured`,
`tau_used_s`, `correction_factor`, `rate_corrected`, `sigma_stat`, `sigma_sys`,
`flags`. The raw quantities are always recorded, including when the correction is
refused, so corrections stay reversible and a refused gate is still a data point.

Three things it does differently from the design tables, deliberately:

- **σ_sys is the exact band**, `0.5·(n_hi − n_lo)` from the actual inversions at
  τ_min and τ_max — not the linearised `n·δτ`. For type I the two agree exactly.
  For type II the linear form understates, because `dn/dτ = n²/(1−nτ)` carries an
  extra factor: at 100 kcps on the 590A it gives 7.0 % where the true band is
  9.4 %. Both budget tables in the documents use the linear form.
- **σ_stat uses the raw counts**, `n/√N_raw`. Dead time makes them
  sub-Poissonian with Fano factor `(1−mτ)²`, and that reduction cancels the
  correction's variance inflation exactly. Using the corrected counts would
  understate the error bar by `√(1−mτ)`. Note the derivation is type I; on
  channel B it is a serviceable approximation, not an identity.
- **σ_sys is reported separately and must never be summed in quadrature across
  gates.** It is a scale error, fully correlated along a sweep, and does not
  average down.

No scipy. Type II needs Lambert W₀, but substituting `u = nτ`, `y = mτ` makes the
inversion `u·e^(−u) = y` on `[0, 1]`, monotonic, so a bracketed solve does it.
Agrees with `scipy.special.lambertw` to 5.8e-15 where scipy is importable, and
round-trips its own forward model to 1.1e-15 everywhere.

The guards, and what each is for:

| Flag | Condition | Behaviour |
|---|---|---|
| `LOSS_HIGH` | loss > `warn_loss` (5 %) | reported |
| `LOSS_OUT_OF_RANGE` | loss > `max_loss` (20 %) | reported, marked unreliable |
| `TAU_INCONSISTENT` | type I, `m·τ_max ≥ 1` | **refused** — τ or the wiring is wrong |
| `AMBIGUOUS` | type II, `m·τ_max ≥ 1/e` | **refused** — past the turnover, `m` is double-valued |
| `RATE_ABOVE_CAP` | above the front end's documented cap | reported |
| `RESPONSE_NOT_MODELLED` | above the front end's honest ceiling (~10.8 kcps on the 590A) | reported |
| `TAU_BAND_PAST_BREAKEVEN` | τ known too poorly for correcting to beat not correcting | reported |
| `BLR_DEGRADED` | shaped-pulse duty ≥ 0.3, so the effective threshold moves with rate | reported |
| `PROVISIONAL_TAU` | front end not datasheet-confirmed | reported |
| `SATURATED` | sweep-level: measured rate fell as drive rose | reported on the whole tail |

`AMBIGUOUS` guards on **τ_max**, not τ_nom, so a rate already ambiguous under a
plausible τ is caught rather than let through. `SATURATED` exists because past
the turnover every individual gate looks perfectly healthy — the failure is only
visible across a sweep, and it is the one most likely to produce
plausible-looking but wrong data.

### Channel B: correcting it is worse than not

Per [Communique 6](../docs/CLAUDE_CODE_590A.md), the paralyzable inversion
diverges as `m·τ → 1/e`, so over-estimating τ over-corrects violently while
under-estimating it stays small. There is no symmetry to average out:

| True n | Raw error | Corrected, worst τ edge |
|---|---|---|
| 10 kcps | −0.9 % | +1.3 % |
| 60 kcps | −5.4 % | **+9.3 %** |
| 200 kcps | −16.4 % | **+119 %** |

The reported value is 10 % wrong at **64 kcps corrected** against **115 kcps
uncorrected** — so as shipped the correction costs a factor of 0.6. Break-even
needs τ to ±45 %; the band is ±64 %.

**So channel B defaults to `deadtime_model = "none"`.** It reports the raw rate,
flags every gate `TAU_BAND_PAST_BREAKEVEN`, and puts the expected shortfall in its
own `loss_expected` column — a bounded, monotonic, one-sided bias that cannot
blow up. An explicit GUI override to `type2` is still honoured; the flag stays,
and `correction_factor` shows whether it was applied.

Only a paralyzable chain can be made worse by correcting, so this gate applies to
`type2` only. Channel A and the future 9302 chain always benefit — 4.2× and 7.1×
more usable rate.

There is also a pile-up **gain** term of opposite sign to the loss, coefficient
`(1−ε)²·p_sum` ≈ 0.045 at ε = 0.7 (bracketed 0.03–0.30), which goes into
`sigma_sys`. It barely moves the ceiling though: at g = 0 the 10 % point is
72 kcps against 64 at g = 0.15. **The τ band is what sets the ceiling, not the
pile-up.**

The fix is τ measured to ±20 % (which makes correcting worth ~175 kcps), an
empirical response curve, or the 9302.


### Swappable front ends

Channel B's electronics are expected to change. τ is composed rather than
tabulated: `τ = max(front-end τ, presented_width + T7 rearm)`, bound by bound,
with the model type following the dominant stage. The rule is validated by
reproducing both documented channels without being told their answers.

| Front end | τ_nom | Model | 1 % ceiling | Provenance |
|---|---|---|---|---|
| ORTEC 590A | 1100 ns | type II | 14 kcps | datasheet |
| ORTEC 9302 | 47 ns raw, 137 ns with a 100 ns one-shot | type I | ~700 kcps | datasheet |
| SRS SR400 | needs a stated output width | type I | 800 kcps | **provisional** |

Only the SR400 is still provisional: it needs `allow_provisional=True` and flags
every gate `PROVISIONAL_TAU`. The 9302's figures came from its manual via
Communique 5 — pulse-pair resolution <10 ns, typically 9 — and its own dead time
is negligible against the T7 stage anyway, which is why its exact value barely
matters. It also has a **rate monitor output** (>+2.0 V above a front-panel
threshold, 0 ± 0.2 V below) that would make a hardware over-rate interlock
straight into a spare DIO. Recorded in the table; not wired, since the module is
not installed.

Two 9302 problems that hold whatever its τ turns out to be, and that no
correction can repair — both are configuration errors:

- Fast-negative NIM (−0.8 V into 50 Ω) never crosses the T7's ~2.1 V threshold.
  A NIM→TTL converter is required.
- A ~10 ns output is far below the T7's 25–50 ns countable width. A pulse
  stretcher is required; a non-retriggerable 74HC221 at ~100 ns also makes the
  stage type I by construction.

`resolve()` keeps these separate — `presented_width_s` for a stretcher,
`presented_amplitude_v` for a converter — because fitting one does not imply the
other.

**The SR400 is a different architecture, not a different τ.** It is a complete
gated counter with its own discriminators and timebase, read over GPIB/RS-232.
Feeding it into the T7 counter makes the T7 the limiting stage and throws the
instrument's advantage away; if it arrives, read its counter directly, which is a
separate driver. It is selectable so the wiring can be modelled, and is flagged
`FRONTEND_HAS_OWN_COUNTER`.

### Two channels, one at a time

Per [Communique 4](../docs/CLAUDE_CODE_CHANNELS.md), which governs τ, model and
pins over the earlier documents:

| | Channel A | Channel B |
|---|---|---|
| Detector | Hamamatsu H8259 counting head | Hamamatsu R7154 → ORTEC 590A |
| Pin | CIO0 / DIO16 | CIO1 / DIO17 |
| Model | type I | **type II — paralyzable, turns over** |
| τ | 55 / **67** / 80 ns | 800 / **1100** / 2200 ns |
| 1 % ceiling | ~800 kcps | **~10.8 kcps uncorrected** |
| Correcting is | worth 4.2x more usable rate | **worth 0.6x -- it hurts** |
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
   still makes the shaping a required *argument* — resolving channel B without
   one raises — but the GUI now supplies the shortest position rather than
   refusing to configure. See below for why that changed.

#### Why the shaping defaults now

`590A shaping in us` used to have a placeholder first option and blocked
acquisition until it was set, on the argument that `τ_B ≈ 2.2 × shaping` so a
wrong value scales every corrected rate on channel B by up to 3× with nothing in
the data looking wrong.

That argument does not survive Communique 6. Channel B's τ band is **127 % of
nominal at every shaping setting** — the scaling is multiplicative, so the
*fraction* is invariant — which is past the 50 % break-even in
`correction_is_beneficial()`. The correction is therefore withheld and the raw
rate reported, so the shaping scales **no corrected rate at all**. What it still
moves:

- `tau_used_s`, `loss_expected`, `m_tau_max` — advisory columns, present so the
  raw rate can be judged. Wrong by 3× they mislead; they do not corrupt.
- the **ambiguity guard**, but only if `Dead-time model` is forced back to
  `type2`. There the guard is armed from τ_max, so understating the shaping makes
  it *more permissive* — the one case worth knowing about, which is why
  `initialize()` says out loud which value it is working with.

Blocking acquisition over an advisory column is the wrong trade, and it is a
worse trade on a channel whose front end is [expected to
change](#swappable-front-ends): with a 9302 fitted the field is inert entirely,
and a parameter that must be set to a value it will then ignore is just an
obstacle. The default is the shortest position because that is the reference the
τ table is stated at (`REFERENCE_SHAPING_US = 0.5`), so it is the setting that
scales nothing.

`Pulse width at the T7 in ns` and `Pulse amplitude at the T7 in V` exist for the
same reason from the other direction: `t7_input_compatible()` refuses a front end
whose output cannot drive a T7 input, and a raw 9302 fails both tests (−0.8 V
fast-negative NIM, ~10 ns pulses). That refusal is correct — the loss is
amplitude- and width-dependent and no dead-time model describes it — but before
these two fields there was no way to say from the GUI that the NIM→TTL converter
and the pulse stretcher were already fitted, which made the front-end dropdown
decorative. Stating 100 ns and 3.3 V composes τ = 137 ns, type I by construction,
and `initialize()` accepts it.

### The self-test tiers

The host suites in `tests/` prove the driver's arithmetic against fakes built
from the same documents the driver was written from. They cannot prove that the
clock preamble takes effect, that `CORE_TIMER` really runs at 40 MHz, that
`STREAM_DATA_CAPTURE_16` is where the datasheet says, or that the host keeps up
with the stream. Three actions close those out, split by what has to be cabled.

| Action | Tier | Cabling | Runtime |
|---|---|---|---|
| `run_self_test` | 1 | **none** — and no output pin is touched | seconds |
| `run_self_test_loopback` | 2 | one jumper, FIO0 → the channel's counter pin | ~5 s |
| `run_self_test_loopback_full` | 3 | the same jumper | ~9 min |

Each writes a full report to the `TEMP` folder and reports a pass count in a
message box. Each refuses rather than raising, and each restores the *safe*
state on the way out — all three clocks disabled and no counter enabled.

**One action per tier, not one action and a scope dropdown.** An action takes no
arguments and `message_box` cannot return an answer, so clicking the tier is the
only way to obtain consent — and tiers 2 and 3 drive an output pin and want the
PMT off the counter terminal, which should not happen because a dropdown was
left on last week's setting. `Self-test scope` is therefore retired.

#### Running them: the end-of-run self-tests

The primary route to the tiers is now three checkboxes under **End-of-run
self-tests** at the bottom of the Logger module, all unticked by default:

| Checkbox | Runs | Cabling |
|---|---|---|
| `Self-test tier 1 (no cabling)` | tier 1 | none |
| `Self-test tier 2 (PWM pin to counter pin jumper)` | tier 2 | the jumper, PMT off the terminal |
| `Self-test tier 3 (same jumper, ~9 min)` | tier 3 | the same |

Make the cabling, tick the tier, and start a short sequence (one point is
enough). The run measures as usual; then each ticked tier runs once, in tier
order, in `deinitialize()`. By then `connect()` has opened the handle and
`unconfigure()` has stopped the stream and disabled the counter, which is the
state the tiers want. Each ends with its usual pass-count message and report.

- **Stop** skips them. A tier already running is not interrupted — tier 3 takes
  its full ~9 minutes.
- **Untick it afterwards.** The checkboxes are saved with the sequence, so a tier
  left ticked runs again at the end of the next run — including tier 2 driving
  the PWM pin. This is the trade the "clicking is the consent" rule above
  avoided, and it is accepted because the action route may not reach the device.
- A refusal (for example the PWM pin equal to the counter pin) is the same
  message box as for the action, and nothing raises.

**Why not the action buttons?** This was adopted from the SR400 driver. There,
on SweepMe! 1.5.7.9 (measured 2026-11-10), an action clicked outside a run ran
on a driver instance with neither a port name nor an open port, so it could not
reach the instrument. The same is expected here as an `open connection`
refusal — inferred, not yet observed on this driver. An end-of-run test runs on
the run's own instance and handle, so it works on any version. The three action
buttons are kept for versions that do hand an action the run's port.

#### Tier 1 is the one worth having by default

It needs no cabling and **never touches an output pin**, deliberately: FIO0 may
be driving apparatus, so a test you might run on an unmodified rig must not
assume otherwise.

It can still do a real known-answer test, because the T7 carries its own
reference. `CORE_TIMER` is a 40 MHz ramp arriving through the scan list, so the
timebase, the 32-bit reconstruction and the gate arithmetic are all checkable
**with no signal present at all**:

- **Timebase.** `CORE_TIMER` against the host clock. Bounds rather than measures
  the crystal — the interval is host-timed — but a core/1 vs core/2 mix-up would
  show as 100 %, which is the failure worth catching.
- **32-bit reconstruction.** A misplaced `STREAM_DATA_CAPTURE_16` puts the high
  half of one register against the low half of another, so the reconstructed
  timer comes out wrong by a factor of thousands. The loopback proves the same
  path via counts, but needs a cable to do it.
- **Gate length.** `dt_s` from the scan clock against `dt_check_s` from
  `CORE_TIMER`, which is the `TIMING_FAULT` rule exercised on real hardware.
- **State found on entry.** Clock0 is enabled by T7 factory default and blocks
  *both* CIO0 and CIO1, which is the single most common reason this rig counts
  zero with no error at all. Reported rather than silently fixed.
- Plus firmware against the 1.0071 streaming minimum, counter enable with
  read-back, requested against achieved scan rate, dropped samples over a
  sustained read, the quiescent count rate, and the counting-time plan
  recomputed against the rate the device actually achieved.

What it cannot establish is that the counter registers real edges. `CORE_TIMER`
proves the scan list and the arithmetic; only a pulse train proves counting.

#### The loopback tiers probe for the jumper rather than asking

Tier 2 measures with the PWM **off**, then **on**. The difference is the jumper.

Comparing the two rather than looking for "any counts" is the point: a PMT left
on the counter terminal produces plenty of counts, and a naive probe would
report a cable that is not there — after which every ladder would fail for the
wrong reason. A high PWM-off count is reported as what it is, with the terminal
named. If the jumper is missing, the action names both pins and stops without
changing anything else.

**The gate is pinned to 0.1 s for both loopback tiers**, whatever the
measurement is set to, so the expected counts are always the documented ones —
10 000 for the plumbing test. Before this the self-test reused the measurement's
gate, which meant simple mode's derived 0.05 s silently halved every reference
number.

Tier 3 adds the two slow things: the run past `CORE_TIMER`'s 107.4 s wrap, and
the width ladders. It also **judges the result**, which matters because the τ
band it produces only narrows if `min_low` lands near the 25 ns synchroniser
floor — see [what the loopback test is actually
worth](#what-the-loopback-test-is-actually-worth). Past roughly 90 ns,
calibrating is worse than not, and the report says so rather than printing
numbers and leaving it to the reader.

If the rollover duration is cut below the 107.4 s wrap, the report says the
modular-difference path was **not** exercised rather than claiming a pass. That
is why the duration is a GUI parameter — the test suite cuts it to 0.2 s.

### What the loopback test is actually worth

Less than its headline suggests for τ, and more than its headline suggests
overall.

Channel A sits at δτ = ±12.5 ns from datasheet reasoning, and per
[Communique 7](../docs/CLAUDE_CODE_LABJACK_LIMITS.md) **all of it is the T7's
unknown re-arm** — the module's own 35 ns is subsumed by the composite 55–80 ns,
so its datasheet uncertainty does not propagate. Pin the re-arm to ±3 ns and the
1 % ceiling moves from 800 kcps to **3.3 Mcps**, where the H8259's own 2.5 Mcps
linearity takes over. That is ~4× more usable rate.

The catch: `recommend_tau()` holds `tau_min` at the 25 ns synchroniser floor
while `tau_max` takes the measurement, so that formula cannot yield δτ below
12.5 ns. Reaching ±3 ns needs **Test 8**, the capacitor-loading fit that
separates the synchroniser from the RC, not Test 5 or 6 alone.

Channel B gains nothing from any of this: it is dominated by the amplifier, which
the loopback cannot see.

The other prize is **`min_high`**: whether the H8259's 30 ns pulses are countable
at all. Communique 7 §6 notes this fails *loudly* — the output is fixed-amplitude
and fixed-width, so there is no partial-deficit mode, just counts near zero. The T7's minimum countable high time is unpublished and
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
python tests/test_measure.py
python tests/test_channels.py
python tests/test_frontends.py
python tests/test_t7_stream.py
python tests/test_deadtime.py
python tests/test_loopback_selftest.py
```

`test_measure.py` is the wiring test: it loads `main.py` exactly as SweepMe!
would, substitutes a fake LJM into the base class, and drives
`get_GUIparameter` → `initialize` → `configure` → `measure` → `call` →
`unconfigure` without a LabJack. It checks that the clock preamble reaches the
device in the right order, that a 10 000-count gate comes back as 100 kcps with
`C = 1.0067`, that `flags` arrives as a number rather than text, and that a
refused gate still records `counts_raw` and `rate_measured` while reporting NaN
for the corrected rate.

`test_deadtime.py` additionally
cross-checks the scipy-free inversion against `scipy.special.lambertw` when scipy
is importable, and skips that one check when it is not. Between them: the
`load_source` shim on both
pysweepme generations; module loading; every GUI field; unit labelling in both
modes; the `CIO`→`DIO` translation leaving columns alone; the Hz arithmetic;
every per-channel τ, model, pin and clock asserted against Communique 4, with
the ceilings and turnover rates recomputed; the shaping scaling, its default and
the two signal-path overrides that let a non-590A chain be described;
`plan_gates()` over the whole range from 5 ms to an hour, including that the gate
and the gate count multiply back to exactly the counting time asked for and that
the 1 s cap is never breached; that simple mode ignores the advanced gate fields
entirely, so a stale value in one cannot block a measurement;
32-bit reconstruction and rollover for both the counter
and `CORE_TIMER`; gate extraction including the carried boundary scan across
successive reads; timing fault and dummy-sample detection; the clock preamble
ordering and the read-back that catches a silent clock conflict; the channel
switch tearing down the outgoing counter and discarding straddling gates; the
counter and PWM register orderings that throw if written wrong; the ladder values
checked against the tables in `docs/CLAUDE_CODE_LOOPBACK_TEST.md`; the sidecar's
refusal to seed τ from a run whose device, pins or cable differ; both channels'
full budget tables from Communique 4 recomputed row by row; the paralyzable
inversion round-tripped and cross-checked; every guard and refusal, including
that the raw columns survive a refusal; the τ composition rule reproducing both
documented channels; and each front end's T7 incompatibilities.

Not covered: anything that talks to a LabJack. `connect()`, the real
`read_counter_pins()`, `eStreamStart` onward, and every EF register access need
the native library and hardware. Passing means the driver loads, and computes
correctly against known inputs — not that it counts correctly.

For that half there are the three self-test actions — see
[the self-test tiers](#the-self-test-tiers) — and a step-by-step bench
checklist,
[**Bench validation on real hardware**](../docs/TESTING.md#bench-validation-on-real-hardware)
in `docs/TESTING.md`. Steps 1–7 need no PMT and **step 4 needs no cabling at
all**: which pin to jumper (not the one you would guess), the exact counts the
loopback must return, how to read the failure diagnoses, and the `min_low`
threshold past which calibrating is worse than not. Only step 8 needs a
detector.

The suites also cover the self-test itself, against the fakes: that each tier
completes without raising, that tier 1 never touches an output pin, that the
jumper probe tells a missing cable from a PMT left connected, that a stale or
absent `selftest.py` costs three buttons rather than the driver, and that every
tier leaves the clocks and counters disabled on the way out.

`docs/TESTING.md` also covers how to run the suites above on this machine:
there is no `python` on PATH, and the pure-logic suites want both 3.9 and 3.12.
