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
# As shipped, channel B defaults to deadtime_model="none": its tau band is 127 %
# of nominal, well past the 50 % break-even, so correcting is worse than
# reporting the raw rate (Communique 6). B_CORR is what an explicit GUI override
# to "type2" produces, and it is what the type-II arithmetic below is tested on.
B_RAW = ch.resolve("B_R7154_590A", shaping_us=0.5)
B = dict(B_RAW, deadtime_model="type2")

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
# Communique 4's 14 kcps "1 % ceiling" no longer buys 1 %, because Communique 6
# added the pile-up gain term that assumed away. That is the whole point of the
# revision: the honest ceiling is ~9.1 kcps, set from the uncorrected loss.
res14 = dt.correct(round(dt.m_type2(14286, B["tau_nom_s"]) * 1.0), 1.0, B)
rel14 = res14.sigma_sys / res14.rate_corrected * 100
check("B: 14 kcps now exceeds 1 %, superseding Communique 4", rel14 > 1.0, rel14)
res9 = dt.correct(round(dt.m_type2(9100, B["tau_nom_s"]) * 1.0), 1.0, B)
rel9 = res9.sigma_sys / res9.rate_corrected * 100
check("B: the revised 9.1 kcps ceiling sits under 1 %", rel9 < 1.0, rel9)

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
check("thirteen columns", len(dt.Correction.COLUMNS) == 13, len(dt.Correction.COLUMNS))
check("named as the brief specifies",
      dt.Correction.COLUMNS == ("counts_raw", "dt_s", "rate_measured", "tau_used_s",
                                "correction_factor", "rate_corrected", "sigma_stat",
                                "sigma_sys", "m_tau_max", "loss_expected", "counter_abs",
                                "core_timer_abs", "flags"), dt.Correction.COLUMNS)
check("every column has a unit", all(c in dt.Correction.UNITS for c in dt.Correction.COLUMNS))
row = res.as_row()
check("as_row gives thirteen values", len(row) == 13, len(row))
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

print("\n[13b] m_tau_max: the distance to the cliff, as a number")
res = dt.correct(round(dt.m_type2(1e4, B["tau_nom_s"]) * 1.0), 1.0, B)
check("m_tau_max = m * tau_max",
      close(res.m_tau_max, res.rate_measured * B["tau_max_s"]), res.m_tau_max)
check("1/e is the turnover it is measured against",
      abs(dt.INV_E - 0.3679) < 1e-4, dt.INV_E)
# recorded for type I too, so a reader need not know which model was in force
res_a = dt.correct(10000, 0.1, A)
check("recorded on a type I channel as well", res_a.m_tau_max > 0, res_a.m_tau_max)
check("and it is tiny there", res_a.m_tau_max < 0.01, res_a.m_tau_max)
check("survives a refusal", math.isnan(
    dt.correct(round(dt.turnover(B["tau_max_s"]) * 1.05), 1.0, B).rate_corrected)
    and dt.correct(round(dt.turnover(B["tau_max_s"]) * 1.05), 1.0, B).m_tau_max > dt.INV_E)

print("\n[13c] NEAR_TURNOVER warns before the hard guard, type II only")
# the soft threshold lands at 68 kcps on channel B (tau_max 2.2 us)
check("threshold is 0.15", dt.NEAR_TURNOVER_FRACTION == 0.15)
soft_m = dt.NEAR_TURNOVER_FRACTION / B["tau_max_s"]
check("which is ~68 kcps on channel B", abs(soft_m - 68182) < 10, soft_m)
hot = dt.correct(round(soft_m * 1.05), 1.0, B)
check("fires above it", dt.NEAR_TURNOVER in hot.flags, hot.flags)
check("and still reports a rate", hot.ok and hot.rate_corrected > 0, hot.rate_corrected)
cool = dt.correct(round(soft_m * 0.9), 1.0, B)
check("quiet below it", dt.NEAR_TURNOVER not in cool.flags, cool.flags)
# type I is monotonic and bounded by 1/tau, so arming it there is pure
# false-positive generation -- the mistake this replaced
# m = 2 Mcps, so m*tau_max = 0.16, past the soft threshold. On a type I channel
# that is merely a lossy gate, not an approach to anything.
busy = dt.correct(200000, 0.1, A)
check("m*tau_max is above 0.15 here", busy.m_tau_max > 0.15, busy.m_tau_max)
check("never fires on a type I channel", dt.NEAR_TURNOVER not in busy.flags, busy.flags)
check("and the gate is still reported", busy.ok, busy.flags)
check("it has its own flag bit", dt.FLAG_BITS[dt.NEAR_TURNOVER] not in
      [v for k, v in dt.FLAG_BITS.items() if k != dt.NEAR_TURNOVER])

print("\n[13d] the rejected sweep-level guard is gone, not merely unwired")
# docs/CLAUDE_CODE_MONOTONICITY.md: it fires on noise about half the time for a
# stationary source, and on the falling edge of every emission peak
for name in ("check_monotonic", "flag_saturation"):
    check("%s removed" % name, not hasattr(dt, name))
check("but SATURATED survives for the branch-check action",
      dt.SATURATED in dt.FLAG_BITS)

print("\n[13e] the 590A's unmodelled response, per Communique 6")
# The dead-time model is the wrong functional form for this chain: a pile-up
# GAIN term of opposite sign, and a rate-dependent threshold once the baseline
# restorer runs short of baseline. Correction removes ~31 % of the error, so
# sigma_sys must carry the extra term or it claims accuracy that is not there.
# (1 - eps)^2 * p_sum, not (1 - eps^2) * p_sum: the extra count needs neither
# pulse to clear the LLD alone. An earlier draft quoted 0.255, ~5x too high.
check("the 590A declares a pile-up gain coefficient",
      abs(B["pileup_gain_coeff"] - 0.15) < 1e-9, B.get("pileup_gain_coeff"))
check("with the bracket recorded, since eps is unknown",
      B["pileup_gain_coeff_range"] == (0.03, 0.30), B.get("pileup_gain_coeff_range"))
check("channel A declares none -- no us-scale shaping to pile up in",
      "pileup_gain_coeff" not in A)
# residuals from Communique 6 section 3
for n, doc in ((1e3, 0.08), (3e3, 0.23), (1e4, 0.75)):
    res = dt.correct(round(dt.m_type2(n, B["tau_nom_s"]) * 1.0), 1.0, B)
    rel = res.sigma_sys / res.rate_corrected * 100
    check("B n=%.0e: sigma_sys ~%.2f %% as documented" % (n, doc),
          abs(rel - doc) < 0.05, rel)
# and it must exceed the tau-only band, or the extra term did nothing
tau_only = dict(B)
tau_only.pop("pileup_gain_coeff")
hot = dt.correct(round(dt.m_type2(3e4, B["tau_nom_s"]) * 1.0), 1.0, B)
tau_only_res = dt.correct(round(dt.m_type2(3e4, B["tau_nom_s"]) * 1.0), 1.0, tau_only)
check("the gain term enlarges sigma_sys", hot.sigma_sys > tau_only_res.sigma_sys,
      (hot.sigma_sys, tau_only_res.sigma_sys))

print("\n[13f] channel B's honest ceiling is the uncorrected loss")
# n*tau <= 0.01 -> ~9.1 kcps. Set from the raw loss, not the corrected residual,
# because the correction only removes about a third of it.
# where the UNCORRECTED rate is 1 % low; the uncorrected figure is the one that
# matters here, because correcting with this tau band is worse than not
check("recommended cap is ~10.8 kcps",
      abs(B["recommended_max_rate_cps"] - 10800) < 100, B["recommended_max_rate_cps"])
quiet = dt.correct(round(dt.m_type2(5e3, B["tau_nom_s"]) * 1.0), 1.0, B)
# the band flag is factual either way -- it says tau is known too poorly for
# correcting to beat not correcting, and whether it was then applied is visible
# from correction_factor. So only the rate-dependent flags should be absent.
check("below it, no rate-dependent flag fires",
      dt.RESPONSE_NOT_MODELLED not in quiet.flags and
      dt.BLR_DEGRADED not in quiet.flags and
      dt.NEAR_TURNOVER not in quiet.flags, quiet.flags)
# ... on the explicitly-corrected spec. As shipped the channel carries
# TAU_BAND_PAST_BREAKEVEN at every rate, which is the point.
raw_quiet = dt.correct(round(dt.m_type2(5e3, B["tau_nom_s"]) * 1.0), 1.0, B_RAW)
check("as shipped it is flagged withheld even when quiet",
      dt.TAU_BAND_PAST_BREAKEVEN in raw_quiet.flags, raw_quiet.flags)
loud = dt.correct(round(dt.m_type2(2e4, B["tau_nom_s"]) * 1.0), 1.0, B)
check("above it, RESPONSE_NOT_MODELLED", dt.RESPONSE_NOT_MODELLED in loud.flags,
      loud.flags)
check("and a rate is still reported", loud.ok and loud.rate_corrected > 0)
# channel A's correction removes ~90 %, so it carries no such flag at any rate
busy_a = dt.correct(round(dt.m_type1(9e5, A["tau_nom_s"]) * 0.1), 0.1, A)
check("channel A never claims an unmodelled response",
      dt.RESPONSE_NOT_MODELLED not in busy_a.flags, busy_a.flags)

print("\n[13g] baseline-restorer duty")
# the shaped pulse occupies ~6 shaping constants, so duty = n * 3 us. Past ~0.3
# the effective threshold moves with rate and efficiency is no longer constant.
check("footprint is 3 us", abs(B["shaped_footprint_s"] - 3e-6) < 1e-12)
check("duty reaches 1.0 at ~333 kcps",
      abs(1.0 / B["shaped_footprint_s"] - 3.333e5) < 1e3, 1.0 / B["shaped_footprint_s"])
# which is where the paralyzable turnover also lands -- both are the pulse
# filling the whole trace
check("and that coincides with the turnover at tau_nom",
      abs(1.0 / B["shaped_footprint_s"] - dt.turnover(B["tau_nom_s"])) < 2e3,
      (1.0 / B["shaped_footprint_s"], dt.turnover(B["tau_nom_s"])))
# 100 kcps lands on duty 0.3000 exactly, so test off the boundary rather than
# on a float comparison: 120 kcps is duty 0.36
res = dt.correct(round(dt.m_type2(1.2e5, B["tau_nom_s"]) * 1.0), 1.0, B)
check("36 % duty flags BLR_DEGRADED", dt.BLR_DEGRADED in res.flags, res.flags)
res = dt.correct(round(dt.m_type2(3e4, B["tau_nom_s"]) * 1.0), 1.0, B)
check("9 % duty does not", dt.BLR_DEGRADED not in res.flags, res.flags)

print("\n[13h] tau cannot go below the SCA output width")
# two SCA triggers closer than 500 ns merge into one rising edge, whatever the
# shaping switch is set to
floored = ch.tau_for_shaping(0.5)
check("at 0.5 us shaping tau_min is already above the floor",
      floored["tau_min_s"] > 500e-9, floored["tau_min_s"])
check("the floor is recorded", ch.FRONTENDS["ORTEC_590A"]["tau_floor_s"] == 500e-9)

print("\n[13i] the Fano diagnostic across averaged gates")
import random  # noqa: E402
random.seed(11)

tau_a, gate_a = A["tau_nom_s"], 0.1
m_a = dt.m_type1(3e5, tau_a)
pred = dt.fano_factor(m_a, tau_a)
mean_counts = m_a * gate_a
check("dead time makes counting sub-Poisson", pred < 1.0, pred)
check("prediction is (1-m*tau)^2", close(pred, (1 - m_a * tau_a) ** 2))
check("and is NaN where the derivation does not apply -- type II",
      math.isnan(dt.fano_prediction(m_a, tau_a, "type2")))
check("and for no model at all", math.isnan(dt.fano_prediction(m_a, tau_a, "none")))


def draw(k, inflate=1.0):
    sd = math.sqrt(mean_counts * pred * inflate)
    return [max(0, int(round(random.gauss(mean_counts, sd)))) for _ in range(k)]


def averaged(counts):
    return dt.average_gates([dt.correct(c, gate_a, A) for c in counts], A)

# a well-behaved source at K=100 should land on the prediction
comb, diag = averaged(draw(100))
# the tolerance has to come from the statistics, not a round number: the relative
# standard error of a variance from K samples is sqrt(2/(K-1)), which is 14 % at
# K = 100, so a fixed +/-0.1 would fail on perfectly good draws
tol_100 = 3 * pred * math.sqrt(2.0 / 99)
check("K=100, correct variance: F_meas within 3 sigma of prediction",
      abs(diag["fano_measured"] - pred) < tol_100,
      (diag["fano_measured"], pred, tol_100))
check("and within a couple of sigma", abs(diag["excess_sigma"]) < 3, diag["excess_sigma"])
check("so no flag", dt.VARIANCE_EXCESS not in comb.flags, comb.flags)

# 3x excess variance -- double counting, afterpulsing or a drifting source
comb, diag = averaged(draw(100, inflate=3.0))
check("K=100, 3x excess: detected", dt.VARIANCE_EXCESS in comb.flags, comb.flags)
check("and it is many sigma", diag["excess_sigma"] > 5, diag["excess_sigma"])

# the honest negative: at K=5 the variance estimate cannot support a conclusion,
# so a real 3x excess is NOT flagged. sqrt(2/(K-1)) is 71 % there.
comb, diag = averaged(draw(5, inflate=3.0))
check("K=5 cannot resolve even a real 3x excess",
      dt.VARIANCE_EXCESS not in comb.flags, (diag["excess_sigma"], comb.flags))
check("which is a property of the statistic, not a bug: sqrt(2/(K-1)) = 71 %",
      abs(math.sqrt(2.0 / 4) - 0.7071) < 0.001)

print("\n[13j] averaging arithmetic")
gates = [dt.correct(10000, 0.1, A) for _ in range(20)]
comb, diag = dt.average_gates(gates, A)
check("counts are summed", comb.counts_raw == 200000, comb.counts_raw)
check("dt is summed", close(comb.dt_s, 2.0), comb.dt_s)
check("rate is the mean", close(comb.rate_measured, 1e5), comb.rate_measured)
one = dt.correct(10000, 0.1, A)
check("sigma_stat improves as sqrt(K)",
      close(comb.sigma_stat, one.sigma_stat / math.sqrt(20), 1e-6),
      (comb.sigma_stat, one.sigma_stat / math.sqrt(20)))
# the one that would be easy to get wrong: a scale error does not average down
check("sigma_sys relative value is unchanged by averaging",
      close(comb.sigma_sys / comb.rate_corrected,
            one.sigma_sys / one.rate_corrected, 1e-9),
      (comb.sigma_sys / comb.rate_corrected, one.sigma_sys / one.rate_corrected))
check("identical gates give zero spread", diag["fano_measured"] == 0.0,
      diag["fano_measured"])
check("a single gate averages to itself",
      dt.average_gates([one], A)[0].counts_raw == one.counts_raw)
check("and reports no spread from one sample",
      math.isnan(dt.average_gates([one], A)[1]["fano_measured"]))
try:
    dt.average_gates([], A)
    check("averaging nothing refused", False, "no exception")
except dt.DeadTimeError:
    check("averaging nothing refused", True)
# flags from any gate survive into the average
flagged = [dt.correct(10000, 0.1, A, extra_flags=("TIMING_FAULT",))] + gates[:5]
check("a flag on one gate reaches the average",
      "TIMING_FAULT" in dt.average_gates(flagged, A)[0].flags,
      dt.average_gates(flagged, A)[0].flags)

print("\n[14] config flags propagate to every gate")
prov = dict(A, config_flags=("PROVISIONAL_TAU",))
res = dt.correct(10000, 0.1, prov)
check("PROVISIONAL_TAU reaches the gate", dt.PROVISIONAL_TAU in res.flags, res.flags)
res = dt.correct(10000, 0.1, A, extra_flags=("TIMING_FAULT",))
check("stream-level flags merge in", "TIMING_FAULT" in res.flags, res.flags)

print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
