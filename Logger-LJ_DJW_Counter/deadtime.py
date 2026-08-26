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
SATURATED = "SATURATED"                    # sweep-level: m fell as drive rose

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
    # raised by the acquisition layer, carried through so one column covers both
    "TIMING_FAULT": 1 << 7,
    "LJM_DUMMY_SEEN": 1 << 8,
    "DEVICE_BACKLOG": 1 << 9,
    "FRONTEND_INCOMPATIBLE": 1 << 10,
    "FRONTEND_HAS_OWN_COUNTER": 1 << 11,
}
UNKNOWN_FLAG_BIT = 1 << 15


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


# --- per-gate result --------------------------------------------------------

class Correction:
    """One gate's corrected result, carrying the raw inputs it came from.

    Always returned, even when the correction is refused: the raw count and
    measured rate must still reach the data file, or the gate is simply lost.
    When ok is False, rate_corrected and its uncertainties are NaN and flags say
    why.
    """

    COLUMNS = (
        "counts_raw", "dt_s", "rate_measured", "tau_used_s", "correction_factor",
        "rate_corrected", "sigma_stat", "sigma_sys", "flags",
    )
    UNITS = {
        "counts_raw": "", "dt_s": "s", "rate_measured": "1/s", "tau_used_s": "s",
        "correction_factor": "", "rate_corrected": "1/s", "sigma_stat": "1/s",
        "sigma_sys": "1/s", "flags": "",
    }

    __slots__ = COLUMNS + ("ok", "loss", "model")

    def __init__(self, counts_raw, dt_s, rate_measured, tau_used_s,
                 correction_factor, rate_corrected, sigma_stat, sigma_sys,
                 flags, ok, loss, model):
        self.counts_raw = counts_raw
        self.dt_s = dt_s
        self.rate_measured = rate_measured
        self.tau_used_s = tau_used_s
        self.correction_factor = correction_factor
        self.rate_corrected = rate_corrected
        self.sigma_stat = sigma_stat
        self.sigma_sys = sigma_sys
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


NAN = float("nan")


def _refused(counts_raw, dt_s, m, tau, flags, loss, model):
    return Correction(counts_raw, dt_s, m, tau, NAN, NAN, NAN, NAN,
                      tuple(flags), False, loss, model)


def correct(counts_raw, dt_s, spec, extra_flags=()):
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

    if model == "none" or tau <= 0:
        stat = m / math.sqrt(counts_raw) if counts_raw > 0 else NAN
        return Correction(int(counts_raw), dt_s, m, 0.0, 1.0, m, stat, 0.0,
                          tuple(flags), True, 0.0, "none")

    # --- refuse before inverting, where the inversion is not trustworthy ---

    if model == "type1" and m * tau_hi >= 1.0:
        # not merely inaccurate: tau or the wiring is wrong
        flags.append(TAU_INCONSISTENT)
        return _refused(int(counts_raw), dt_s, m, tau, flags, NAN, model)

    if model == "type2" and m * tau_hi >= INV_E:
        # past the turnover m is double-valued, and the driver would otherwise
        # report the lower true rate while the light was getting brighter
        flags.append(AMBIGUOUS)
        return _refused(int(counts_raw), dt_s, m, tau, flags, NAN, model)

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

    return Correction(int(counts_raw), dt_s, m, tau, correction_factor, n,
                      sigma_stat, sigma_sys, tuple(flags), True, loss, model)


# --- sweep-level guard ------------------------------------------------------

def check_monotonic(drive_values, measured_rates, tolerance=0.0):
    """Find points where the measured rate fell as the drive rose.

    On a paralyzable channel this is the failure most likely to produce
    plausible-looking but wrong data: past the turnover the measured rate
    decreases with increasing light, and every individual gate looks fine.
    Per-gate guards cannot see it, because it is only visible across a sweep.

    drive_values is whatever is being increased -- excitation power, lamp
    current, inverse attenuation. Returns the indices where the rate dropped by
    more than tolerance (a fraction) relative to the previous point.
    """
    if len(drive_values) != len(measured_rates):
        msg = ("drive and rate series differ in length: %d vs %d"
               % (len(drive_values), len(measured_rates)))
        raise DeadTimeError(msg)

    order = sorted(range(len(drive_values)), key=lambda i: drive_values[i])
    offenders = []
    for prev, cur in zip(order, order[1:]):
        r_prev, r_cur = measured_rates[prev], measured_rates[cur]
        if r_prev <= 0:
            continue
        if (r_prev - r_cur) / r_prev > tolerance:
            offenders.append(cur)
    return offenders


def flag_saturation(corrections, drive_values, tolerance=0.0):
    """Append SATURATED to every gate at or beyond a non-monotonic point.

    Beyond the first drop the whole tail is suspect, not just the one point:
    if the sweep has gone past the turnover it stays past it.
    """
    rates = [c.rate_measured for c in corrections]
    offenders = check_monotonic(drive_values, rates, tolerance)
    if not offenders:
        return []
    order = sorted(range(len(drive_values)), key=lambda i: drive_values[i])
    first = min(order.index(i) for i in offenders)
    affected = order[first:]
    for i in affected:
        c = corrections[i]
        if SATURATED not in c.flags:
            c.flags = tuple(list(c.flags) + [SATURATED])
    return sorted(affected)
