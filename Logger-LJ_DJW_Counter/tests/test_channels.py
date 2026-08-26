"""Checks for the per-channel dead-time parameters.

The values are asserted against docs/CLAUDE_CODE_CHANNELS.md (Communique 4), so a
drift between code and document surfaces here. The derived quantities -- the
accuracy ceilings and the paralyzable turnover -- are checked against numbers
independently reproduced from that document's budget tables.

Pure logic, no LJM, no hardware.

    python tests/test_channels.py
"""
import math
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
sys.path.insert(0, DRIVER_PATH)

import channels as ch  # noqa: E402

failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def close(a, b, rel=1e-9):
    return abs(a - b) <= rel * max(1.0, abs(a), abs(b))


print("[1] both channels present and wired as documented")
check("two channels", ch.channel_names() == ["A_H8259", "B_R7154_590A"], ch.channel_names())
a = ch.resolve("A_H8259")
b_raw = ch.resolve("B_R7154_590A", shaping_us=0.5)
# As shipped, channel B defaults to model "none": its tau band is 127 % of
# nominal, past the 50 % break-even, so correcting is worse than reporting the
# raw rate. b is what an explicit override to type2 gives.
b = dict(b_raw, deadtime_model="type2")
check("channel A on CIO0/DIO16", a["counter_dio"] == 16, a["counter_dio"])
check("channel B on CIO1/DIO17", b["counter_dio"] == 17, b["counter_dio"])
# the inversion that is easy to get backwards
check("CIO0 is tested with Clock2", a["loopback_clock"] == 2, a["loopback_clock"])
check("CIO1 is tested with Clock1", b["loopback_clock"] == 1, b["loopback_clock"])
check("counter 16 maps back to channel A", ch.channel_for_counter(16) == "A_H8259")
check("counter 17 maps back to channel B", ch.channel_for_counter(17) == "B_R7154_590A")
try:
    ch.channel_for_counter(18)     # CIO2: valid T7 counter, not wired here
    check("unwired counter pin rejected", False, "no exception")
except ch.ChannelError as exc:
    check("unwired counter pin rejected", "not a counter pin used by this rig" in str(exc))

print("\n[2] tau and model, per Communique 4")
check("A is type I", a["deadtime_model"] == "type1", a["deadtime_model"])
check("B's underlying model is type II -- paralyzable, it turns over",
      b_raw["deadtime_model_default"] == "type2", b_raw.get("deadtime_model_default"))
check("but as shipped the correction is withheld",
      b_raw["deadtime_model"] == "none", b_raw["deadtime_model"])
check("and the gate says why",
      "TAU_BAND_PAST_BREAKEVEN" in b_raw["config_flags"], b_raw["config_flags"])
check("tau band is 127 % of nominal, past the 50 % break-even",
      abs(ch.tau_band_fraction(b_raw) - 1.2727) < 0.001, ch.tau_band_fraction(b_raw))
check("channel A is type I and keeps its correction",
      ch.correction_is_beneficial(a)[0] and a["deadtime_model"] == "type1")
check("A tau = 55/67/80 ns",
      (a["tau_min_s"], a["tau_nom_s"], a["tau_max_s"]) == (55e-9, 67e-9, 80e-9),
      (a["tau_min_s"], a["tau_nom_s"], a["tau_max_s"]))
check("B tau = 800/1100/2200 ns",
      (b["tau_min_s"], b["tau_nom_s"], b["tau_max_s"]) == (0.8e-6, 1.1e-6, 2.2e-6),
      (b["tau_min_s"], b["tau_nom_s"], b["tau_max_s"]))
check("the channels differ by ~16x in tau",
      15 < b["tau_nom_s"] / a["tau_nom_s"] < 17, b["tau_nom_s"] / a["tau_nom_s"])
check("A capped at 1 Mcps", a["max_rate_cps"] == 1.0e6, a["max_rate_cps"])
check("B capped at 100 kcps", b["max_rate_cps"] == 1.0e5, b["max_rate_cps"])

print("\n[3] delta tau, which is what sets the ceiling")
check("A delta tau = 12.5 ns", close(ch.delta_tau(a), 12.5e-9), ch.delta_tau(a))
check("B delta tau = 700 ns", close(ch.delta_tau(b), 700e-9), ch.delta_tau(b))
# Communique 7: all of channel A's band is the T7's re-arm. The module's own
# 35 ns pulse-pair resolution is subsumed by the composite 55-80 ns, so its
# datasheet uncertainty does not propagate.
check("A's band is attributed to the T7, not the module",
      "re-arm" in a["delta_tau_source"], a.get("delta_tau_source"))
check("and it is exactly the re-arm spread",
      close(ch.delta_tau(a), (ch.T7_REARM_MAX_S - ch.T7_REARM_MIN_S) / 2),
      (ch.delta_tau(a), (ch.T7_REARM_MAX_S - ch.T7_REARM_MIN_S) / 2))
check("the module's 35 ns PPR is below the composite, hence subsumed",
      35e-9 < a["tau_min_s"], (35e-9, a["tau_min_s"]))
# what measuring the re-arm would buy: 4x
check("pinning the re-arm to +/-3 ns would give 1 % at 3.3 Mcps",
      abs(0.01 / 3e-9 - 3.333e6) < 1e4, 0.01 / 3e-9)
check("which is ~4x the shipped 800 kcps",
      3.9 < (0.01 / 3e-9) / ch.rate_ceiling(a, 0.01) < 4.3,
      (0.01 / 3e-9) / ch.rate_ceiling(a, 0.01))
# and where it stops being worth it: the module's own linearity limit
check("beyond which the H8259's own 2.5 Mcps spec binds instead",
      0.01 / 3e-9 > 2.5e6, 0.01 / 3e-9)

print("\n[4] accuracy ceilings match the document")
# n = target/delta_tau, from dn/dtau = n^2 exactly (type I)
check("A: 1 % at 800 kcps", close(ch.rate_ceiling(a, 0.01), 8.0e5), ch.rate_ceiling(a, 0.01))
check("A: 0.5 % at 400 kcps", close(ch.rate_ceiling(a, 0.005), 4.0e5), ch.rate_ceiling(a, 0.005))
check("A: 2 % at 1.6 Mcps", close(ch.rate_ceiling(a, 0.02), 1.6e6), ch.rate_ceiling(a, 0.02))
check("B: 1 % at ~14 kcps", abs(ch.rate_ceiling(b, 0.01) - 14286) < 1, ch.rate_ceiling(b, 0.01))
check("B: 0.5 % at ~7.1 kcps", abs(ch.rate_ceiling(b, 0.005) - 7143) < 1,
      ch.rate_ceiling(b, 0.005))
# ~60x apart in usable rate
check("the channels differ by ~56x in usable rate",
      50 < ch.rate_ceiling(a, 0.01) / ch.rate_ceiling(b, 0.01) < 60,
      ch.rate_ceiling(a, 0.01) / ch.rate_ceiling(b, 0.01))
for bad in (0, 1, -0.1, 1.5):
    try:
        ch.rate_ceiling(a, bad)
        check("rejects target %r" % bad, False, "no exception")
    except ch.ChannelError:
        check("rejects target %r" % bad, True)

print("\n[5] paralyzable turnover")
check("A does not turn over -- type I is monotonic", ch.turnover_rate(a) is None)
check("A has no worst-case turnover either", ch.worst_case_turnover(a) is None)
check("B turns over at 334 kcps for tau_nom",
      abs(ch.turnover_rate(b) - 334436) < 10, ch.turnover_rate(b))
check("B worst case turns over at 167 kcps for tau_max",
      abs(ch.worst_case_turnover(b) - 167218) < 10, ch.worst_case_turnover(b))
# the guard must use the worst case, or rates already ambiguous under a
# plausible tau would be let through
check("worst-case turnover is the lower, hence the safe guard",
      ch.worst_case_turnover(b) < ch.turnover_rate(b))
check("B's hard cap sits below even the worst-case turnover",
      b["max_rate_cps"] < ch.worst_case_turnover(b),
      (b["max_rate_cps"], ch.worst_case_turnover(b)))

print("\n[6] the 590A shaping switch drags tau with it")
check("channel B requires the shaping to be stated",
      "590A_shaping_us" in b["requires"], b.get("requires"))
try:
    ch.resolve("B_R7154_590A")
    check("B without shaping refused", False, "no exception")
except ch.ChannelError as exc:
    check("B without shaping refused", "shaping" in str(exc))
try:
    ch.resolve("A_H8259", shaping_us=0.5)
    check("shaping on channel A refused", False, "no exception")
except ch.ChannelError as exc:
    check("shaping on channel A refused", "no shaping amplifier" in str(exc))
try:
    ch.resolve("B_R7154_590A", shaping_us=1.0)   # not on the switch
    check("a non-selectable shaping refused", False, "no exception")
except ch.ChannelError as exc:
    check("a non-selectable shaping refused", "selectable" in str(exc))

# tau ~= 2.2 x shaping; the table in Communique 4 section 3.1
for shaping, peaking_us, one_pct in ((0.5, 1.1, 14286), (1.5, 3.3, 4762), (3.0, 6.6, 2381)):
    spec = ch.resolve("B_R7154_590A", shaping_us=shaping)
    check("shaping %.1f us -> peaking %.1f us" % (shaping, peaking_us),
          close(spec["peaking_s"], peaking_us * 1e-6), spec["peaking_s"])
    check("shaping %.1f us -> tau_nom %.1f us" % (shaping, peaking_us),
          close(spec["tau_nom_s"], peaking_us * 1e-6), spec["tau_nom_s"])
    check("shaping %.1f us -> 1 %% at ~%d cps" % (shaping, one_pct),
          abs(ch.rate_ceiling(spec, 0.01) - one_pct) < 2, ch.rate_ceiling(spec, 0.01))

# the failure this guards against: a factor-of-3 tau error from a moved switch
b3 = ch.resolve("B_R7154_590A", shaping_us=1.5)
check("moving the switch to 1.5 us triples tau",
      close(b3["tau_nom_s"], 3 * b["tau_nom_s"]), (b3["tau_nom_s"], b["tau_nom_s"]))
check("and costs a factor of 3 in usable rate",
      close(ch.rate_ceiling(b, 0.01) / ch.rate_ceiling(b3, 0.01), 3.0))
check("shaping is recorded on the resolved spec", b3["shaping_us"] == 1.5, b3.get("shaping_us"))
try:
    ch.tau_for_shaping(0)
    check("zero shaping rejected", False, "no exception")
except ch.ChannelError:
    check("zero shaping rejected", True)

print("\n[7] returned specs are copies, not the live table")
spec = ch.resolve("A_H8259")
spec["tau_nom_s"] = 1.0
spec["notes"] = "clobbered"
fresh = ch.resolve("A_H8259")
check("mutating a resolved spec does not corrupt the table",
      fresh["tau_nom_s"] == 67e-9, fresh["tau_nom_s"])
b_spec = ch.resolve("B_R7154_590A", shaping_us=0.5)
b_spec["requires"]["590A_mode"] = "clobbered"
check("nested requires dict is copied too",
      ch.resolve("B_R7154_590A", shaping_us=0.5)["requires"]["590A_mode"] == "integral")

print("\n[8] unknown channels and bad bounds")
try:
    ch.get_channel("C_nonexistent")
    check("unknown channel refused", False, "no exception")
except ch.ChannelError as exc:
    check("unknown channel refused", "unknown channel" in str(exc))
try:
    ch._validate({"name": "x", "tau_min_s": 80e-9, "tau_nom_s": 67e-9,
                  "tau_max_s": 55e-9, "deadtime_model": "type1"})
    check("out-of-order tau bounds refused", False, "no exception")
except ch.ChannelError as exc:
    check("out-of-order tau bounds refused", "out of order" in str(exc))
try:
    ch._validate({"name": "x", "tau_min_s": 1e-9, "tau_nom_s": 2e-9,
                  "tau_max_s": 3e-9, "deadtime_model": "type3"})
    check("unknown model refused", False, "no exception")
except ch.ChannelError as exc:
    check("unknown model refused", "unknown dead-time model" in str(exc))

print("\n[9] channel A's requirements are recorded where they matter")
# as built: 560 ohm, giving 3.67 V at the pin against a ~2.1 V threshold. 50 ohm
# would give exactly 2.0 V, just under, which is the one thing not to do.
check("A records its 560 ohm termination", a["termination_ohm"] == 560,
      a.get("termination_ohm"))
check("A still warns off 50 ohm", "50 ohm" in a["notes"], a["notes"][-80:])
check("A quotes the resulting pin amplitude", "3.67 V" in a["notes"], a["notes"][-80:])
check("A notes that the T7 dominates tau", "T7 re-arm" in a["notes"])
# 4.0 V open-circuit from a ~50 ohm source through 560 ohm
check("the arithmetic behind it holds",
      abs(4.0 * 560 / (50 + 560) - 3.672) < 0.01)
check("and 50 ohm really would sit below threshold", 4.0 * 50 / (50 + 50) < 2.1)
check("B notes the paralyzable turnover", "turns over" in b["notes"])
check("B requires integral mode", b["requires"].get("590A_mode") == "integral",
      b["requires"])

print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
