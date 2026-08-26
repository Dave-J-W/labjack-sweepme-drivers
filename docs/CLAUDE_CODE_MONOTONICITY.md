# Communique 5 — Decision on the Monotonicity Guard, and the 9302

## 1. Verdict: don't build it as proposed. Scope it to channel B, and make it active, not passive.

The reasoning is sound about the failure mode. The proposed implementation would not catch it and
would fire constantly.

### 1.1 Why "flag any decrease versus the previous gate" fails

**It fires on noise about half the time.** For a stationary source, consecutive gates satisfy
`P(N₂ < N₁) ≈ 0.5`. To get the false-positive rate below 1 % per gate you need a threshold of
≈3.3σ on the difference, i.e. `√(2/N) × 2.33`. At 10 kcps with 0.1 s gates (N = 1000) that is a
**10.4 % decrease** before you may flag. A genuine post-turnover excursion is often a slow drift
smaller than that, so the threshold that makes it quiet also makes it blind.

**It fires on physics.** In SweepMe! the swept variable is usually wavelength, position, delay,
or time — quantities where the count rate legitimately rises and falls. A decrease flag would
trigger on the falling edge of every emission peak. Flags that fire on normal data get ignored,
which is worse than no flag.

**Two of the three chains cannot turn over at all.** Channel A (H8259) and the future 9302 chain
are type I: `m = n/(1+nτ)` is monotonic and bounded by `1/τ`. Arming a turnover guard there is
pure false-positive generation. **Arm anything turnover-related only when
`deadtime_model == "type2"`** — today that is channel B alone.

### 1.2 Build this instead

**(a) Per-gate, no plumbing: record the distance to the cliff as a number.**
Emit `m_tau_max = m · tau_max_s` in the output columns alongside the flags, and add a soft warning
between the current hard guard and zero:

| Condition | Flag | Meaning |
|---|---|---|
| `m·τ_max ≥ 1/e` (≈0.368) | `AMBIGUOUS` (existing, refuse) | at the turnover; reading is double-valued |
| `m·τ_max ≥ 0.15` | `NEAR_TURNOVER` (new, warn) | correction-dominated; on channel B this is m ≥ 68 kcps |
| else | — | |

For channel B (τ_max = 2.2 µs) the soft threshold lands at 68 kcps, which is consistent with the
error budget in Communique 4 §3.2 — the systematic is already 7 % at 100 kcps. The warning is
telling the truth about the regime, not crying wolf.

**(b) One-shot branch verification, as an explicit driver action.**
The only thing that actually resolves which branch you are on is a known perturbation. On the
principal branch `dm/dn > 0`; past the turnover `dm/dn < 0`. So:

```
measure m at the current setting
change the flux by a known factor k < 1 (attenuator, slit, HV, shutter, lamp current)
measure m again
if m increased when the flux decreased  ->  SATURATED, past the turnover, refuse the run
if m decreased  ->  principal branch confirmed
if m changed by << expected            ->  approaching the turnover, back off
```

Expose this as a manual driver action ("Verify dead-time branch") run at setup and at the
brightest point of a planned sweep — not automatic, because it requires actuating something the
driver does not own. Two gates and one attenuator move. This is a positive test; everything else
is inference.

**(c) State the residual blind spot rather than pretending to close it.**
With the hard guard evaluated at `τ_max = 2.2 µs` it fires for any `m ≥ 167 kcps`. Working
backwards on the upper branch with `τ_nom = 1.1 µs`, the region that escapes detection is
**true rates above ~2.4 Mcps on channel B** — roughly 24× the recommended 100 kcps cap. That is
reachable with the room lights on, and it is the one case where (b) is the only protection. Put
this number in the driver documentation.

**(d) Do not wire to the sweep drive value.** Reading SweepMe!'s current sweep value or taking a
named variable from another driver adds coupling for a test that is invalid whenever the swept
quantity is not monotonic in flux — which is most of the time.

### 1.3 This may be moot soon

If the 9302 replaces the 590A on the R7154, τ drops from ~1.1 µs to ~130 ns, the chain becomes
type I, and **the turnover disappears entirely**. Then no channel needs a monotonicity guard.
Worth knowing before investing in (b): if the 590A is being retired, build only (a) and (c).

---

## 2. The 9302 — two structural problems confirmed, and a free bonus

ORTEC 9302 Amplifier-Discriminator: single-wide NIM module with a wideband high-gain amplifier
and integral leading-edge discriminator, counting to 100 MHz, **pulse-pair resolution <10 ns
(typically 9 ns)**, gain ×20/×200, dc-coupled 50 Ω input with 50 mV maximum linear amplitude,
walk ≤2.0 ns.

**Problem 1 — NIM levels.** The discriminator output is fast *negative* NIM. The T7 needs a
positive excursion above ~2.1 V and will see nothing at all. Not a marginal-detection problem; a
zero-counts problem.

**Problem 2 — pulse width.** ~10 ns output pulses are far below the T7's minimum countable high
time (25–50 ns estimated, and the loopback measures it).

Both are solved by the same part: a NIM→TTL converter feeding a **non-retriggerable** monostable
set to ~100 ns (74HC221/74AHC221), mounted at the T7 end. Then:

```
τ_9302_chain ≈ 100 ns (one-shot) + T7 re-arm ≈ 130 ns, type I by construction
```

The 9302's own 9 ns pulse-pair resolution is negligible against that, so the datasheet number
barely matters — which is why its provisional τ is low-risk. The one-shot both fixes the two
structural problems and makes τ a quantity you set rather than infer. Ceiling: ~1 % at ~700 kcps,
loss 10 % at ~850 kcps.

**Bonus.** The 9302 has a **rate monitor output**: >+2.0 V when the count rate is at or above a
front-panel-selected threshold (1 kHz, 10 kHz, 100 kHz, or 1 MHz), and 0 ± 0.2 V below. Those are
T7-readable logic levels. Wire it to a spare DIO, set the threshold to 1 MHz, and read it as a
**hardware over-rate interlock** — no plumbing, no sweep-value knowledge, no false positives on a
spectrum. Sample it in the same stream scan via `FIO_STATE`/`EIO_STATE` or read it per gate by
command-response. This is a better saturation guard than anything inferable from the count stream,
and it exists in hardware today.

---

## 3. On the rest of the list

**Bench order 1 → 2 → 3: agreed, no changes.** One addition to step 1: while the scope is already
on the bench and the PMT is disconnected, also scope the H8259 pulse *at the CIO0 terminal* with
the PMT reconnected — amplitude (~4 V, not 2.0 V), width (~30 ns), and absence of a 50 Ω
terminator. That check can invalidate every number on channel A and it costs nothing extra while
the probe is out.

**590A shaping switch: make it stronger than a check.** Give `590A_shaping_us` **no default** and
refuse to configure channel B until it is explicitly set. A parameter with a default of 0.5 can be
silently wrong; a parameter that blocks acquisition cannot.

**Long gates: don't support them.** Rather than chasing LJM host-buffer limits at 10 s gates, cap
`gate_s` at ~1 s and get long integrations by averaging many 0.1 s gates. Same statistics, and it
buys a diagnostic for free: the empirical variance across gates can be compared to the predicted
Fano factor `(1 − mτ)²`. Agreement is reassuring; **excess** variance flags double counting,
afterpulsing, or source drift. Note this is a one-sided test — source instability inflates the
variance, so `F > prediction` is suggestive rather than conclusive, while `F ≈ prediction` is a
real check that τ and the wiring are sane.

**`switch_channel()`: remove it.** SweepMe!'s model is two sequencer entries, and the operating
assumption is one channel at a time. Dead code with a plausible name will eventually get called.

**Sidecar seeding: agreed, low priority** — but it is the step that unlocks channel A's accuracy
(δτ from ±12.5 ns down to whatever the ladders measure). Do it immediately after the first full
ladder run, not later.

---

## 4. References

* ORTEC 9302 Amplifier-Discriminator manual — NIM module, 100 MHz, pulse-pair resolution <10 ns / typically 9 ns, ×20/×200 gain, 50 Ω dc-coupled input, 50 mV linear range, rate monitor thresholds and levels: <https://www.ortec-online.com/-/media/ametekortec/manuals/9/9302-mnl.pdf>
* ORTEC fast-timing discriminator selection guide — 9302 listed at 100 MHz burst rate, 10 ns pulse-pair resolving time, leading-edge mode: <https://www.ortec-online.com/-/media/ametekortec/other/fast-timing-discriminator-selection-guide.pdf>
* Fano factor for a dead-time-modified Poisson process, `F = (1 − mτ)²`: Communique 1 §2.4; Yu & Fessler, *Phys. Med. Biol.* **45** (2000) 2043, <https://doi.org/10.1088/0031-9155/45/7/324>
* Paralyzable turnover and Lambert-W inversion: Communique 1 §2.2.
