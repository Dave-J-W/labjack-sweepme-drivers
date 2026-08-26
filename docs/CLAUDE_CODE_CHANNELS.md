# Communique 4 — Per-Channel Dead Time: H8259 and R7154 + ORTEC 590A

Three findings change the plan. Read §1 before writing any code.

| | Channel A | Channel B |
|---|---|---|
| Detector | Hamamatsu H8259 photon counting head | Hamamatsu R7154 → ORTEC 590A |
| Cabling | ~3 m to T7 | ~3 m to 590A, ~2 m to T7 |
| **τ_nom** | **67 ns** | **1100 ns** |
| τ range | 55–80 ns | 800–2200 ns |
| Model | type I (non-paralyzable) | **type II (paralyzable, turns over)** |
| Dominated by | the T7 counter, not the module | the 590A shaping amplifier |
| 1 % ceiling | ~800 kcps | **~11 kcps uncorrected** (see Communique 6) |
| Pin (as wired) | **CIO0 / DIO16** | **CIO1 / DIO17** |

The two channels differ by a factor of 16 in dead time and ~60 in usable rate. They must not
share one set of correction parameters.

**Operating assumption:** exactly one channel is active at a time, and the loopback self-test is
an offline maintenance action, never concurrent with a measurement. That makes the existing
C0/C1 wiring fine as-is.

---

## 1. Three things to fix before coding

### 1.1 Keep C0 + C1, but never enable both, and always disable Clock0

The resource conflicts only bite if you need two counters plus a clock at the same time. One
channel at a time, so they don't:

| Counter | Blocked by | Clock free for the loopback |
|---|---|---|
| CounterA — CIO0 / DIO16 (channel A) | Clock0, Clock1 | **Clock2** |
| CounterB — CIO1 / DIO17 (channel B) | Clock0, Clock2 | **Clock1** |

Note the inversion: the counter on CIO0 is tested with Clock**2**, and CIO1 with Clock**1**. Both
are 16-bit (`ROLL ≤ 65535`), which is ample — every ladder in Communique 3 uses `ROLL ≤ 8000`.

The one thing that will bite regardless: **T7 firmware enables Clock0 by factory default**
("Factory default will now enable ClockSource0 with prescale = 1 and count = 0"), and Clock0
blocks *both* CIO0 and CIO1. Neither counter will work out of the box until you explicitly
disable it. This is almost certainly the first bug you would hit.

```text
# acquisition preamble, every session
DIO_EF_CLOCK0_ENABLE = 0        # MANDATORY - factory default is enabled, blocks CIO0 and CIO1
DIO_EF_CLOCK1_ENABLE = 0
DIO_EF_CLOCK2_ENABLE = 0

# enable ONLY the active channel's counter; leave the other's DIO_EF disabled
DIO16_EF_ENABLE = 0 ; DIO16_EF_INDEX = 7 ; DIO16_EF_ENABLE = 1   # channel A (H8259)
# -- or --
DIO17_EF_ENABLE = 0 ; DIO17_EF_INDEX = 7 ; DIO17_EF_ENABLE = 1   # channel B (590A)

scan_list = [DIO{n}_EF_READ_A, STREAM_DATA_CAPTURE_16,
             CORE_TIMER,       STREAM_DATA_CAPTURE_16]
# 4 samples/scan at 1 kHz = 4 ksamples/s, 4 % of the T7's 100 ksample/s budget
```

Read back `DIO{n}_EF_ENABLE` after configuring and abort if it is 0 — a clock conflict fails at
enable time, and silently. Switching channels means: stop the stream, disable the outgoing
counter's DIO_EF, enable the incoming one, restart the stream with the new scan list and that
channel's τ parameters.

### 1.2 Channel A: never put a 50 Ω terminator at the T7 input

The H8259 output pulse height is **+2.0 V into a 50 Ω load**. The T7's logic-high threshold is
**~2.1 V typical**. A properly terminated H8259 output therefore sits *below* the T7 threshold.

| Termination at T7 | Amplitude at pin | Result |
|---|---|---|
| 50 Ω to GND | 2.0 V | **fails** — at/below threshold, amplitude-dependent count loss no model can describe |
| none (open) | ~4.0 V | OK, and within the T7's 5 V tolerance |

Since the module specifies +2.0 V into 50 Ω with a 50 Ω recommended load, its source impedance
is ≈50 Ω. A 50 Ω back-matched source driving coax into an open far end is the clean
configuration: the far end sees ~2× the incident wave (~4 V), and the single reflection is
absorbed at the matched source. **Leave the T7 end unterminated.** Verify with a scope at the
CIO0 terminal, not at the module.

Note this also invalidates the lumped-RC cable analysis from Communique 2 *for this channel*.
With a real 50 Ω driver into coax, cable capacitance does not lump — it is a transmission line.
The residual RC is only the T7's own 180 Ω into ~15 pF: 3.4 ns, needing 2.6 ns to cross 2.1 V
from a 4 V step, negligible against the module's 30 ns pulse. The lumped analysis still applies
to the loopback test, where the source is the T7's own 550 Ω FIO output.

### 1.3 Channel A: 30 ns output pulses are marginal for the T7

The H8259 emits **30 ns** wide pulses. The T7's minimum countable high time is estimated at
25–50 ns and is not published. If it lands above 30 ns, channel A loses counts in a
width-dependent, non-Poissonian way that **no dead-time correction can repair**.

This is the single highest-value measurement in the whole project: Test 5 of Communique 3
(high-time sweep on CIO0 with Clock2 as the source, `ROLL = 8000`, `CONFIG_A` from 800 down to 1). Two outcomes:

* `min_high ≤ 10 ns` → 30 ns has 3× margin, proceed as specified.
* `min_high > 10 ns` → insert a non-retriggerable one-shot (74HC221/74AHC221) at ~100 ns near
  the T7. τ_A becomes ~110 ns, known to ±15 %, type I by construction, and the 1 % ceiling
  moves to ~500 kcps — a modest price for removing an unmodellable failure mode.

---

## 2. Channel A — H8259 → CIO0 / DIO16

### 2.1 τ from the datasheet, two independent ways

The H8259 series datasheet publishes both a pulse-pair resolution and a count linearity figure
whose footnote reads *"Random pulse, at 10 % count loss"* — which is a dead-time spec in
disguise:

| Source | τ |
|---|---|
| Published pulse-pair resolution | **35 ns** |
| Inverted from count linearity 2.5 × 10⁶ s⁻¹ @ 10 % loss, paralyzable | 42.1 ns |
| Inverted from the same, non-paralyzable | 44.4 ns |

Two independent specs agreeing to ~20 % is a good sign. Hamamatsu's own count-rate correction
(their photon-counting SNR simulator and the "count rate linearity correction" figure in the
counting-head datasheets) uses the **paralyzable** form `N_obs = N_exp·e^(−N_exp·τ)` with
τ = pulse-pair resolution — so the module itself is type II.

### 2.2 But the T7 dominates, and that flips the model

The module emits 30 ns pulses with a 35 ns pulse-pair resolution, i.e. a minimum edge-to-edge
gap of only ~5 ns. The T7 needs 30 ns of high time plus a re-arm interval of 25–50 ns before it
will see the next edge. Series dead times: the longer stage dominates and the shorter one
contributes nothing, so

```
τ_A = (module pulse width) + (T7 re-arm) = 30 ns + [25, 50] ns = [55, 80] ns, nominal 67 ns
```

and the module's 35 ns paralyzable dead time is entirely subsumed. Because the dominant stage
is the T7's fixed digital blanking, **use type I** for this channel. Report the type-II value
at the same τ as a model band; at 1 Mcps the two differ by only 0.2 %, so it is a small term.

### 2.3 Budget, T = 0.1 s

| n [cps] | m [cps] | loss | C | sys = n·δτ | model | stat | total |
|---|---|---|---|---|---|---|---|
| 1e4 | 9 993 | 0.07 % | 1.0007 | 0.01 % | 0.00 % | 3.16 % | 3.16 % |
| 3e4 | 29 940 | 0.20 % | 1.0020 | 0.04 % | 0.00 % | 1.83 % | 1.83 % |
| 1e5 | 99 334 | 0.67 % | 1.0067 | 0.12 % | 0.00 % | 1.00 % | 1.01 % |
| 3e5 | 2.941e5 | 1.97 % | 1.0201 | 0.38 % | 0.02 % | 0.58 % | 0.69 % |
| 1e6 | 9.372e5 | 6.28 % | 1.0670 | 1.25 % | 0.20 % | 0.33 % | 1.31 % |

Ceilings (δτ = ±12.5 ns): 0.5 % at 400 kcps, **1 % at 800 kcps**, 2 % at 1.6 Mcps.
Loss reaches 10 % at 1.66 Mcps. Cap the channel at **1 Mcps** — above that the module's own
paralyzable loss (7 % at 2 Mcps) starts compounding with the T7's and the composite model stops
being trustworthy. The module's rated linearity limit (2.5 Mcps at 10 % loss) is never the
binding constraint here.

---

## 3. Channel B — R7154 → 590A → CIO1 / DIO17

### 3.1 The 590A sets the dead time, and it is microseconds

The ORTEC 590A is a spectroscopy amplifier plus timing SCA:

* Active-filter shaping with selectable **0.5, 1.5, 3.0 µs** time constants.
* **SCA output: NIM standard +5 V, 500 ns wide.**
* AMP INPUT: positive or negative, rise time 10–650 ns, decay > 30 µs for pole-zero
  cancellation, input impedance ≈1000 Ω, linear range 0–2 V.

For a semi-Gaussian active filter the peaking time is ≈2.2 × the shaping time constant. Two
events arriving within the peaking time pile up into a single pulse and produce one SCA output,
which is an **extending (paralyzable)** dead time:

| Shaping | peaking ≈ 2.2 τ_s | τ_B | 1 % loss at | turnover 1/(eτ) |
|---|---|---|---|---|
| **0.5 µs** | **1.1 µs** | **~1.1 µs** | 9.1 kcps | 334 kcps |
| 1.5 µs | 3.3 µs | ~3.3 µs | 3.0 kcps | 111 kcps |
| 3.0 µs | 6.6 µs | ~6.6 µs | 1.5 kcps | 56 kcps |

**Set the shaping to 0.5 µs.** Anything longer costs a factor of 3–6 in usable rate for no
benefit — energy resolution is irrelevant when you are counting single photoelectrons.

The 500 ns SCA output width is *subsumed*: survivors of the amplifier are already >800 ns
apart, so a 500 ns non-extending stage downstream removes nothing. Likewise the T7 contributes
exactly zero on this channel — 500 ns pulses at +5 V are enormous compared to any T7 threshold
or re-arm time. All of the front-end uncertainty from Communique 2 vanishes here; all of the
uncertainty is in the amplifier.

```
τ_B = [800, 2200] ns, nominal 1100 ns, model = type II (paralyzable)
```

The wide range reflects genuine ignorance about where in the pulse the SCA re-triggers and how
the baseline restorer behaves. δτ = ±700 ns is large in absolute terms, and since the
post-correction systematic is `n·δτ`, that is what limits this channel.

### 3.2 Budget, T = 0.1 s

| n [cps] | m [cps] | loss | C | sys = n·δτ | model | stat | total |
|---|---|---|---|---|---|---|---|
| 1e3 | 998.9 | 0.11 % | 1.0011 | 0.07 % | 0.00 % | 10.01 % | 10.01 % |
| 3e3 | 2 990 | 0.33 % | 1.0033 | 0.21 % | 0.00 % | 5.78 % | 5.79 % |
| 1e4 | 9 891 | 1.09 % | 1.0111 | 0.70 % | 0.01 % | 3.18 % | 3.26 % |
| 3e4 | 29 026 | 3.25 % | 1.0336 | 2.10 % | 0.05 % | 1.86 % | 2.80 % |
| 1e5 | 89 583 | 10.42 % | 1.1163 | 7.00 % | 0.54 % | 1.06 % | 7.10 % |

Ceilings: 0.5 % at 7.1 kcps, 1 % at 14 kcps, 2 % at 29 kcps, 5 % at 71 kcps.

> **Superseded — read Communique 6.** This table assumes τ uncertainty is the only error and that
> correcting is always better than not. Both are wrong for this chain. With τ_max = 2× τ_nom, the
> paralyzable inversion over-corrects violently near the turnover, so **correcting is worse than
> reporting the raw rate above ~60 kcps.** The 10 % error point is 64 kcps corrected, 115 kcps
> uncorrected. Default channel B to `deadtime_model = "none"` until τ is measured to ±20 %.

Below ~3 kcps the 0.1 s Poisson noise (>5 %) swamps everything and the correction is cosmetic.
Between 10 kcps and 100 kcps the correction is worth applying but the τ ignorance dominates.
Above ~100 kcps this channel needs a real τ calibration or different electronics.

### 3.3 Paralyzable turnover — this needs a hard guard

Type II is **not monotonic**. Measured rate peaks at `1/(eτ)` and then *falls*:

* τ = 1.1 µs → max observable m = **334 kcps**
* τ = 2.2 µs (worst case) → max observable m = **167 kcps**

Above that, one measured rate maps to two true rates and the driver would silently report the
lower one while the light is getting brighter. Required behaviour:

```python
if m * tau_max >= 1/math.e:
    flags |= AMBIGUOUS
    return None            # refuse to report a corrected rate
```

Plus a sweep-level monotonicity check: if measured rate *decreases* while the excitation or
attenuator setting increases, raise `SATURATED` and stop. This is the failure mode most likely
to produce plausible-looking but wrong data.

### 3.4 590A settings that matter for counting

* **Integral mode (LLD only, upper level defeated).** In Normal/Window mode, pile-up shifts
  amplitudes out of the window and the loss becomes larger and non-monotonic in a way neither
  dead-time model describes. Integral mode keeps tail-riding pulses counted.
* **Unipolar output, BLR on**, shaping 0.5 µs.
* **Terminate the PMT cable at the 590A.** The AMP INPUT is ~1000 Ω, so ~3 m of unterminated
  50 Ω coax from the R7154 anode will ring. Use a 50 Ω feedthrough terminator or a BNC tee with
  a 50 Ω load. Ringing here does not change τ much (the µs shaping integrates it away) but it
  does move the effective pulse height, and therefore the discriminator threshold and the
  plateau.
* The R7154 tube itself contributes only nanoseconds of dead time and is irrelevant to τ. Its
  relevance is elsewhere: single-electron pulse height distribution and afterpulsing, which set
  the LLD plateau and can inflate the variance above the Fano prediction.
* Note the 590A AMP INPUT expects a preamp-shaped signal (decay > 30 µs). A bare anode pulse is
  not that. If the LLD setting turns out to be twitchy or the plateau is poor, a charge-sensitive
  preamplifier between tube and 590A is the fix — but it will not change τ_B.

---

## 4. Driver configuration to ship

```python
# Exactly one channel is active at a time. `active_channel` is a driver parameter;
# the other channel's DIO_EF stays disabled.
CHANNELS = {
  "A_H8259": {
      "counter_dio": 16,                 # CIO0
      "loopback_clock": 2,               # CIO0 is blocked by Clock0 & Clock1
      "label": "H8259 photon counting head",
      "deadtime_model": "type1",
      "tau_nom_s": 67e-9,
      "tau_min_s": 55e-9,
      "tau_max_s": 80e-9,
      "max_rate_cps": 1.0e6,             # hard cap; flag above
      "warn_loss": 0.05, "max_loss": 0.20,
      "notes": "tau dominated by T7 re-arm, not the module. Module PPR 35 ns "
               "(paralyzable) is subsumed. DO NOT 50-ohm-terminate at the T7: "
               "module gives +2.0 V into 50 ohm vs ~2.1 V threshold.",
  },
  "B_R7154_590A": {
      "counter_dio": 17,                 # CIO1
      "loopback_clock": 1,               # CIO1 is blocked by Clock0 & Clock2
      "label": "R7154 + ORTEC 590A TSCA",
      "deadtime_model": "type2",
      "tau_nom_s": 1.1e-6,
      "tau_min_s": 0.8e-6,
      "tau_max_s": 2.2e-6,
      "max_rate_cps": 1.0e5,             # well below the 334 kcps turnover
      "warn_loss": 0.05, "max_loss": 0.20,
      "requires": {"590A_shaping_us": 0.5, "590A_mode": "integral"},
      "notes": "tau = amplifier pile-up, paralyzable, turns over at 1/(e*tau). "
               "SCA 500 ns output and the T7 contribute nothing. Scale tau by "
               "shaping/0.5us if the shaping switch is changed.",
  },
}
# Disable all three clocks during acquisition. Clock0's factory default is ENABLED and it
# blocks both CIO0 and CIO1. Only the active channel's loopback_clock is enabled, and only
# during the offline self-test.
CLOCK_PREAMBLE = {"DIO_EF_CLOCK0_ENABLE": 0,
                  "DIO_EF_CLOCK1_ENABLE": 0,
                  "DIO_EF_CLOCK2_ENABLE": 0}
```

On channel switch: stop the stream, disable the outgoing counter's DIO_EF, run the clock
preamble again, enable the incoming counter, restart the stream. Do not leave both counters
enabled — it costs nothing electrically but it invites the wrong τ being applied to the wrong
column, which is the failure mode this whole file exists to prevent.

**If the 590A shaping switch is moved, τ_B must move with it** (`τ_B ≈ 2.2 × shaping`). Make the
shaping setting a required driver parameter rather than a comment, and record it per gate. A
silently wrong τ_B by a factor of 3 is the most likely long-term data-quality failure in this
setup.

---

## 5. Priorities

1. Add the clock preamble — `DIO_EF_CLOCK0_ENABLE = 0` above all. Without it neither CIO0 nor
   CIO1 counts at all, and it fails silently.
2. Scope the H8259 pulse at the CIO0 terminal. Confirm ~4 V, ~30 ns, no terminator.
3. Run Communique 3 Test 5 on CIO0 with Clock2 as the source, PMT disconnected. If
   `min_high > 10 ns`, add the 100 ns one-shot before trusting channel A at any rate.
4. Set the 590A to 0.5 µs shaping, Integral mode, and record the setting.
5. Ship the τ values above with the bounds propagated as `sigma_sys`. They are good to ~1 % up
   to 800 kcps on A and 14 kcps on B — adequate for most work, and honest about where they
   stop being adequate.
6. Later, when a calibration is possible, channel B is where it pays: a measured τ_B would buy
   roughly a factor of 10 in usable rate. Channel A gains much less, because the loopback test
   already pins down its dominant term.

---

## 6. References

* H8259 series specifications (count linearity footnoted "random pulse, at 10 % count loss", pulse-pair resolution, output pulse width, +2.0 V into 50 Ω, recommended load 50 Ω): <https://www.hamamatsu.com/content/dam/hamamatsu-photonics/sites/documents/99_SALES_LIBRARY/etd/m-h8259e.pdf> and the PMT modules catalogue <https://www.hamamatsu.com/content/dam/hamamatsu-photonics/sites/documents/99_SALES_LIBRARY/etd/PMTmodules_TPMO1113E.pdf>
* Hamamatsu photon counting SNR / count-linearity simulator — states explicitly that the paralyzable equation `N_obs = N_exp·e^(−N_exp·τ)` is used for counting heads: <https://www.hamamatsu.com/us/en/resources/interactive-tools/photon-counting-snr-simulator.html>
* Hamamatsu, *Photon Counting Using Photomultiplier Tubes* (technical note): <http://users.df.uba.ar/bragas/Labo5_1er2011/PMT_photoncounting.pdf>
* ORTEC 590A operating and service manual — shaping times, SCA output +5 V/500 ns, AMP INPUT characteristics: <https://www.ortec-online.com/-/media/ametekortec/manuals/5/590a-mnl.pdf>
* ORTEC, *Single-Channel Pulse-Height Analyzers* introduction — Integral vs Normal vs Window modes, timing SCA walk-free output: <https://www.ortec-online.com/-/media/ametekortec/other/sca-introduction.pdf>
* T7 high-speed counter clock-resource conflicts: <https://support.labjack.com/docs/13-2-8-high-speed-counter-t-series-datasheet>
* T7 firmware notes (Clock0 enabled by factory default): <https://support.labjack.com/docs/t7-firmware>
* T7 digital I/O thresholds and series impedance: <https://support.labjack.com/docs/13-0-digital-i-o-t-series-datasheet>, <https://support.labjack.com/docs/a-2-digital-i-o-t-series-datasheet>
