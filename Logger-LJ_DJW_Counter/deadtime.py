"""Dead-time correction for the T7 counter channels.

Notation follows Knoll 4th ed. ch. 4.7:

    n   true incident rate [1/s]
    m   measured (recorded) rate [1/s]
    tau dead time [s]
    T   gate time [s]

    type I  non-paralyzable:  m = n/(1 + n*tau)   ->  n = m/(1 - m*tau)
    type II paralyzable:      m = n*exp(-n*tau)   ->  n = -W0(-m*tau)/tau

Three things here are easy to get wrong and are the reason this is its own module.

**The uncertainty is the exact band, not the linearised n*dtau.** For type I,
dn/dtau = n^2 exactly, so the relative systematic is n*dtau -- it depends on the
*absolute* uncertainty of tau, not on tau itself. For type II that identity gains
a factor 1/(1 - n*tau) and the band is asymmetric, so the linear form understates
it: at 100 kcps on channel B it gives 7.0 % where the true band is 9.4 %. Both
budget tables in the documents use the linear form. This module computes
0.5*(n_hi - n_lo) from the actual inversions instead.

**sigma_stat uses the RAW counts.** Dead time makes them sub-Poissonian with Fano
factor (1 - m*tau)^2, and that reduction cancels exactly against the correction's
variance inflation, leaving relative uncertainty 1/sqrt(N_raw). Using the
corrected counts understates the error bar by sqrt(1 - m*tau). Note the
derivation is type I; on a paralyzable channel treat n/sqrt(N_raw) as a
serviceable approximation rather than an identity.

**sigma_sys does not average down.** It is a scale error, fully correlated across
a sweep, so it must be reported in its own column and never combined in
quadrature when averaging gates.

No scipy. Type II needs Lambert W0, but substituting u = n*tau and y = m*tau
turns the inversion into u*exp(-u) = y on u in [0, 1], where the left side rises
monotonically from 0 to 1/e -- so a bracketed solve is enough, and the driver
keeps no dependency SweepMe! does not ship.
"""

import math

E = math.e
INV_E = 1.0 / math.e

# --- flags ------------------------------------------------------------------
# Strings rather than a bitfield: they land in a data column, where being
# readable six months later beats being compact.

LOSS_HIGH = "LOSS_HIGH"                    # loss above warn_loss
LOSS_OUT_OF_RANGE = "LOSS_OUT_OF_RANGE"    # loss above max_loss; still reported
TAU_INCONSISTENT = "TAU_INCONSISTENT"      # type I, m*tau_max >= 1: unphysical
AMBIGUOUS = "AMBIGUOUS"                    # type II past the turnover
RATE_ABOVE_CAP = "RATE_ABOVE_CAP"          # above the channel's documented cap
PROVISIONAL_TAU = "PROVISIONAL_TAU"        # front end not datasheet-confirmed
NEAR_TURNOVER = "NEAR_TURNOVER"            # type II, correction-dominated regime
RESPONSE_NOT_MODELLED = "RESPONSE_NOT_MODELLED"   # above the honest ceiling
BLR_DEGRADED = "BLR_DEGRADED"              # shaped-pulse duty too high
TAU_BAND_PAST_BREAKEVEN = "TAU_BAND_PAST_BREAKEVEN"   # tau too poorly known for
                                           # correcting to beat not correcting
SATURATED = "SATURATED"                    # branch check: m rose as flux fell

# Soft warning between the hard AMBIGUOUS guard at 1/e and comfortable operation.
# On channel B (tau_max 2.2 us) this lands at m >= 68 kcps, where Communique 4
# section 3.2 already puts the systematic near 7 % -- so it reports the regime
# honestly rather than crying wolf.
NEAR_TURNOVER_FRACTION = 0.15

# Flags travel as strings inside the driver, but reach a data file as a single
# integer -- the brief specifies a bitfield, and a text column is awkward to plot
# or filter on. Bits are append-only: never renumber one, or old data files stop
# meaning what they said.
FLAG_BITS = {
    LOSS_HIGH: 1 << 0,
    LOSS_OUT_OF_RANGE: 1 << 1,
    TAU_INCONSISTENT: 1 << 2,
    AMBIGUOUS: 1 << 3,
    RATE_ABOVE_CAP: 1 << 4,
    PROVISIONAL_TAU: 1 << 5,
    SATURATED: 1 << 6,
    NEAR_TURNOVER: 1 << 12,
    RESPONSE_NOT_MODELLED: 1 << 13,
    BLR_DEGRADED: 1 << 14,
    TAU_BAND_PAST_BREAKEVEN: 1 << 16,
    "VARIANCE_EXCESS": 1 << 17,
    # raised by the acquisition layer, carried through so one column covers both
    "TIMING_FAULT": 1 << 7,
    "LJM_DUMMY_SEEN": 1 << 8,
    "DEVICE_BACKLOG": 1 << 9,
    "FRONTEND_INCOMPATIBLE": 1 << 10,
    "FRONTEND_HAS_OWN_COUNTER": 1 << 11,
}
UNKNOWN_FLAG_BIT = 1 << 31


def flags_to_bits(flags):
    """Pack flag names into the bitfield that goes in the data column.

    An unrecognised name sets a single catch-all bit rather than being dropped:
    losing the fact that *something* was flagged is worse than not knowing which.
    """
    bits = 0
    for flag in flags:
        bits |= FLAG_BITS.get(flag, UNKNOWN_FLAG_BIT)
    return bits


def bits_to_flags(bits):
    """Unpack a bitfield, for reading old data files back."""
    names = sorted(name for name, bit in FLAG_BITS.items() if bits & bit)
    if bits & UNKNOWN_FLAG_BIT:
        names.append("UNKNOWN_FLAG")
    return names


class DeadTimeError(Exception):
    """Raised for a correction that cannot be attempted at all."""


# --- the paralyzable inversion, without scipy -------------------------------

def solve_paralyzable_u(y, tol=1e-15, max_iter=200):
    """Solve u*exp(-u) = y for u in [0, 1], the principal branch.

    Equivalent to u = -W0(-y). On [0, 1] the left side is monotonically
    increasing from 0 to 1/e, so the root is bracketed and bisection cannot fail;
    Newton is used where it helps and the bracket catches it where it does not
    (the derivative exp(-u)*(1-u) vanishes at u = 1, i.e. exactly at the
    turnover, which is where an unguarded Newton would wander off).
    """
    if y < 0:
        msg = "y must be non-negative, got %r" % (y,)
        raise DeadTimeError(msg)
    if y == 0:
        return 0.0
    if y > INV_E:
        # past the turnover there is no solution on the principal branch
        msg = ("y = %.17g exceeds 1/e = %.17g: the measured rate is past the "
               "paralyzable turnover and does not determine a true rate"
               % (y, INV_E))
        raise DeadTimeError(msg)
    if y == INV_E:
        return 1.0

    lo, hi = 0.0, 1.0
    u = y  # u*exp(-u) ~ u for small u, so this is a good start at low loss
    for _ in range(max_iter):
        f = u * math.exp(-u) - y
        if f > 0:
            hi = u
        else:
            lo = u
        # Relative to hi, not to max(1.0, hi). An absolute floor would give only
        # tol/u relative precision, which at low loss is poor exactly where the
        # answer should be most nearly exact: u ~ 7e-6 got 1e-10 instead of 1e-15.
        if hi - lo <= tol * hi:
            break
        deriv = math.exp(-u) * (1.0 - u)
        if deriv > 0:
            step = f / deriv
            candidate = u - step
        else:
            candidate = None
        if candidate is None or not (lo < candidate < hi):
            candidate = 0.5 * (lo + hi)
        if candidate == u:
            break
        u = candidate
    return u


def n_type1(m, tau):
    """True rate for a non-paralyzable system."""
    x = m * tau
    if x >= 1.0:
        msg = "m*tau = %.6g >= 1 is unphysical for type I" % x
        raise DeadTimeError(msg)
    return m / (1.0 - x)


def n_type2(m, tau):
    """True rate for a paralyzable system, principal branch."""
    if tau <= 0:
        return m
    return solve_paralyzable_u(m * tau) / tau


def m_type1(n, tau):
    """Forward model, for tests and for round-tripping."""
    return n / (1.0 + n * tau)


def m_type2(n, tau):
    return n * math.exp(-n * tau)


def invert(m, tau, model):
    if model == "none" or tau <= 0:
        return m
    if model == "type1":
        return n_type1(m, tau)
    if model == "type2":
        return n_type2(m, tau)
    msg = "unknown dead-time model %r" % (model,)
    raise DeadTimeError(msg)


def turnover(tau):
    """Measured rate at which a paralyzable system peaks, 1/(e*tau)."""
    return INV_E / tau if tau > 0 else float("inf")


def fano_factor(m, tau):
    """Var(N)/E(N) of the raw counts, type I. Here to document why sigma_stat
    uses N_raw, and to be asserted in tests rather than trusted."""
    return (1.0 - m * tau) ** 2


# --- variance across gates --------------------------------------------------

VARIANCE_EXCESS = "VARIANCE_EXCESS"        # spread across gates beats prediction


def fano_diagnostic(counts, tau=None, model=None, z=None):
    """Compare the observed spread across gates against the Fano prediction.

    This is the diagnostic that averaging short gates buys for free. Dead time
    makes the raw counts sub-Poissonian with Fano factor (1 - m*tau)^2, so a
    measured F near the prediction is a real check that tau and the wiring are
    sane -- it is sensitive to the same things a rate measurement cannot see.

    It is deliberately **one-sided**. Excess variance means double counting,
    afterpulsing or a drifting source, and any of those inflate the spread; a
    deficit means essentially nothing, since nothing plausible makes counting
    quieter than Poisson-with-dead-time. So only F > prediction is reported, and
    even then as suggestive rather than conclusive.

    The threshold accounts for how badly a variance is estimated from few
    samples: the relative standard error of s^2 is about sqrt(2/(K-1)), which at
    K = 10 is 47 %. A fixed percentage threshold would therefore fire constantly
    on small averages. z is in units of that standard error.

    tau, model and z are accepted and ignored: the prediction needs the measured
    rate, which needs the gate length, so average_gates() fills fano_predicted in
    afterwards via fano_prediction(). They stay in the signature because callers
    naturally have them to hand.
    """
    k = len(counts)
    out = {
        "n_gates": k,
        "mean_counts": NAN,
        "variance_counts": NAN,
        "fano_measured": NAN,
        "fano_predicted": NAN,
        "excess_sigma": NAN,
        "flags": (),
    }
    if k < 2:
        # a variance needs at least two samples; one gate is not a spread
        return out

    mean = sum(counts) / float(k)
    out["mean_counts"] = mean
    if mean <= 0:
        return out

    var = sum((c - mean) ** 2 for c in counts) / float(k - 1)
    out["variance_counts"] = var
    measured = var / mean
    out["fano_measured"] = measured

    # The prediction is a function of the measured *rate*, which needs the gate
    # length -- so it is left to the caller, which has it. See average_gates().
    return out


def fano_prediction(m, tau, model):
    """The expected Fano factor, or NaN where the derivation does not apply."""
    if model == "type1" and tau > 0:
        return fano_factor(m, tau)
    return NAN


def average_gates(corrections, spec, z=3.0):
    """Combine several gates into one result, with the variance diagnostic.

    Long integrations are built this way rather than by lengthening the gate:
    the statistics are identical, LJM's host-side buffering stays out of the way,
    and the spread across gates becomes a free check on tau and the wiring.

    sigma_stat improves as 1/sqrt(total raw counts), because that is what it is.
    **sigma_sys does not improve at all** -- it is a scale error, fully
    correlated across gates, and averaging cannot reduce it. Getting that wrong
    would understate the error bar by sqrt(K).
    """
    usable = [c for c in corrections if c is not None]
    if not usable:
        msg = "no gates to average"
        raise DeadTimeError(msg)
    if len(usable) == 1:
        return usable[0], fano_diagnostic([usable[0].counts_raw],
                                          spec.get("tau_nom_s", 0.0),
                                          spec.get("deadtime_model", "none"), z)

    k = len(usable)
    total_counts = sum(c.counts_raw for c in usable)
    total_dt = sum(c.dt_s for c in usable)
    mean_m = total_counts / total_dt if total_dt > 0 else NAN

    ok = [c for c in usable if c.ok and not math.isnan(c.rate_corrected)]
    if ok:
        mean_n = sum(c.rate_corrected for c in ok) / len(ok)
        # relative systematic of a single gate, carried across unchanged
        rel_sys = [c.sigma_sys / c.rate_corrected for c in ok
                   if c.rate_corrected > 0 and not math.isnan(c.sigma_sys)]
        sigma_sys = (sum(rel_sys) / len(rel_sys)) * mean_n if rel_sys else NAN
        sigma_stat = mean_n / math.sqrt(total_counts) if total_counts > 0 else NAN
        factor = mean_n / mean_m if mean_m > 0 else 1.0
    else:
        mean_n, sigma_sys, sigma_stat, factor = NAN, NAN, NAN, NAN

    tau = spec.get("tau_nom_s", 0.0) or 0.0
    model = spec.get("deadtime_model", "none")

    counts = [c.counts_raw for c in usable]
    diag = fano_diagnostic(counts, tau, model, z)
    diag["fano_predicted"] = fano_prediction(mean_m, tau, model)
    if (not math.isnan(diag["fano_measured"])
            and not math.isnan(diag["fano_predicted"])
            and diag["fano_predicted"] > 0):
        # relative standard error of a variance estimated from k samples
        rel_se = math.sqrt(2.0 / (k - 1))
        excess = (diag["fano_measured"] - diag["fano_predicted"]) / diag["fano_predicted"]
        diag["excess_sigma"] = excess / rel_se
        if diag["excess_sigma"] > z:
            diag["flags"] = (VARIANCE_EXCESS,)

    flags = set()
    for c in usable:
        flags.update(c.flags)
    flags.update(diag["flags"])

    last = usable[-1]
    combined = Correction(
        int(total_counts), total_dt, mean_m, tau, factor, mean_n,
        sigma_stat, sigma_sys, last.m_tau_max, last.loss_expected,
        last.counter_abs, last.core_timer_abs, tuple(sorted(flags)),
        any(c.ok for c in usable), last.loss, model,
    )
    return combined, diag


# --- per-gate result --------------------------------------------------------

NAN = float("nan")


class Correction:
    """One gate's corrected result, carrying the raw inputs it came from.

    Always returned, even when the correction is refused: the raw count and
    measured rate must still reach the data file, or the gate is simply lost.
    When ok is False, rate_corrected and its uncertainties are NaN and flags say
    why.
    """

    COLUMNS = (
        "counts_raw", "dt_s", "rate_measured", "tau_used_s", "correction_factor",
        "rate_corrected", "sigma_stat", "sigma_sys", "m_tau_max", "loss_expected",
        "counter_abs", "core_timer_abs", "flags",
    )
    UNITS = {
        "counts_raw": "", "dt_s": "s", "rate_measured": "1/s", "tau_used_s": "s",
        "correction_factor": "", "rate_corrected": "1/s", "sigma_stat": "1/s",
        "sigma_sys": "1/s", "m_tau_max": "", "loss_expected": "",
        "counter_abs": "", "core_timer_abs": "", "flags": "",
    }

    __slots__ = COLUMNS + ("ok", "loss", "model")

    def __init__(self, counts_raw, dt_s, rate_measured, tau_used_s,
                 correction_factor, rate_corrected, sigma_stat, sigma_sys,
                 m_tau_max, loss_expected, counter_abs, core_timer_abs,
                 flags, ok, loss, model):
        self.counts_raw = counts_raw
        self.dt_s = dt_s
        self.rate_measured = rate_measured
        self.tau_used_s = tau_used_s
        self.correction_factor = correction_factor
        self.rate_corrected = rate_corrected
        self.sigma_stat = sigma_stat
        self.sigma_sys = sigma_sys
        # distance to the paralyzable cliff, as a plain number: 1/e is the
        # turnover. Recorded for every channel so a reader need not know which
        # model was in force to see how hard the correction was working.
        self.m_tau_max = m_tau_max
        # The fraction by which the RAW measured rate is expected to be low, from
        # m and tau_nom. Advisory, and reported whether or not the correction was
        # applied. It is the vehicle for reporting a known one-sided bias when the
        # correction is withheld: unlike the correction, it cannot blow up.
        self.loss_expected = loss_expected
        # absolute cumulative values at the gate's closing scan, carried through
        # from the acquisition layer. Differences alone cannot distinguish a
        # 32-bit wrap from a gap in the stream; these can, offline.
        self.counter_abs = counter_abs
        self.core_timer_abs = core_timer_abs
        self.flags = flags
        self.ok = ok
        self.loss = loss
        self.model = model

    def as_row(self):
        """The nine documented columns, flags joined for a single text cell."""
        row = []
        for name in self.COLUMNS:
            value = getattr(self, name)
            row.append("|".join(value) if name == "flags" else value)
        return row

    def as_dict(self):
        d = {name: getattr(self, name) for name in self.COLUMNS}
        d["flags"] = list(self.flags)
        d.update(ok=self.ok, loss=self.loss, model=self.model)
        return d

    def __repr__(self):
        return ("Correction(N=%d, dt=%.6gs, m=%.6g, n=%.6g, sys=%.3g, stat=%.3g, %s)"
                % (self.counts_raw, self.dt_s, self.rate_measured, self.rate_corrected,
                   self.sigma_sys, self.sigma_stat, "|".join(self.flags) or "-"))


def _refused(counts_raw, dt_s, m, tau, flags, loss, model, m_tau_max,
             loss_expected=NAN, counter_abs=NAN, core_timer_abs=NAN):
    return Correction(counts_raw, dt_s, m, tau, NAN, NAN, NAN, NAN,
                      m_tau_max, loss_expected, counter_abs, core_timer_abs,
                      tuple(flags), False, loss, model)


def correct(counts_raw, dt_s, spec, extra_flags=(), counter_abs=NAN,
            core_timer_abs=NAN):
    """Correct one gate.

    spec is a resolved channel dict from channels.resolve(): it supplies
    deadtime_model, tau_min/nom/max_s, warn_loss, max_loss, max_rate_cps and any
    config_flags.

    The tau band is propagated as sigma_sys using the exact inversions at
    tau_min and tau_max, not the linearised n*dtau.
    """
    if dt_s <= 0:
        msg = "gate length must be positive, got %r" % (dt_s,)
        raise DeadTimeError(msg)
    if counts_raw < 0:
        msg = "counts must be non-negative, got %r" % (counts_raw,)
        raise DeadTimeError(msg)

    model = spec.get("deadtime_model", "none")
    tau = spec.get("tau_nom_s", 0.0) or 0.0
    tau_lo = spec.get("tau_min_s", tau) or tau
    tau_hi = spec.get("tau_max_s", tau) or tau

    m = counts_raw / dt_s
    flags = list(spec.get("config_flags", ())) + list(extra_flags)

    # How close this gate sits to the paralyzable cliff, recorded as a number for
    # every channel: 1/e is the turnover. A reader then need not know which model
    # was in force to see how hard the correction was working.
    m_tau_max = m * tau_hi

    # First-order expected shortfall of the raw rate: n*tau, less the pile-up
    # gain that partly masks it. Computed even when the model is "none", because
    # that is exactly when it is the only thing telling you the raw rate is low.
    gain_coeff = spec.get("pileup_gain_coeff") or 0.0
    loss_expected = m * tau * (1.0 - gain_coeff) if tau > 0 else 0.0

    if model == "none" or tau <= 0:
        stat = m / math.sqrt(counts_raw) if counts_raw > 0 else NAN
        return Correction(int(counts_raw), dt_s, m, tau, 1.0, m, stat, 0.0,
                          m_tau_max, loss_expected, counter_abs, core_timer_abs,
                          tuple(flags), True, 0.0, "none")

    # --- refuse before inverting, where the inversion is not trustworthy ---

    if model == "type1" and m * tau_hi >= 1.0:
        # not merely inaccurate: tau or the wiring is wrong
        flags.append(TAU_INCONSISTENT)
        return _refused(int(counts_raw), dt_s, m, tau, flags, NAN, model, m_tau_max,
                        loss_expected, counter_abs, core_timer_abs)

    if model == "type2" and m * tau_hi >= INV_E:
        # past the turnover m is double-valued, and the driver would otherwise
        # report the lower true rate while the light was getting brighter
        flags.append(AMBIGUOUS)
        return _refused(int(counts_raw), dt_s, m, tau, flags, NAN, model, m_tau_max,
                        loss_expected, counter_abs, core_timer_abs)

    # --- invert ---

    n = invert(m, tau, model)
    n_lo = invert(m, tau_lo, model)
    n_hi = invert(m, tau_hi, model)

    # exact band, and ordered defensively: for type II the mapping from tau to n
    # is monotonic but the band is asymmetric, so do not assume which end is which
    sigma_sys = 0.5 * abs(n_hi - n_lo)

    loss = 1.0 - m / n if n > 0 else 0.0
    correction_factor = n / m if m > 0 else 1.0
    sigma_stat = n / math.sqrt(counts_raw) if counts_raw > 0 else NAN

    if loss > spec.get("warn_loss", 0.05):
        flags.append(LOSS_HIGH)
    if loss > spec.get("max_loss", 0.20):
        # still reported, but marked unreliable
        flags.append(LOSS_OUT_OF_RANGE)
    cap = spec.get("max_rate_cps")
    if cap and n > cap:
        flags.append(RATE_ABOVE_CAP)

    # Soft warning, armed only for a model that actually turns over. Type I is
    # monotonic and bounded by 1/tau, so arming it there would be pure
    # false-positive generation -- which is the mistake this replaced.
    if model == "type2" and m_tau_max >= NEAR_TURNOVER_FRACTION:
        flags.append(NEAR_TURNOVER)

    # Systematics the dead-time model cannot represent at all. On the 590A chain
    # there is a pile-up *gain* term -- sub-threshold photoelectrons summing over
    # the LLD -- of opposite sign to the loss and the same order in n*tau. It is
    # not a small correction to a correction: it means the functional form is
    # wrong, so no single tau is right at two rates, and a nominal-tau correction
    # over-corrects. Reporting only the tau band here would claim an accuracy the
    # chain does not have, so the term goes into sigma_sys in quadrature.
    if gain_coeff:
        gain_abs = gain_coeff * m * tau * n
        sigma_sys = math.hypot(sigma_sys, gain_abs)

    # Above the honest ceiling the correction removes only about a third of the
    # error, so say so per gate rather than in a document nobody re-reads.
    recommended = spec.get("recommended_max_rate_cps")
    if recommended and n > recommended:
        flags.append(RESPONSE_NOT_MODELLED)

    # Baseline-restorer duty: past ~0.3 the shaped pulses leave too little
    # baseline between them, the effective threshold moves with rate, and the
    # detection efficiency itself becomes rate-dependent. Not correctable.
    footprint = spec.get("shaped_footprint_s")
    # >= not >, because 100 kcps lands on exactly 0.30 duty and Communique 6
    # already calls that "losing control"
    if footprint and n * footprint >= (spec.get("blr_duty_warn") or 0.30):
        flags.append(BLR_DEGRADED)

    return Correction(int(counts_raw), dt_s, m, tau, correction_factor, n,
                      sigma_stat, sigma_sys, m_tau_max, loss_expected,
                      counter_abs, core_timer_abs, tuple(flags), True, loss, model)
