"""Checks for the dead-time correction layer.

The paralyzable inversion is checked two ways: by round-tripping the forward
model, which needs nothing, and against scipy's lambertw where scipy happens to
be importable. The round trip is the real test -- scipy is a convenience, and the
driver deliberately does not depend on it.

The budget numbers are asserted against docs/CLAUDE_CODE_CHANNELS.md, so a drift
between code and document surfaces here.

    python tests/test_deadtime.py
"""
import math
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
sys.path.insert(0, DRIVER_PATH)

import channels as ch  # noqa: E402
import deadtime as dt  # noqa: E402

failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def close(a, b, rel=1e-9):
    return abs(a - b) <= rel * max(1.0, abs(a), abs(b))


A = ch.resolve("A_H8259")
B = ch.resolve("B_R7154_590A", shaping_us=0.5)

print("[1] the paralyzable inversion round-trips its own forward model")
worst = 0.0
for tau in (67e-9, 1.1e-6, 2.2e-6):
    for n in (1e2, 1e3, 1e4, 3e4, 1e5, 2e5, 3e5):
        m = dt.m_type2(n, tau)
        if m * tau >= dt.INV_E:
            continue
        back = dt.n_type2(m, tau)
        worst = max(worst, abs(back - n) / n)
check("round trip exact to 1e-12 across three taus", worst < 1e-12, worst)

# the hard end: u -> 1 is the turnover, where the derivative vanishes and an
# unguarded Newton wanders off
check("u(0) = 0", dt.solve_paralyzable_u(0.0) == 0.0)
check("u(1/e) = 1", close(dt.solve_paralyzable_u(dt.INV_E), 1.0))
check("u just below 1/e stays below 1",
      0.98 < dt.solve_paralyzable_u(dt.INV_E * (1 - 1e-9)) < 1.0,
      dt.solve_paralyzable_u(dt.INV_E * (1 - 1e-9)))
for y in (1e-12, 1e-6, 0.01, 0.1, 0.2, 0.3, 0.36, 0.3678):
    u = dt.solve_paralyzable_u(y)
    check("u*exp(-u) == y at y=%g" % y, close(u * math.exp(-u), y, 1e-12),
          u * math.exp(-u) - y)
try:
    dt.solve_paralyzable_u(0.4)          # past 1/e
    check("y beyond 1/e refused", False, "no exception")
except dt.DeadTimeError as exc:
    check("y beyond 1/e refused", "turnover" in str(exc))
try:
    dt.solve_paralyzable_u(-0.1)
    check("negative y refused", False, "no exception")
except dt.DeadTimeError:
    check("negative y refused", True)

print("\n[2] cross-check against scipy, if it is importable")
try:
    from scipy.special import lambertw
    worst = 0.0
    for y in (1e-9, 1e-4, 0.01, 0.05, 0.1, 0.2, 0.3, 0.35, 0.36787):
        mine = dt.solve_paralyzable_u(y)
        theirs = float(-lambertw(-y, 0).real)
        worst = max(worst, abs(mine - theirs) / max(1e-300, abs(theirs)))
    check("agrees with scipy.lambertw to 1e-10", worst < 1e-10, worst)
except Exception as exc:  # noqa: BLE001
    print("  SKIP  scipy unavailable or broken here (%s: %s)"
          % (type(exc).__name__, str(exc)[:60]))
    print("        the round-trip test above is the one that matters")

print("\n[3] type I inversion and its guard")
check("no dead time is a no-op", close(dt.n_type1(1e5, 0.0), 1e5))
check("round-trips the forward model",
      close(dt.n_type1(dt.m_type1(3e5, 67e-9), 67e-9), 3e5))
try:
    dt.n_type1(2e7, 67e-9)               # m*tau > 1
    check("m*tau >= 1 refused", False, "no exception")
except dt.DeadTimeError as exc:
    check("m*tau >= 1 refused", "unphysical" in str(exc))

print("\n[4] channel A budget, against Communique 4 section 2.3")
# n, m, loss, C from the document
for n, m_doc, loss_doc, c_doc in ((1e4, 9993, 0.07, 1.0007),
                                  (3e4, 29940, 0.20, 1.0020),
                                  (1e5, 99334, 0.67, 1.0067),
                                  (1e6, 937207, 6.28, 1.0670)):
    m = dt.m_type1(n, A["tau_nom_s"])
    gate = 0.1
    res = dt.correct(round(m * gate), gate, A)
    check("A n=%.0e: m within a count of %d" % (n, m_doc), abs(res.rate_measured - m_doc) < 10,
          res.rate_measured)
    check("A n=%.0e: loss %.2f %%" % (n, loss_doc), abs(res.loss * 100 - loss_doc) < 0.02,
          res.loss * 100)
    check("A n=%.0e: C = %.4f" % (n, c_doc), abs(res.correction_factor - c_doc) < 5e-4,
          res.correction_factor)
    check("A n=%.0e: recovers the true rate" % n, abs(res.rate_corrected - n) / n < 2e-3,
          res.rate_corrected)

print("\n[5] channel B budget, against Communique 4 section 3.2")
for n, m_doc, loss_doc, c_doc in ((1e3, 998.9, 0.11, 1.0011),
                                  (1e4, 9890.6, 1.09, 1.0111),
                                  (3e4, 29026, 3.25, 1.0336),
                                  (1e5, 89583, 10.42, 1.1163)):
    m = dt.m_type2(n, B["tau_nom_s"])
    gate = 1.0
    res = dt.correct(round(m * gate), gate, B)
    check("B n=%.0e: m within a count of %.1f" % (n, m_doc),
          abs(res.rate_measured - m_doc) < 1.0, res.rate_measured)
    check("B n=%.0e: loss %.2f %%" % (n, loss_doc), abs(res.loss * 100 - loss_doc) < 0.02,
          res.loss * 100)
    check("B n=%.0e: C = %.4f" % (n, c_doc), abs(res.correction_factor - c_doc) < 5e-4,
          res.correction_factor)
    check("B n=%.0e: recovers the true rate" % n, abs(res.rate_corrected - n) / n < 1e-3,
          res.rate_corrected)

print("\n[6] sigma_sys is the exact band, and for type II exceeds n*dtau")
# type I: the linear identity is exact, so the two agree
n = 1e5
m = dt.m_type1(n, A["tau_nom_s"])
res = dt.correct(round(m * 0.1), 0.1, A)
# sigma_sys is absolute, in 1/s. dn = n^2 * dtau, so the absolute linear form is
# n**2 * dtau -- and n * dtau is the *relative* version of the same statement.
lin = n ** 2 * ch.delta_tau(A)
check("A: exact band matches the linear form", abs(res.sigma_sys - lin) / lin < 0.01,
      (res.sigma_sys, lin))
check("A: 0.125 %% of the rate at 100 kcps",
      abs(res.sigma_sys / res.rate_corrected * 100 - 0.125) < 0.005,
      res.sigma_sys / res.rate_corrected * 100)

# type II: dn/dtau = n^2/(1-n*tau), so the linear form understates. The document
# tabulates 7.00 % at 100 kcps where the true band is ~9.4 %.
n = 1e5
m = dt.m_type2(n, B["tau_nom_s"])
res = dt.correct(round(m * 1.0), 1.0, B)
rel = res.sigma_sys / res.rate_corrected * 100
lin_rel = n * ch.delta_tau(B) * 100          # the relative linear form, n*dtau
check("B: linear form would say 7.0 %%", abs(lin_rel - 7.0) < 0.01, lin_rel)
check("B: exact band is ~9.4 %%, larger", 9.0 < rel < 9.8, rel)
check("B: exact band exceeds the tabulated linear value", rel > lin_rel, (rel, lin_rel))
# at B's actual ceiling the two nearly agree, which is why the ceiling stands
m14 = dt.m_type2(14286, B["tau_nom_s"])
res14 = dt.correct(round(m14 * 1.0), 1.0, B)
rel14 = res14.sigma_sys / res14.rate_corrected * 100
check("B: at the 14 kcps ceiling the band is ~1 %%", 0.95 < rel14 < 1.05, rel14)

print("\n[7] sigma_stat uses the raw counts")
res = dt.correct(10000, 0.1, A)
check("sigma_stat = n/sqrt(N_raw)",
      close(res.sigma_stat, res.rate_corrected / math.sqrt(10000)), res.sigma_stat)
# using corrected counts would understate by sqrt(1-m*tau)
n_corr = res.rate_corrected * res.dt_s
wrong = res.rate_corrected / math.sqrt(n_corr)
check("and that is larger than the sqrt(N_corrected) version", res.sigma_stat > wrong,
      (res.sigma_stat, wrong))
check("Fano factor is (1-m*tau)^2",
      close(dt.fano_factor(1e5, 67e-9), (1 - 1e5 * 67e-9) ** 2))
check("zero counts give NaN, not a divide-by-zero",
      math.isnan(dt.correct(0, 0.1, A).sigma_stat))

print("\n[8] loss flags")
soft = dict(A, warn_loss=0.05, max_loss=0.20)
m = dt.m_type1(1e6, A["tau_nom_s"])       # 6.3 % loss
res = dt.correct(round(m * 0.1), 0.1, soft)
check("6 %% loss raises LOSS_HIGH", dt.LOSS_HIGH in res.flags, res.flags)
check("but not LOSS_OUT_OF_RANGE", dt.LOSS_OUT_OF_RANGE not in res.flags, res.flags)
m = dt.m_type1(4e6, A["tau_nom_s"])       # ~21 % loss
res = dt.correct(round(m * 0.1), 0.1, soft)
check("21 %% loss raises both", dt.LOSS_HIGH in res.flags and
      dt.LOSS_OUT_OF_RANGE in res.flags, res.flags)
check("and is still reported, marked unreliable", res.ok and res.rate_corrected > 0,
      res.rate_corrected)
res = dt.correct(round(dt.m_type1(1e4, A["tau_nom_s"]) * 0.1), 0.1, soft)
check("a clean gate carries no loss flags", res.flags == (), res.flags)

print("\n[9] the two refusals")
# type I with m*tau_max >= 1: tau or the wiring is wrong
res = dt.correct(int(1.0 / A["tau_max_s"] * 0.1) + 1000, 0.1, A)
check("type I past m*tau=1 refuses", not res.ok, res.ok)
check("and says TAU_INCONSISTENT", dt.TAU_INCONSISTENT in res.flags, res.flags)
check("raw columns survive a refusal", res.counts_raw > 0 and res.rate_measured > 0,
      (res.counts_raw, res.rate_measured))
check("corrected value is NaN, not zero or stale",
      math.isnan(res.rate_corrected) and math.isnan(res.sigma_sys),
      (res.rate_corrected, res.sigma_sys))

# type II past the turnover: m is double-valued
turn = dt.turnover(B["tau_max_s"])
check("worst-case turnover is 167 kcps", abs(turn - 167218) < 10, turn)
res = dt.correct(round(turn * 1.05), 1.0, B)
check("type II past the turnover refuses", not res.ok, res.ok)
check("and says AMBIGUOUS", dt.AMBIGUOUS in res.flags, res.flags)
# the guard uses tau_max, so it trips before tau_nom's own turnover
below_nom_turn = dt.turnover(B["tau_nom_s"]) * 0.9
res = dt.correct(round(below_nom_turn), 1.0, B)
check("the guard uses tau_max, tripping conservatively",
      dt.AMBIGUOUS in res.flags, res.flags)

print("\n[10] the channel rate cap")
res = dt.correct(round(dt.m_type1(1.5e6, A["tau_nom_s"]) * 0.1), 0.1, A)
check("above A's 1 Mcps cap raises RATE_ABOVE_CAP", dt.RATE_ABOVE_CAP in res.flags,
      res.flags)
res = dt.correct(round(dt.m_type1(5e5, A["tau_nom_s"]) * 0.1), 0.1, A)
check("below the cap does not", dt.RATE_ABOVE_CAP not in res.flags, res.flags)

print("\n[11] model 'none' passes through untouched")
plain = dict(A, deadtime_model="none")
res = dt.correct(12345, 0.1, plain)
check("rate unchanged", close(res.rate_corrected, 123450.0), res.rate_corrected)
check("correction factor is exactly 1", res.correction_factor == 1.0)
check("no systematic claimed", res.sigma_sys == 0.0)
check("still reports ok", res.ok)
zero_tau = dict(A, tau_nom_s=0.0)
check("zero tau behaves the same",
      close(dt.correct(12345, 0.1, zero_tau).rate_corrected, 123450.0))

print("\n[12] the nine documented columns")
res = dt.correct(10000, 0.1, A)
check("nine columns", len(dt.Correction.COLUMNS) == 9, len(dt.Correction.COLUMNS))
check("named as the brief specifies",
      dt.Correction.COLUMNS == ("counts_raw", "dt_s", "rate_measured", "tau_used_s",
                                "correction_factor", "rate_corrected", "sigma_stat",
                                "sigma_sys", "flags"), dt.Correction.COLUMNS)
check("every column has a unit", all(c in dt.Correction.UNITS for c in dt.Correction.COLUMNS))
row = res.as_row()
check("as_row gives nine values", len(row) == 9, len(row))
check("flags render as a single cell", isinstance(row[-1], str), type(row[-1]))
check("counts_raw is an int", isinstance(res.counts_raw, int), type(res.counts_raw))
check("tau_used is recorded", res.tau_used_s == A["tau_nom_s"], res.tau_used_s)
d = res.as_dict()
check("as_dict round-trips the columns", all(c in d for c in dt.Correction.COLUMNS))
check("repr is informative", "N=10000" in repr(res), repr(res))

print("\n[13] bad inputs are refused, not absorbed")
for bad in ((10000, 0.0), (10000, -1.0)):
    try:
        dt.correct(*bad, spec=A)
        check("rejects dt=%r" % bad[1], False, "no exception")
    except dt.DeadTimeError:
        check("rejects dt=%r" % bad[1], True)
try:
    dt.correct(-5, 0.1, A)
    check("rejects negative counts", False, "no exception")
except dt.DeadTimeError:
    check("rejects negative counts", True)
try:
    dt.invert(1e5, 1e-9, "type3")
    check("rejects an unknown model", False, "no exception")
except dt.DeadTimeError:
    check("rejects an unknown model", True)

print("\n[14] config flags propagate to every gate")
prov = dict(A, config_flags=("PROVISIONAL_TAU",))
res = dt.correct(10000, 0.1, prov)
check("PROVISIONAL_TAU reaches the gate", dt.PROVISIONAL_TAU in res.flags, res.flags)
res = dt.correct(10000, 0.1, A, extra_flags=("TIMING_FAULT",))
check("stream-level flags merge in", "TIMING_FAULT" in res.flags, res.flags)

print("\n[15] sweep-level saturation, which no single gate can see")
# a paralyzable channel past the turnover: rate falls as the light rises, and
# every individual gate looks perfectly healthy
drive = [1.0, 2.0, 3.0, 4.0, 5.0]
rising = [1e3, 2e3, 3e3, 4e3, 5e3]
check("a monotonic sweep is clean", dt.check_monotonic(drive, rising) == [],
      dt.check_monotonic(drive, rising))
turning = [1e3, 2e3, 3e3, 2.5e3, 1.8e3]
check("the turnover is located", dt.check_monotonic(drive, turning) == [3, 4],
      dt.check_monotonic(drive, turning))
check("tolerance absorbs noise",
      dt.check_monotonic(drive, [1e3, 2e3, 3e3, 2.99e3, 3.1e3], tolerance=0.02) == [],
      dt.check_monotonic(drive, [1e3, 2e3, 3e3, 2.99e3, 3.1e3], tolerance=0.02))
# out-of-order drive values must be sorted first, not taken as given
check("sorts by drive before comparing",
      dt.check_monotonic([3.0, 1.0, 2.0], [3e3, 1e3, 2e3]) == [],
      dt.check_monotonic([3.0, 1.0, 2.0], [3e3, 1e3, 2e3]))
try:
    dt.check_monotonic([1.0, 2.0], [1e3])
    check("mismatched series refused", False, "no exception")
except dt.DeadTimeError:
    check("mismatched series refused", True)

corrections = [dt.correct(round(r * 1.0), 1.0, B) for r in turning]
affected = dt.flag_saturation(corrections, drive)
check("everything from the first drop is flagged", affected == [3, 4], affected)
check("SATURATED lands on the tail", dt.SATURATED in corrections[3].flags,
      corrections[3].flags)
check("and not on the healthy head", dt.SATURATED not in corrections[1].flags,
      corrections[1].flags)
clean = [dt.correct(round(r * 1.0), 1.0, B) for r in rising]
check("a clean sweep flags nothing", dt.flag_saturation(clean, drive) == [])

print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
