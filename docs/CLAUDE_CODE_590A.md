# Communique 6 — How Bad Is the 590A? (0.5 µs shaping, fastest setting)

**Short answer: bad, and in a way that makes the correction itself a liability.** With τ known
only to a factor of two, applying the paralyzable inversion to channel B is **worse than
reporting the raw rate** above ~60 kcps, because the Lambert-W inversion diverges near the
turnover while the raw measurement errs gently. The 10 % error point lands at **64 kcps
corrected / 115 kcps uncorrected**. Communique 4 §3.2's table assumed τ uncertainty was the only
error term and treated the correction as unconditionally beneficial; both assumptions were wrong.

*Supersedes an earlier draft of this file, which overstated the pile-up gain coefficient by ~5×
(§2.1) and claimed a constant "31 % of the error survives correction" (§3). The error is not a
constant fraction of the loss — it is violently asymmetric in τ, which is the whole point.*

---

## 1. What a dead-time model *can* represent

Two events arriving within the shaping amplifier's peaking time pile up into a single peak and
produce one SCA output. With 0.5 µs shaping the peaking time is ≈2.2 τ_s ≈ **1.1 µs**, and because
every arrival restarts the overlap window regardless of whether it was recorded, this part is
genuinely paralyzable: `m = n·e^(−nτ)`. That is the correctable part, and it is what τ_B = 1.1 µs
[0.8, 2.2] describes.

Note the SCA output width puts a hard floor under τ independent of shaping: the amplifier can
resolve two peaks 1.1 µs apart, but **two SCA triggers closer than 500 ns merge into one rising
edge**, so τ ≥ 500 ns always. Shortening the shaping below 0.5 µs would not help even if the
switch offered it.

---

## 2. What it cannot represent

### 2.1 Pile-up *gain* — the response has a positive term, not only loss

A PMT counting single photons has a broad single-electron pulse-height distribution, and a
substantial fraction of real photoelectrons sits **below** the LLD and is never counted. Two such
sub-threshold pulses arriving within the peaking time sum and can cross the threshold, producing
a count that would not have existed at low rate.

So the true response has the form

```
m(n) ≈ n·ε·e^(−nτ)  +  (gain coefficient)·n²τ·ε'   …
        └── loss ──┘     └──── extra counts ────┘
```

A pure dead-time model has only the first term. The extra count requires that **neither** pulse be
above the LLD on its own — if one already is, it is counted once regardless — so the coefficient is
`(1−ε)²·p_sum`, not `(1−ε²)·p_sum`. With ε ≈ 0.7 that is 0.045, an order of magnitude smaller than
the 0.25 quoted in an earlier draft of this file. Since ε is unknown, bracket it:

| ε (fraction of photoelectrons above LLD) | pair-sum coefficient |
|---|---|
| 0.9 | 0.005 |
| 0.7 | 0.045 |
| 0.5 | 0.125 |
| 0.3 | 0.245 |

A second mechanism — a sub-threshold pulse riding the ~3 µs *tail* of an earlier pulse — has a
wider time window but a partial boost, so it is of comparable size. Net: bracket the gain
coefficient `g ∈ [0.03, 0.30]`. Both terms are first order in `nτ`, with **opposite signs**.

This is not a small correction to a correction. It is why calibrating τ better does not fix the
channel: the functional form is wrong, so a single-parameter fit cannot be right at two different
rates. It also means the raw data look *more* linear than the physics is — the gain term masks
part of the loss — so applying a paralyzable correction with the nominal τ **over-corrects**, and
corrected rates on channel B are biased high.

### 2.2 Baseline-restorer failure — a rate-dependent effective threshold

A unipolar shaped pulse train shifts the DC baseline in proportion to rate × pulse area. The BLR
fights this, but only while there is baseline left to measure. ORTEC states the limit plainly in
their amplifier introduction: at some upper counting rate there is inadequate baseline between
pulses for the restorer to control, and above that the baseline shifts strongly with increasing
count rate.

The shaped pulse occupies ≈6 τ_s ≈ **3 µs** of the trace, so the duty factor is `n × 3 µs`:

| n | duty factor | BLR |
|---|---|---|
| 30 kcps | 9 % | in control |
| 100 kcps | 30 % | losing control |
| 200 kcps | 60 % | degraded |
| **333 kcps** | **100 %** | **no baseline exists** |

Once the baseline moves, the fixed LLD sits at a different point on the single-electron
distribution, so the *detection efficiency itself* becomes rate-dependent — in a direction and
magnitude that depend on coupling polarity and BLR behaviour and cannot be predicted from
specifications. Note the duty ceiling (333 kcps) and the paralyzable turnover (334 kcps at
τ_nom, 167 kcps at τ_max) land in the same place. That is not a coincidence; both are set by the
shaped pulse occupying the whole trace.

### 2.3 Pole-zero mismatch — specific to this configuration

The 590A AMP INPUT expects a preamp-shaped signal with decay > 30 µs for proper pole-zero
cancellation. A bare R7154 anode pulse is nothing like that, so the PZ network has no long tail
to cancel and will instead introduce a per-pulse baseline artifact on the shaping timescale. If
undershoot is visible on the amplifier output, every event depresses the baseline for
microseconds and the loss becomes **history-dependent** — a following pulse riding on an
undershoot may fall below threshold. That is a different time constant from the peaking time and
a different functional form again.

This one is checkable in five minutes: put a scope on AMP OUTPUT with the real PMT signal and
adjust PZ to minimise undershoot. If it cannot be nulled, the chain needs a charge-sensitive
preamplifier — which would not change τ_B, but would make the PZ adjustment meaningful.

---

## 3. Where the reported value is wrong by 1 % and by 10 %

This is the table to read. "Uncorrected" means reporting the raw measured rate. "Corrected"
means applying the shipped dead-time model, evaluated at the **worst edge of the τ band** —
because that is what you are exposed to, not the nominal.

| Chain | τ | δτ/τ | Uncorrected 1 % | Uncorrected 10 % | Corrected 1 % | Corrected 10 % | What correction buys |
|---|---|---|---|---|---|---|---|
| A — H8259 → T7 | 67 ns | 19 % | 151 kcps | 1.66 Mcps | 764 kcps | 7.0 Mcps | **4.2×** |
| **B — R7154 → 590A** | **1.1 µs** | **64 %** | **10.8 kcps** | **115 kcps** | **7.7 kcps** | **64 kcps** | **0.6× — it hurts** |
| C — R7154 → 9302 (future) | 130 ns | 12 % | 78 kcps | 855 kcps | 660 kcps | 6.1 Mcps | **7.1×** |

Channels A and C never reach 10 % inside their usable range: their practical caps (1 Mcps and
700 kcps) sit at ~1.3 % and ~1.1 % corrected error respectively, and the 10 % crossings are
several megacounts beyond anything the hardware can deliver.

**Channel B is the outlier, and not in the direction the previous draft of this file claimed.**

### 3.1 Channel B, side by side

τ_true = 1.1 µs, unmodelled pile-up gain g = 0.15. "CORR range" spans τ_used from 0.8 to 2.2 µs.

| True n | Measured m | Duty | Raw error | Corrected, best τ edge | Corrected, worst τ edge |
|---|---|---|---|---|---|
| 3 kcps | 2 992 | 1 % | −0.3 % | −0.0 % | +0.4 % |
| 10 kcps | 9 907 | 3 % | −0.9 % | −0.1 % | +1.3 % |
| 20 kcps | 19 631 | 6 % | −1.8 % | −0.3 % | +2.7 % |
| 30 kcps | 29 175 | 9 % | −2.8 % | −0.4 % | +4.2 % |
| 40 kcps | 38 542 | 12 % | −3.6 % | −0.5 % | +5.8 % |
| **60 kcps** | 56 762 | 18 % | −5.4 % | −0.8 % | **+9.3 %** |
| 80 kcps | 74 317 | 24 % | −7.1 % | −1.0 % | +13.4 % |
| 100 kcps | 91 233 | 30 % | −8.8 % | −1.3 % | +18.4 % |
| 150 kcps | 130 900 | 45 % | −12.7 % | −1.8 % | +37.3 % |
| 200 kcps | 167 100 | 60 % | −16.4 % | −2.3 % | +119 % |

**Answer to "where is the 10 % point":**

| Correcting with | 10 % error at | duty |
|---|---|---|
| τ_used = 2.2 µs (upper bound of the band) | **64 kcps** | 19 % |
| τ_used = 1.1 µs (exactly right) | 290 kcps | 87 % |
| τ_used = 0.8 µs (lower bound) | 786 kcps | — |
| **not correcting at all** | **115 kcps** | 35 % |

Sensitivity to the unknown gain coefficient is minor by comparison: g = 0 gives 72 kcps and
g = 0.30 gives 57 kcps, against 64 kcps at g = 0.15. **The τ band, not the pile-up gain, is what
sets the ceiling.**

### 3.2 Why the error is so asymmetric — and why correcting can be worse than not

The raw measured rate errs *gently and monotonically*: it is always low, by roughly `nτ`, and it
never blows up. The paralyzable inversion `n̂ = −W₀(−mτ)/τ` errs *violently*, because it diverges
as `m·τ_used → 1/e`. Over-estimating τ therefore over-corrects catastrophically — +119 % at
200 kcps — while under-estimating it stays quietly small at −2.3 %. There is no symmetry to
average out.

Break-even: with τ_true = 1.1 µs, correcting beats not correcting only if τ is known to better
than roughly **±45 %**:

| δτ/τ | Corrected 10 % at | vs. uncorrected 115 kcps |
|---|---|---|
| 10 % | 219 kcps | helps (1.9×) |
| 20 % | 174 kcps | helps (1.5×) |
| 30 % | 144 kcps | helps (1.25×) |
| 40 % | 122 kcps | marginal |
| **as shipped (τ_hi = 2× τ_nom)** | **64 kcps** | **hurts (0.6×)** |

This flips the operating rule for channel B. Two defensible configurations, and one that is not:

* **Below ~10 kcps:** correct or don't, it makes under 1 % of difference. Correct, and record it.
* **10–100 kcps, τ never measured:** **report the raw rate and state the loss as a known
  one-sided bias** (−1 % at 10 kcps rising to −9 % at 100 kcps). This is honest, bounded, and
  monotonic. Do *not* apply the paralyzable inversion with a factor-of-two τ band.
* **10–200 kcps with τ measured to ±20 % or better:** correct, and you get to ~175 kcps at 10 %.
* **Above ~100 kcps:** the duty factor exceeds 30 %, the baseline restorer starts losing control,
  and nothing above is trustworthy regardless.

Implementation consequence: on a `type2` channel, gate the correction on how well τ is known.
If `(tau_max − tau_min)/tau_nom > 0.5`, default `deadtime_model` to `"none"` for that channel and
emit the expected loss as a separate advisory column rather than folding it into the reported
rate. Correcting badly is worse than not correcting, and only on paralyzable chains is that true.

---

## 4. The fix

**Not a better τ alone — though τ is where the leverage is.** Getting δτ/τ from 64 % to 20 %
moves the 10 % ceiling from 64 kcps to 174 kcps, a 2.7× gain, and makes correction worth applying
at all. That is achievable with an attenuator-ladder measurement (Communique 1 §2.5c) spanning
10–200 kcps.

**Option 1 — empirical response curve.** Measure `m` versus a calibrated attenuator ladder across
the full operating range and invert by interpolation rather than by formula. This absorbs the
pile-up gain, BLR drift, and pole-zero artifacts together, and it avoids the Lambert-W divergence
entirely because you never extrapolate. Must span the whole range you intend to use. Store with
the shaping setting and LLD recorded; re-measure if either moves.

**Option 2 — retire the 590A, use the 9302.** No shaping amplifier, so no baseline restorer to
exhaust, no pole-zero adjustment, and no microsecond window in which sub-threshold pulses can sum.
τ ≈ 130 ns, type I, δτ/τ ≈ 12 %, and the 10 % ceiling moves from 64 kcps to ~6 Mcps — far beyond
anything else in the chain, so the channel would then be limited by the tube and the T7, not the
electronics.

A spectroscopy amplifier at 0.5 µs shaping is a good instrument being asked to do the wrong job:
it exists to measure pulse *height* precisely, which costs microseconds, and you are discarding
that information while paying the microseconds anyway. If the 9302 is on order, hold channel B
below ~10 kcps and report raw rates until it arrives, rather than calibrating a chain you are
about to replace.

---

## 5. References

* ORTEC 590A manual — 0.5/1.5/3.0 µs active-filter shaping, SCA output +5 V/500 ns, AMP INPUT rise 10–650 ns and decay > 30 µs for pole-zero, ~1 kΩ input: <https://www.ortec-online.com/-/media/ametekortec/manuals/5/590a-mnl.pdf>
* ORTEC, *Choosing the Right Amplifier for the Application* — baseline restorer behaviour and the count-rate limit above which the baseline shifts strongly: <https://www.ortec-online.com/-/media/ametekortec/other/amplifier-introduction.pdf>
* ORTEC, *Single-Channel Pulse-Height Analyzers* — peak-sensing vs zero-crossover SCA triggering, Integral/Normal/Window modes: <https://www.ortec-online.com/-/media/ametekortec/other/sca-introduction.pdf>
* ORTEC 9302 manual — pulse-pair resolution <10 ns (typically 9 ns), 100 MHz, rate monitor output: <https://www.ortec-online.com/-/media/ametekortec/manuals/9/9302-mnl.pdf>
* Pile-up as distinct from dead time, and models with both loss and gain terms: Usman & Patil, *Nucl. Eng. Technol.* **50** (2018) 1006, <https://doi.org/10.1016/j.net.2018.06.014>; Müller, "Generalized dead times," *Nucl. Instrum. Methods A* **301** (1991) 543, <https://doi.org/10.1016/0168-9002(91)90021-H>
