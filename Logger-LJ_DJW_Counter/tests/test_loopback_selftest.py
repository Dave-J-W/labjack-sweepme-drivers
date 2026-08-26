"""Checks for the PWM -> counter loopback self-test.

Everything here is either pure logic or driven by a fake LJM that records
writes, so the pin/clock validation, the register sequence that error 2565
punishes, the ladder arithmetic, and the sidecar rules are all covered without a
LabJack.

The ladder values are checked against the tables in
docs/CLAUDE_CODE_LOOPBACK_TEST.md, so a drift between code and document shows up
here rather than on the bench.

    python tests/test_loopback_selftest.py
"""
import json
import os
import shutil
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
sys.path.insert(0, DRIVER_PATH)

import loopback_selftest as lb  # noqa: E402
import t7_stream as ts  # noqa: E402

failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


class FakeLJM:
    def __init__(self):
        self.writes = []

    def eWriteName(self, handle, name, value):
        self.writes.append((name, value))


# --- tests ------------------------------------------------------------------

print("[1] the shared hardware constant has not drifted")
check("core clock agrees with t7_stream", lb.CORE_CLOCK_HZ == ts.CORE_CLOCK_HZ,
      (lb.CORE_CLOCK_HZ, ts.CORE_CLOCK_HZ))
check("core clock is 80 MHz", lb.CORE_CLOCK_HZ == 80e6)

print("\n[2] clock resolution follows the counter pin")
check("CIO0 leaves only Clock2", lb.resolve_clock(16) == 2)
check("CIO1 leaves only Clock1", lb.resolve_clock(17) == 1)
check("CIO2 leaves Clock0", lb.resolve_clock(18) == 0)
check("CIO3 leaves Clock0", lb.resolve_clock(19) == 0)
try:
    lb.resolve_clock(5)
    check("non-counter pin rejected", False, "no exception")
except lb.LoopbackError:
    check("non-counter pin rejected", True)

print("\n[3] pin-pair validation")
# this rig is wired to CIO0 and CIO1; CIO2 remains valid T7 logic but is unused
clock, notes = lb.validate(0, 16)
check("channel A: FIO0 + CIO0 resolves to Clock2", clock == 2, clock)
check("and says so as a note, not a warning", len(notes) == 1, notes)
check("the note calls 16 bits ample", "ample" in notes[0], notes[0])
check("the note names the roll limit", "65535" in notes[0], notes[0])
clock, notes = lb.validate(0, 17)
check("channel B: FIO0 + CIO1 resolves to Clock1", clock == 1, clock)
clock, notes = lb.validate(0, 18)
check("CIO2 still resolves to Clock0 with nothing to note",
      clock == 0 and notes == [], (clock, notes))
for bad_pwm in (1, 6, 18):
    try:
        lb.validate(bad_pwm, 18)
        check("PWM on DIO%d rejected" % bad_pwm, False, "no exception")
    except lb.LoopbackError as exc:
        check("PWM on DIO%d rejected" % bad_pwm, "PWM Out" in str(exc) or "same pin" in str(exc))
try:
    lb.validate(0, 4)
    check("counter on a non-counter pin rejected", False, "no exception")
except lb.LoopbackError as exc:
    check("counter on a non-counter pin rejected", "high-speed counter" in str(exc))
try:
    lb.validate(0, 19, use_stream=True)
    check("CIO3 with stream rejected", False, "no exception")
except lb.LoopbackError as exc:
    check("CIO3 with stream rejected", "stream mode" in str(exc))
clock, _ = lb.validate(0, 19, use_stream=False)
check("CIO3 allowed without stream", clock == 0, clock)

print("\n[3b] the self-test refuses to run while another counter is enabled")
# the clock this test needs blocks the other counter, which is why it is an
# offline maintenance action rather than something to run during acquisition
try:
    lb.validate(0, 16, other_counters_enabled=(17,))
    check("refuses when the other channel is counting", False, "no exception")
except lb.LoopbackError as exc:
    check("refuses when the other channel is counting", "DIO17" in str(exc), str(exc)[:90])
    check("the message says it is offline-only", "offline" in str(exc))
try:
    lb.validate(0, 17, other_counters_enabled=(16,))
    check("refuses in the other direction too", False, "no exception")
except lb.LoopbackError:
    check("refuses in the other direction too", True)
clock, _ = lb.validate(0, 16, other_counters_enabled=(16,))
check("the counter under test does not count against itself", clock == 2, clock)
clock, _ = lb.validate(0, 16, other_counters_enabled=())
check("nothing enabled is fine", clock == 2, clock)

print("\n[4] roll limits differ between Clock0 and its halves")
check("Clock0 is 32-bit", lb.max_roll_for_clock(0) == 2 ** 32 - 1)
check("Clock1 is 16-bit", lb.max_roll_for_clock(1) == 65535)
check("Clock2 is 16-bit", lb.max_roll_for_clock(2) == 65535)

print("\n[5] PWM geometry")
g = lb.pwm_geometry(800, 400)
check("100 kHz at ROLL=800", close(g["f_hz"], 1e5), g["f_hz"])
check("5 us high", close(g["high_s"], 5e-6), g["high_s"])
check("5 us low", close(g["low_s"], 5e-6), g["low_s"])
check("12.5 ns tick at DIVISOR=1", close(g["tick_s"], 12.5e-9), g["tick_s"])
# the asymmetric row from the document's Test 4 table
g = lb.pwm_geometry(5, 2)
check("ROLL=5 gives 16 MHz", close(g["f_hz"], 16e6), g["f_hz"])
check("ROLL=5 high is 25 ns", close(g["high_s"], 25e-9), g["high_s"])
check("ROLL=5 low is 37.5 ns", close(g["low_s"], 37.5e-9), g["low_s"])
# one rising edge per period whatever the duty -- the premise of the width sweep
check("expected counts independent of duty",
      close(lb.expected_counts(8000, 4000, 0.1), lb.expected_counts(8000, 1, 0.1)),
      (lb.expected_counts(8000, 4000, 0.1), lb.expected_counts(8000, 1, 0.1)))
check("expected counts at 10 kHz over 0.1 s", close(lb.expected_counts(8000, 16, 0.1), 1000.0),
      lb.expected_counts(8000, 16, 0.1))
for bad in ((800, 0), (800, 800), (800, 900)):
    try:
        lb.pwm_geometry(*bad)
        check("rejects roll/config %r" % (bad,), False, "no exception")
    except lb.LoopbackError:
        check("rejects roll/config %r" % (bad,), True)
try:
    lb.pwm_geometry(800, 400, divisor=3)
    check("rejects an invalid divisor", False, "no exception")
except lb.LoopbackError:
    check("rejects an invalid divisor", True)

print("\n[6] ladders match the document's tables")
freq = lb.frequency_ladder()
by_roll = {r["roll"]: r for r in freq}
check("ROLL=800 -> 100 kHz, 10000 counts/0.1 s",
      close(by_roll[800]["f_hz"], 1e5) and close(by_roll[800]["f_hz"] * 0.1, 10000),
      by_roll[800]["f_hz"])
check("ROLL=2 -> 40 MHz", close(by_roll[2]["f_hz"], 40e6), by_roll[2]["f_hz"])
check("ROLL=5 present with CONFIG_A=2", by_roll[5]["config_a"] == 2, by_roll[5]["config_a"])
check("every frequency row is valid", all(1 <= r["config_a"] < r["roll"] for r in freq))

high = lb.high_time_ladder()
check("high ladder holds 1000 counts/0.1 s throughout",
      all(close(r["f_hz"] * 0.1, 1000.0) for r in high))
check("high ladder reaches one tick", close(high[-1]["high_s"], 12.5e-9), high[-1]["high_s"])
check("high ladder starts at 10 us", close(high[0]["high_s"], 10e-6), high[0]["high_s"])
# the shortest low time on this ladder is exactly 90 us (ROLL 8000, CONFIG_A 800),
# three orders of magnitude above any plausible min_low, so the gap can never be
# what limits this sweep
check("low time stays >= 90 us so it cannot be the limit",
      all(r["low_s"] >= 89e-6 for r in high), min(r["low_s"] for r in high))

low = lb.low_time_ladder()
by_roll_low = {r["roll"]: r for r in low}
check("ROLL=8000 -> 99.8 us low", close(by_roll_low[8000]["low_s"], 99.8e-6),
      by_roll_low[8000]["low_s"])
check("ROLL=18 -> 25 ns low", close(by_roll_low[18]["low_s"], 25e-9),
      by_roll_low[18]["low_s"])
check("ROLL=18 -> 444444 counts/0.1 s",
      abs(by_roll_low[18]["f_hz"] * 0.1 - 444444) < 1, by_roll_low[18]["f_hz"] * 0.1)
check("low ladder holds 200 ns high throughout",
      all(close(r["high_s"], 200e-9) for r in low))

print("\n[7] PWM write sequence -- the one error 2565 punishes")
fake = FakeLJM()
lb.set_pwm(fake, 1, pwm_dio=0, clock=0, roll=8000, config_a=16)
names = [w[0] for w in fake.writes]
check("PWM disabled first", names[0] == "DIO0_EF_ENABLE" and fake.writes[0][1] == 0,
      fake.writes[0])
check("clock disabled before reconfiguring", names[1] == "DIO_EF_CLOCK0_ENABLE" and
      fake.writes[1][1] == 0, fake.writes[1])
check("ROLL_VALUE written before CONFIG_A",
      names.index("DIO_EF_CLOCK0_ROLL_VALUE") < names.index("DIO0_EF_CONFIG_A"))
check("clock re-enabled before the EF index",
      names.index("DIO_EF_CLOCK0_ENABLE") < names.index("DIO0_EF_INDEX"))
check("EF index written while disabled",
      names.index("DIO0_EF_INDEX") < len(names) - 1 and names[-1] == "DIO0_EF_ENABLE")
check("PWM enabled last", fake.writes[-1] == ("DIO0_EF_ENABLE", 1), fake.writes[-1])
check("clock source register defaults to the new name",
      ("DIO0_EF_CLOCK_SOURCE", 0) in fake.writes, fake.writes)

fake = FakeLJM()
lb.set_pwm(fake, 1, 0, 0, 8000, 16, clock_source_register="OPTIONS")
check("legacy OPTIONS name honoured", ("DIO0_EF_OPTIONS", 0) in fake.writes, fake.writes)
try:
    lb.set_pwm(FakeLJM(), 1, 0, 0, 8000, 16, clock_source_register="NONSENSE")
    check("unknown register name rejected", False, "no exception")
except lb.LoopbackError:
    check("unknown register name rejected", True)

print("\n[8] nothing is written when the configuration is invalid")
fake = FakeLJM()
try:
    lb.set_pwm(fake, 1, 0, 0, roll=800, config_a=900)
except lb.LoopbackError:
    pass
check("bad duty writes nothing", fake.writes == [], fake.writes)
fake = FakeLJM()
try:
    lb.set_pwm(fake, 1, 0, 1, roll=70000, config_a=100)   # Clock1 is 16-bit
except lb.LoopbackError:
    pass
check("roll beyond a 16-bit clock writes nothing", fake.writes == [], fake.writes)

print("\n[9] conflicting clocks are disabled explicitly")
fake = FakeLJM()
lb.disable_conflicting_clocks(fake, 1, clock=0)
check("disables Clock1 and Clock2, not Clock0",
      fake.writes == [("DIO_EF_CLOCK1_ENABLE", 0), ("DIO_EF_CLOCK2_ENABLE", 0)],
      fake.writes)
fake = FakeLJM()
lb.disable_conflicting_clocks(fake, 1, clock=2)
check("disables Clock0 and Clock1 when using Clock2",
      fake.writes == [("DIO_EF_CLOCK0_ENABLE", 0), ("DIO_EF_CLOCK1_ENABLE", 0)],
      fake.writes)

print("\n[10] ratio, tolerance and threshold")
check("exact match", close(lb.ratio(10000, 10000), 1.0))
check("one count short of 10000 still passes at 0.999", lb.passes(9999, 10000))
check("1 % short fails at 0.999", not lb.passes(9900, 10000))
check("tolerance is one count", close(lb.tolerance_counts(10000), 1e-4))
try:
    lb.ratio(5, 0)
    check("zero expected rejected", False, "no exception")
except lb.LoopbackError:
    check("zero expected rejected", True)

print("\n[11] smallest passing point on a ladder")
rows = [
    {"high_ns": 1000.0, "measured": 1000, "expected": 1000},
    {"high_ns": 100.0, "measured": 1000, "expected": 1000},
    {"high_ns": 50.0, "measured": 999, "expected": 1000},     # ratio 0.999, passes
    {"high_ns": 25.0, "measured": 900, "expected": 1000},     # fails
    {"high_ns": 12.5, "measured": 0, "expected": 1000},       # fails
]
check("finds the smallest passing high time",
      close(lb.smallest_passing(rows, "high_ns"), 50.0), lb.smallest_passing(rows, "high_ns"))
check("a looser threshold reaches further down",
      close(lb.smallest_passing(rows, "high_ns", threshold=0.85), 25.0),
      lb.smallest_passing(rows, "high_ns", threshold=0.85))
check("nothing passing returns None",
      lb.smallest_passing([{"high_ns": 1.0, "measured": 0, "expected": 10}], "high_ns") is None)

print("\n[12] extra edges -- double counting looks like negative dead time")
clean = [{"measured": 10000, "expected": 10000}, {"measured": 9999, "expected": 10000}]
check("clean ladder reports none", lb.detect_extra_edges(clean) == [], lb.detect_extra_edges(clean))
ringing = [{"measured": 10002, "expected": 10000}]
found = lb.detect_extra_edges(ringing)
check("over-count detected", len(found) == 1, found)
check("ratio reported", close(found[0]["ratio"], 1.0002), found[0].get("ratio"))
check("one count over is within phase tolerance",
      lb.detect_extra_edges([{"measured": 10001, "expected": 10000}]) == [])

print("\n[13] tau recommendation from measured numbers")
rec = lb.recommend_tau(min_low_ns=50.0, shaped_width_ns=100.0)
check("tau_nom = W + min_low + 20", close(rec["tau_nom_s"], 170e-9), rec["tau_nom_s"])
check("tau_min keeps the synchroniser floor, = W + 25 + 10",
      close(rec["tau_min_s"], 135e-9), rec["tau_min_s"])
check("tau_max = W + min_low + 35", close(rec["tau_max_s"], 185e-9), rec["tau_max_s"])
check("bounds are ordered", rec["tau_min_s"] < rec["tau_nom_s"] < rec["tau_max_s"])



def half_width_ns(min_low_ns, w_ns=100.0):
    r = lb.recommend_tau(min_low_ns, w_ns)
    return (r["tau_max_s"] - r["tau_min_s"]) / 2 * 1e9


# The document's headline is that delta_tau collapses from +/-32 ns to ~+/-13 ns.
# That holds only when the measured re-arm time lands at the 25 ns synchroniser
# floor, because tau_min keeps the floor while tau_max uses the measurement. A
# loopback-inflated min_low widens the band again, and the loopback path is ~3x
# slower than production, so this is not a corner case.
check("delta tau is ~13 ns when min_low measures at the floor",
      abs(half_width_ns(25.0) - 12.5) < 0.1, half_width_ns(25.0))
check("a 50 ns min_low gives ~25 ns, only marginally better than the +/-32 ns prior",
      abs(half_width_ns(50.0) - 25.0) < 0.1, half_width_ns(50.0))
check("delta tau grows monotonically with measured min_low",
      half_width_ns(25.0) < half_width_ns(37.5) < half_width_ns(50.0) < half_width_ns(100.0))
check("a 100 ns min_low is worse than not calibrating at all",
      half_width_ns(100.0) > 32.5, half_width_ns(100.0))
check("W does not affect the band width, only tau itself",
      abs(half_width_ns(50.0, w_ns=100.0) - half_width_ns(50.0, w_ns=400.0)) < 1e-9)
try:
    lb.recommend_tau(min_low_ns=5.0, shaped_width_ns=100.0)   # below the 25 ns floor
    check("unphysical min_low rejected", False, "no exception")
except lb.LoopbackError as exc:
    check("unphysical min_low rejected", "not physical" in str(exc))
for bad in ({"min_low_ns": 0.0, "shaped_width_ns": 100.0},
            {"min_low_ns": 50.0, "shaped_width_ns": 0.0}):
    try:
        lb.recommend_tau(**bad)
        check("rejects %r" % (bad,), False, "no exception")
    except lb.LoopbackError:
        check("rejects %r" % (bad,), True)

print("\n[14] required production pulse width carries 3x margin")
check("3x the measured minimum", close(lb.min_shaped_width(30.0), 90.0))
check("margin is adjustable", close(lb.min_shaped_width(30.0, margin=5.0), 150.0))
try:
    lb.min_shaped_width(0.0)
    check("zero min_high rejected", False, "no exception")
except lb.LoopbackError:
    check("zero min_high rejected", True)

print("\n[15] sidecar round-trip")
tmp = tempfile.mkdtemp()
try:
    sidecar = lb.build_sidecar(
        device={"serial": 470012345, "firmware": "1.0300", "model": "T7"},
        pins={"pwm_dio": 0, "counter_dio": 18, "clock": 0},
        cable="short_jumper",
        stream={"scan_rate_actual": 1000.0, "scans_per_gate": 100},
        tests={"plumbing": {"expected": 10000, "measured": 10000, "pass": True}},
        measured={"min_high_ns": 50.0, "min_low_ns": 37.5, "min_period_ns": 87.5},
        recommendations=lb.recommend_tau(37.5, 100.0),
        timestamp_utc="2026-08-26T12:00:00Z",
    )
    check("schema stamped", sidecar["schema"] == "t7_loopback_selftest/1", sidecar["schema"])
    check("caveat travels with the recommendation",
          "730 ohm" in sidecar["recommendations"]["note"])
    check("timestamp is the one supplied, not generated",
          sidecar["timestamp_utc"] == "2026-08-26T12:00:00Z")

    path = os.path.join(tmp, "selftest.json")
    lb.write_sidecar(path, sidecar)
    back = lb.read_sidecar(path)
    check("round-trips through JSON unchanged", back == sidecar)
    with open(path, encoding="utf-8") as fh:
        check("written as valid readable JSON", json.load(fh) == sidecar)

    print("\n[16] a calibration is refused unless it matches the current setup")
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 18, "short_jumper")
    check("exact match accepted", ok and why == [], why)
    ok, why = lb.sidecar_is_applicable(sidecar, 999, 0, 18, "short_jumper")
    check("different serial refused", not ok and any("serial" in r for r in why), why)
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 16, "short_jumper")
    check("different counter pin refused", not ok and any("counter_dio" in r for r in why), why)
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 2, 18, "short_jumper")
    check("different PWM pin refused", not ok and any("pwm_dio" in r for r in why), why)
    # the case the document singles out: jumper calibration on a coax install
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 18, "production")
    check("different cable refused", not ok and any("cable" in r for r in why), why)
    stale = dict(sidecar, schema="t7_loopback_selftest/0")
    ok, why = lb.sidecar_is_applicable(stale, 470012345, 0, 18, "short_jumper")
    check("wrong schema refused", not ok and any("schema" in r for r in why), why)
    ok, why = lb.sidecar_is_applicable({}, 470012345, 0, 18, "short_jumper")
    check("empty sidecar refused", not ok and len(why) >= 4, why)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
