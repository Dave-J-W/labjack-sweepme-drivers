"""Checks for the swappable front ends on channel B.

The composition rule is the load-bearing part: series dead times do not add, the
longer stage dominates, and the T7 stage's own dead time is the presented pulse
width plus its re-arm. The test that it is the *right* rule is that it reproduces
both channels documented in Communique 4 without being told their answers.

    python tests/test_frontends.py
"""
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


def ns(x):
    return x * 1e-9


print("[1] the composition rule reproduces both documented channels")
# H8259: own 35 ns pulse-pair resolution, 30 ns output pulse
a = ch.compose_tau((ns(35), ns(35), ns(35)), "type2", ns(30))
check("channel A tau = 55/67/80 ns",
      close(a["tau_min_s"], ns(55)) and close(a["tau_nom_s"], ns(67))
      and close(a["tau_max_s"], ns(80)),
      (a["tau_min_s"], a["tau_nom_s"], a["tau_max_s"]))
check("the T7 stage dominates channel A", a["dominant_stage"] == "t7_counter",
      a["dominant_stage"])
# and that flips the model: the module alone is paralyzable, the composite is not
check("channel A becomes type I despite a type II module",
      a["deadtime_model"] == "type1", a["deadtime_model"])

# 590A: own 800/1100/2200 ns pile-up, 500 ns SCA output
b = ch.compose_tau((0.8e-6, 1.1e-6, 2.2e-6), "type2", 500e-9)
check("channel B tau unchanged at 800/1100/2200 ns",
      close(b["tau_min_s"], 0.8e-6) and close(b["tau_nom_s"], 1.1e-6)
      and close(b["tau_max_s"], 2.2e-6),
      (b["tau_min_s"], b["tau_nom_s"], b["tau_max_s"]))
check("the front end dominates channel B", b["dominant_stage"] == "frontend",
      b["dominant_stage"])
check("channel B stays type II", b["deadtime_model"] == "type2", b["deadtime_model"])
# "the T7 contributes exactly zero on this channel"
check("the T7 contributes nothing to channel B",
      close(b["tau_nom_s"], 1.1e-6), b["tau_nom_s"])

check("the composed values match the shipped table",
      (close(a["tau_nom_s"], ch.resolve("A_H8259")["tau_nom_s"])
       and close(b["tau_nom_s"], ch.resolve("B_R7154_590A", shaping_us=0.5)["tau_nom_s"])))

print("\n[2] composition edge cases")
# a stage that ties goes to the T7, which is the conservative reading: its
# blanking is a fixed digital interval
tie = ch.compose_tau((ns(67), ns(67), ns(67)), "type2", ns(30))
check("a tie is resolved to the T7 stage", tie["dominant_stage"] == "t7_counter",
      tie["dominant_stage"])
try:
    ch.compose_tau((ns(10), ns(10), ns(10)), "type2", None)
    check("unknown presented width refused", False, "no exception")
except ch.ChannelError as exc:
    check("unknown presented width refused", "unknown" in str(exc))
# bounds stay ordered even when the dominant stage differs bound to bound
mixed = ch.compose_tau((ns(50), ns(60), ns(500)), "type2", ns(30))
check("bounds remain ordered when stages cross over",
      mixed["tau_min_s"] <= mixed["tau_nom_s"] <= mixed["tau_max_s"],
      (mixed["tau_min_s"], mixed["tau_nom_s"], mixed["tau_max_s"]))

print("\n[3] the three selectable front ends")
check("three are offered", ch.frontend_names() == ["ORTEC_590A", "ORTEC_9302", "SRS_SR400"],
      ch.frontend_names())
# Communique 5 supplied the 9302's manual figures, so it is no longer a guess
check("the 590A and the 9302 are datasheet-backed",
      [n for n in ch.frontend_names()
       if ch.get_frontend(n)["provenance"] == "datasheet"]
      == ["ORTEC_590A", "ORTEC_9302"], ch.frontend_names())
check("only the SR400 is still provisional",
      [n for n in ch.frontend_names()
       if ch.get_frontend(n)["provenance"] == "provisional"] == ["SRS_SR400"])
check("9302 pair resolution is the datasheet's typical 9 ns",
      close(ch.get_frontend("ORTEC_9302")["own_tau_nom_s"], ns(9)))
check("bounded by the datasheet's <10 ns",
      close(ch.get_frontend("ORTEC_9302")["own_tau_max_s"], ns(10)))
check("and its rate monitor is recorded for later use",
      ch.get_frontend("ORTEC_9302")["rate_monitor_thresholds_hz"] == (1e3, 1e4, 1e5, 1e6))
check("channel B defaults to the installed 590A",
      ch.resolve("B_R7154_590A", shaping_us=0.5)["frontend"] == "ORTEC_590A")
check("channel A has no selectable front end",
      ch.resolve("A_H8259")["frontend"] is None)
try:
    ch.get_frontend("ORTEC_9999")
    check("unknown front end refused", False, "no exception")
except ch.ChannelError:
    check("unknown front end refused", True)

print("\n[4] provisional parameters cannot be used by accident")
try:
    ch.resolve("B_R7154_590A", frontend="SRS_SR400")
    check("SR400 refused without opt-in", False, "no exception")
except ch.ChannelError as exc:
    check("SR400 refused without opt-in", "provisional" in str(exc).lower())
    check("and explains why", "datasheet" in str(exc))

# the 9302's numbers came from its manual via Communique 5, so tau no longer
# needs an opt-in -- only the SR400 does
spec = ch.resolve("B_R7154_590A", frontend="ORTEC_9302")
check("9302 resolves without an opt-in now", spec["frontend"] == "ORTEC_9302")
check("and carries no provisional flag",
      "PROVISIONAL_TAU" not in spec["config_flags"], spec["config_flags"])
res = dt.correct(10000, 1.0, spec)
check("so no PROVISIONAL_TAU reaches the data", dt.PROVISIONAL_TAU not in res.flags,
      res.flags)
sr = ch.resolve("B_R7154_590A", frontend="SRS_SR400", allow_provisional=True,
                presented_width_s=ns(100))
check("the SR400 still flags every gate", "PROVISIONAL_TAU" in sr["config_flags"],
      sr["config_flags"])
check("the 590A carries no such flag",
      "PROVISIONAL_TAU" not in ch.resolve("B_R7154_590A", shaping_us=0.5)["config_flags"])


print("\n[5] ORTEC 9302 -- two structural problems, independent of its numbers")
fe = ch.get_frontend("ORTEC_9302")
ok, reasons = ch.t7_input_compatible(fe)
check("not directly T7-compatible", not ok, ok)
check("fast-negative NIM cannot cross the threshold",
      any("NIM->TTL" in r for r in reasons), reasons)
check("and a ~10 ns pulse is too narrow to count",
      any("stretcher" in r for r in reasons), reasons)
spec = ch.resolve("B_R7154_590A", frontend="ORTEC_9302")
check("the spec says so", spec["t7_input_ok"] is False)
check("and flags it", "FRONTEND_INCOMPATIBLE" in spec["config_flags"], spec["config_flags"])
# with the 9302 raw, the T7 stage dominates -> type I, tau = 10 + rearm
check("the T7 dominates a fast discriminator", spec["dominant_stage"] == "t7_counter")
check("so the composite is type I", spec["deadtime_model"] == "type1")
check("tau_nom = 10 ns output + 37 ns re-arm", close(spec["tau_nom_s"], ns(47)),
      spec["tau_nom_s"])

print("\n[6] a pulse stretcher fixes the width, and the model type with it")
# a non-retriggerable one-shot at ~100 ns: type I by construction
stretched = ch.resolve("B_R7154_590A", frontend="ORTEC_9302",
                       presented_width_s=ns(100))
check("tau_nom = 100 + 37 = 137 ns", close(stretched["tau_nom_s"], ns(137)),
      stretched["tau_nom_s"])
check("bounds are 125 to 150 ns",
      close(stretched["tau_min_s"], ns(125)) and close(stretched["tau_max_s"], ns(150)),
      (stretched["tau_min_s"], stretched["tau_max_s"]))
check("type I by construction", stretched["deadtime_model"] == "type1")
check("width no longer a problem",
      not any("stretcher" in r for r in stretched["t7_input_problems"]),
      stretched["t7_input_problems"])
# the two fixes are independent: a one-shot solves the width, a converter solves
# the level, and fitting one does not imply the other
check("but the NIM level still is",
      any("NIM->TTL" in r for r in stretched["t7_input_problems"]),
      stretched["t7_input_problems"])
converted = ch.resolve("B_R7154_590A", frontend="ORTEC_9302",
                       presented_width_s=ns(100), presented_amplitude_v=3.3)
check("a converter as well clears both problems",
      converted["t7_input_ok"] and converted["t7_input_problems"] == [],
      converted["t7_input_problems"])
check("and drops the incompatibility flag",
      "FRONTEND_INCOMPATIBLE" not in converted["config_flags"], converted["config_flags"])
# with the width and level both fixed and the datasheet in hand, a fully
# converted 9302 chain carries no caveats at all
check("and with datasheet figures, no flags remain",
      converted["config_flags"] == (), converted["config_flags"])
check("5 V TTL is fine, 6 V is not",
      ch.resolve("B_R7154_590A", frontend="ORTEC_9302",
                 presented_width_s=ns(100), presented_amplitude_v=5.0)["t7_input_ok"]
      and not ch.resolve("B_R7154_590A", frontend="ORTEC_9302",
                         presented_width_s=ns(100),
                         presented_amplitude_v=6.0)["t7_input_ok"])
# delta tau is the re-arm spread either way -- the stretcher does not improve it
check("stretching does not narrow delta tau",
      close(ch.delta_tau(stretched), ch.delta_tau(spec)),
      (ch.delta_tau(stretched), ch.delta_tau(spec)))
check("but it does lower the ceiling by raising tau? no -- ceiling is delta-tau only",
      close(ch.rate_ceiling(stretched, 0.01), ch.rate_ceiling(spec, 0.01)))

print("\n[7] SRS SR400 -- a different architecture, not a different tau")
fe = ch.get_frontend("SRS_SR400")
check("it counts internally", fe["counts_internally"] is True)
check("its output level is unstated", fe["output_amplitude_v"] is None)
check("and so is its width", fe["output_width_s"] is None)
try:
    ch.resolve("B_R7154_590A", frontend="SRS_SR400", allow_provisional=True)
    check("refuses to compose tau from an unknown width", False, "no exception")
except ch.ChannelError as exc:
    check("refuses to compose tau from an unknown width", "cannot be composed" in str(exc))
    check("and points at reading its counter directly", "GPIB" in str(exc) or "counter" in str(exc))
# given a width from the manual it composes, but stays flagged
spec = ch.resolve("B_R7154_590A", frontend="SRS_SR400", allow_provisional=True,
                  presented_width_s=ns(100))
check("with a stated width it resolves", close(spec["tau_nom_s"], ns(137)), spec["tau_nom_s"])
check("still flagged provisional", "PROVISIONAL_TAU" in spec["config_flags"])
check("and flagged as having its own counter",
      "FRONTEND_HAS_OWN_COUNTER" in spec["config_flags"], spec["config_flags"])
check("the T7 becomes the limiting stage, wasting the instrument",
      spec["dominant_stage"] == "t7_counter", spec["dominant_stage"])

print("\n[8] shaping applies only where there is a shaping control")
try:
    ch.resolve("B_R7154_590A", frontend="ORTEC_9302", shaping_us=0.5)
    check("shaping on the 9302 refused", False, "no exception")
except ch.ChannelError as exc:
    check("shaping on the 9302 refused", "no shaping control" in str(exc))
try:
    ch.resolve("B_R7154_590A", frontend="ORTEC_590A")
    check("590A still demands its shaping", False, "no exception")
except ch.ChannelError as exc:
    check("590A still demands its shaping", "shaping" in str(exc))
check("590A scaling still works through the front-end path",
      close(ch.resolve("B_R7154_590A", frontend="ORTEC_590A",
                       shaping_us=1.5)["tau_nom_s"], 3.3e-6),
      ch.resolve("B_R7154_590A", frontend="ORTEC_590A", shaping_us=1.5)["tau_nom_s"])
try:
    ch.resolve("A_H8259", presented_width_s=ns(100))
    check("channel A rejects a width override", False, "no exception")
except ch.ChannelError as exc:
    check("channel A rejects a width override", "compose_tau" in str(exc))

print("\n[9] swapping the front end changes the usable rate, a lot")
b590 = dict(ch.resolve("B_R7154_590A", shaping_us=0.5), deadtime_model="type2")
b9302 = ch.resolve("B_R7154_590A", frontend="ORTEC_9302",
                   presented_width_s=ns(100))
check("590A: 1 %% at ~14 kcps", abs(ch.rate_ceiling(b590, 0.01) - 14286) < 2,
      ch.rate_ceiling(b590, 0.01))
check("9302 + stretcher: 1 %% at ~800 kcps",
      abs(ch.rate_ceiling(b9302, 0.01) - 8.0e5) < 1e4, ch.rate_ceiling(b9302, 0.01))
check("a ~56x improvement in usable rate",
      50 < ch.rate_ceiling(b9302, 0.01) / ch.rate_ceiling(b590, 0.01) < 60,
      ch.rate_ceiling(b9302, 0.01) / ch.rate_ceiling(b590, 0.01))
check("and it stops turning over", ch.turnover_rate(b9302) is None)
check("where the 590A does turn over", ch.turnover_rate(b590) is not None)
# the cap follows the front end: the 590A's 100 kcps came from its turnover,
# which a type I front end does not have
check("590A caps at 100 kcps", b590["max_rate_cps"] == 1.0e5, b590["max_rate_cps"])
check("9302 raises the cap to 1 Mcps", b9302["max_rate_cps"] == 1.0e6,
      b9302["max_rate_cps"])

# the practical consequence: a true 250 kcps source. Through the 590A the
# measured rate is past the worst-case turnover, so it must be refused outright
n_hot = 2.5e5
hot_590 = round(dt.m_type2(n_hot, b590["tau_nom_s"]) * 1.0)
res590 = dt.correct(hot_590, 1.0, b590)
check("590A refuses a 250 kcps source as ambiguous", dt.AMBIGUOUS in res590.flags,
      res590.flags)
check("and reports no rate at all", not res590.ok, res590.ok)
res9302 = dt.correct(round(dt.m_type1(n_hot, b9302["tau_nom_s"]) * 1.0), 1.0, b9302)
check("9302 handles it cleanly",
      res9302.ok and abs(res9302.rate_corrected - n_hot) / n_hot < 1e-3,
      res9302.rate_corrected)
check("and without hitting the cap", dt.RATE_ABOVE_CAP not in res9302.flags,
      res9302.flags)

print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
