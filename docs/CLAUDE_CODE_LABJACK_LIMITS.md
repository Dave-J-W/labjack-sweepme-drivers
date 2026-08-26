# Communique 7 — What the LabJack Itself Costs You (Channel A, H8259)

Channel A is the case where the T7 is the dominant dead-time term rather than a bystander. This
separates the T7's contribution from the module's and gives the rate ceiling under each regime.

---

## 1. Where the dead time comes from

| Term | Value | Type | Source |
|---|---|---|---|
| H8259 pulse-pair resolution | 35 ns | paralyzable | datasheet |
| H8259 τ from its own linearity spec (2.5×10⁶ s⁻¹ @ 10 % loss, random pulses) | 42.1 ns | paralyzable | cross-check, agrees to 20 % |
| H8259 output pulse width | 30 ns | — | datasheet; enters the composite |
| **T7 counter re-arm** | **25 / 37 / 50 ns** | non-paralyzable | **unknown a priori** |
| **Composite τ = W + re-arm** | **55 / 67 / 80 ns** | **type I** | |

The module emits 30 ns pulses spaced at least 35 ns apart, so the gap between them can be as
small as 5 ns. The T7 needs 30 ns of high time plus a re-arm interval before it sees the next
edge, so the composite is 55–80 ns — larger than the module's own 35 ns, which is therefore
**entirely subsumed**. Two consequences:

* The module's datasheet uncertainty does not propagate. Its τ is hidden behind the T7's.
* **δτ = ±12.5 ns, and all of it is the T7's unknown re-arm time.** Every bit of channel A's
  post-correction error is the LabJack's fault.

## 2. What the LabJack costs versus a perfect counter

| Count loss | Module alone | With the T7 | T7 penalty |
|---|---|---|---|
| 0.1 % | 23.8 kcps | 14.9 kcps | 1.59× |
| 1 % | 239 kcps | 151 kcps | 1.58× |
| 10 % | 2.50 Mcps | 1.66 Mcps | 1.51× |

The T7 costs a consistent **~1.55× in usable rate**. That part is a graded, correctable loss.

The part that matters more is the *uncertainty*. Post-correction error is exactly `n·δτ`
(Communique 1 §2.3), so with δτ = 12.5 ns:

| Target error | Max true rate |
|---|---|
| 0.1 % | 80 kcps |
| 0.2 % | 160 kcps |
| 0.5 % | 400 kcps |
| **1 %** | **800 kcps** |
| 2 % | 1.6 Mcps |
| 10 % | 8 Mcps — beyond the module's own limit, unreachable |

## 3. Maximum count rate by regime

| Regime | Max n | What actually limits it |
|---|---|---|
| Raw counts, no correction, 0.1 % | **15 kcps** | composite dead time |
| Raw counts, no correction, 1 % | **151 kcps** | composite dead time |
| Corrected with shipped τ, 0.1 % | **80 kcps** | T7 re-arm unknown to ±12.5 ns |
| Corrected with shipped τ, 1 % | **800 kcps** | T7 re-arm unknown to ±12.5 ns |
| Corrected, 1 %, **after the loopback** (δτ ±4 to ±16 ns, outcome-dependent) | **0.6–2.7 Mcps** | see Communique 8 §5 |
| H8259 own spec, 10 % count loss | 2.5 Mcps | **the module**, not the T7 |
| Counter saturation, m → 1/τ | 14.9 Mcps | T7 hard asymptote, never approached |
| Recommended operating cap | **1 Mcps** | corrected error 1.25 %, keeps the composite model valid |

**The single most useful thing about this table:** the loopback test can move the binding
constraint off the LabJack and onto the detector. How far depends on the result — the measurement
is quantised at one 12.5 ns tick and the loopback's 550 Ω source makes it an upper bound, so δτ
lands between about ±4 and ±16 ns and the 1 % ceiling between 0.6 and 2.7 Mcps. A favourable
outcome makes the H8259's own 2.5 Mcps linearity spec the ceiling; an unfavourable one
(min_period ≥ 87.5 ns) is itself the signal to add the 100 ns one-shot. Either way it is 18 s of
runtime and a jumper wire. **Communique 8 has the implementation.**

## 4. Statistics for context, single 0.1 s gate

| n | Counts | Poisson σ | Uncorrected bias | Corrected residual |
|---|---|---|---|---|
| 10 kcps | 999 | 3.16 % | 0.07 % | 0.01 % |
| 100 kcps | 9 933 | 1.00 % | 0.67 % | 0.13 % |
| 1 Mcps | 93 721 | 0.33 % | 6.28 % | 1.25 % |

Below ~100 kcps a single gate is noise-limited and the T7's dead time is irrelevant. The T7 only
becomes the dominant error above ~150 kcps, and only when gates are averaged.

## 5. What the LabJack does *not* limit

Worth stating explicitly, because these are the things people assume are problems:

* **CPU cost per edge: zero.** The high-speed counter is hardware. The 70 k / 20 k edges-per-second
  ceiling applies only to the interrupt counter (`DIO_EF_INDEX = 8`), which this design does not use.
* **Stream bandwidth: irrelevant.** 4 samples/scan at 1 kHz is 4 ksamples/s out of 100 ksamples/s.
  The load does not scale with count rate at all.
* **32-bit wrap: not a rate limit.** 72 min at 1 Mcps, 4.8 min even at the 14.9 Mcps asymptote.
  Sampled every 1 ms, so the modular difference is never ambiguous.
* **Counts per gate:** 94 k at 1 Mcps, exact in float64.
* **Gate timing:** 20 ppm, i.e. 0.002 % — three orders of magnitude below the dead-time error.

## 6. The one non-graded risk

Everything above is a smooth, correctable loss. There is one binary failure mode: **if the T7's
minimum countable high time exceeds the module's 30 ns pulse width, the channel does not work at
all.** The a-priori estimate for the minimum high time is 25–50 ns, so 30 ns has somewhere between
1.2× margin and none.

Two things make this less alarming than it sounds:

* **It fails loudly.** The H8259 output is a fixed-amplitude, fixed-width digital pulse — +2.0 V
  into 50 Ω, doubling to ~4 V at an unterminated T7 input, with a 2.6 ns threshold crossing. There
  is no pulse-to-pulse amplitude variation to produce a partial, plausible-looking deficit. Either
  the synchronizer clears or it doesn't, so the symptom is counts near zero, not a quiet 15 %
  shortfall.
* **The loopback measures it directly** (Communique 3, Test 5). If `min_high > 10 ns`, add the
  100 ns non-retriggerable one-shot; τ then becomes ~110 ns, known to ±15 %, and the 1 % ceiling
  settles near 500 kcps — a modest price for removing an unmodellable mode.

The genuinely *silent* T7-side failure is the opposite one: **double counting from ringing**, which
adds counts proportional to rate and looks like negative dead time. A 50 Ω back-matched source into
an unterminated coax gives a single reflection absorbed at the source, so it should not occur — but
a T-connector, a mismatched cable, or a 50 Ω terminator at the T7 changes that. Check for a
super-linear response against an attenuator; a correction model cannot represent it.

---

## 7. References

* H8259 series specifications — pulse-pair resolution, output pulse width, count linearity footnoted "random pulse, at 10 % count loss", +2.0 V into 50 Ω: <https://www.hamamatsu.com/content/dam/hamamatsu-photonics/sites/documents/99_SALES_LIBRARY/etd/PMTmodules_TPMO1113E.pdf>
* T7 high-speed counter, hardware implementation and pin conflicts: <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>
* Interrupt counter edge-rate ceilings (why they do not apply here): <https://support.labjack.com/docs/13-2-9-interrupt-counter-t-series-datasheet>
* T7 digital I/O thresholds and series impedance: <https://support.labjack.com/docs/a-2-digital-i-o-t-series-datasheet>
* `δn/n = n·δτ` derivation and the `σ/√N_raw` result: Communique 1 §2.3–2.4.
