"""Checks for the streamed-counter core.

The arithmetic here is where a bug silently corrupts counts rather than raising,
so it is tested against hand-computed values, including the rollover cases that
only occur after minutes or hours on real hardware.

The device-facing part is driven by a fake LJM that records every write and
returns synthetic scans, so the register order and the gate bookkeeping are
covered too. Nothing here needs a LabJack.

    python tests/test_t7_stream.py
"""
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
sys.path.insert(0, DRIVER_PATH)

import t7_stream as ts  # noqa: E402

U32 = ts.U32
failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def close(a, b, tol=1e-12):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# --- fake LJM ---------------------------------------------------------------

class FakeLJM:
    """Records writes; serves scans from a queue of pre-built buffers.

    Models the register state well enough for the enable read-back to mean
    something: writes to DIO#_EF_ENABLE are remembered and read back, unless
    clock_conflict is set, which reproduces the silent failure where the write
    succeeds and the counter stays disabled.
    """

    def __init__(self, buffers=None, actual_rate=1000.0, clock_conflict=False):
        self.writes = []
        self.reads = []
        self.buffers = list(buffers or [])
        self.actual_rate = actual_rate
        self.clock_conflict = clock_conflict
        self.registers = {}
        self.started = None
        self.stopped = 0

    def eWriteName(self, handle, name, value):
        self.writes.append((name, value))
        if name.endswith("_EF_ENABLE") and self.clock_conflict and value:
            self.registers[name] = 0      # the write "succeeds" and does nothing
        else:
            self.registers[name] = value

    def eReadName(self, handle, name):
        self.reads.append(name)
        if name == "STREAM_SCANRATE_HZ_ACTUAL":
            return self.actual_rate
        return self.registers.get(name, 0.0)

    def written_names(self):
        return [w[0] for w in self.writes]

    def namesToAddresses(self, n, names):
        return ([1000 + i for i in range(len(names))], [3] * len(names))

    def eStreamStart(self, handle, scans_per_read, n_addr, scan_list, rate):
        self.started = {"scans_per_read": scans_per_read, "n_addr": n_addr, "rate": rate}
        return self.actual_rate

    def eStreamRead(self, handle):
        if not self.buffers:
            return ([], 0, 0)
        return self.buffers.pop(0)

    def eStreamStop(self, handle):
        self.stopped += 1


# a stand-in CIO_STATE reading: in range for a 4-bit port, and constant, so a
# scan list read one channel out of step shows up as a flat line rather than a
# plausible one.
GUARD_SAMPLE = 5


def build_buffer(counts, ticks):
    """Interleave into scan-list order [guard, cnt_lsw, cnt_msw, tim_lsw, tim_msw]."""
    data = []
    for c, t in zip(counts, ticks):
        data += [GUARD_SAMPLE, c % 65536, c // 65536, t % 65536, t // 65536]
    return data


def ramp(start, step, n, modulus=U32):
    return [(start + i * step) % modulus for i in range(n)]


# --- tests ------------------------------------------------------------------

print("[1] 32-bit reconstruction")
check("low half only", ts.reconstruct_u32(1234, 0) == 1234)
check("high half only", ts.reconstruct_u32(0, 1) == 65536)
check("both halves", ts.reconstruct_u32(65535, 65535) == U32 - 1)
check("mid value", ts.reconstruct_u32(5678, 42) == 5678 + 42 * 65536)

print("\n[2] wrapped differences")
check("plain difference", ts.wrapped_delta(100, 350) == 250)
check("zero difference", ts.wrapped_delta(7, 7) == 0)
# the counter wraps every ~4295 s at 1 Mcps, CORE_TIMER every 107.4 s
check("counter rollover", ts.wrapped_delta(U32 - 10, 5) == 15)
check("rollover at exactly the boundary", ts.wrapped_delta(U32 - 1, 0) == 1)
check("full-scale wrap", ts.wrapped_delta(0, U32 - 1) == U32 - 1)

print("\n[3] de-interleaving")
buf = build_buffer([10, 20], [100, 200])
chans = ts.deinterleave(buf, 5)
check("five channels out", len(chans) == 5, len(chans))
check("guard first", chans[0] == [GUARD_SAMPLE, GUARD_SAMPLE], chans[0])
check("counter LSWs", chans[1] == [10, 20], chans[1])
check("timer LSWs", chans[3] == [100, 200], chans[3])
try:
    ts.deinterleave([1, 2, 3], 4)
    check("ragged buffer rejected", False, "no exception")
except ts.StreamError:
    check("ragged buffer rejected", True)
try:
    ts.deinterleave([1, 2], 0)
    check("zero channels rejected", False, "no exception")
except ValueError:
    check("zero channels rejected", True)

print("\n[4] gate extraction, exact arithmetic")
# 101 scans at 1 kHz, counter advancing 100 per scan -> 100000 cps
counts = ramp(0, 100, 101)
ticks = ramp(0, 40000, 101)          # 40000 ticks @40 MHz = 1 ms per scan
gates, consumed = ts.gates_from_scans(counts, ticks, 100, scan_rate_actual=1000.0)
check("one complete gate from 101 scans", len(gates) == 1, len(gates))
check("consumed 100 scans", consumed == 100, consumed)
check("exact count", gates[0].counts_raw == 10000, gates[0].counts_raw)
check("exact gate length", close(gates[0].dt_s, 0.1), gates[0].dt_s)
check("rate", close(gates[0].rate_measured, 100000.0), gates[0].rate_measured)
check("no flags", gates[0].flags == (), gates[0].flags)

# 100 scans cannot make a gate: differencing needs both edges
gates0, consumed0 = ts.gates_from_scans(ramp(0, 100, 100), ramp(0, 40000, 100), 100,
                                       scan_rate_actual=1000.0)
check("100 scans yield no gate", len(gates0) == 0 and consumed0 == 0, (len(gates0), consumed0))

# two gates need 201
gates2, consumed2 = ts.gates_from_scans(ramp(0, 100, 201), ramp(0, 40000, 201), 100,
                                        scan_rate_actual=1000.0)
check("201 scans yield two gates", len(gates2) == 2, len(gates2))
check("gate indices run in order", [g.index for g in gates2] == [0, 1],
      [g.index for g in gates2])

print("\n[5] gate extraction across rollover")
# start the counter 50 counts below the wrap so it wraps mid-gate
counts_w = ramp(U32 - 50, 100, 101)
ticks_w = ramp(U32 - 40000 * 3, 40000, 101)   # timer wraps mid-gate too
gates_w, _ = ts.gates_from_scans(counts_w, ticks_w, 100, scan_rate_actual=1000.0)
check("count correct across counter wrap", gates_w[0].counts_raw == 10000,
      gates_w[0].counts_raw)
check("dt unaffected by the timer wrap -- it comes from the scan clock",
      close(gates_w[0].dt_s, 0.1), gates_w[0].dt_s)
check("the CORE_TIMER check also survives the wrap",
      close(gates_w[0].dt_check_s, 0.1), gates_w[0].dt_check_s)
check("no spurious flag on a clean wrap", gates_w[0].flags == (), gates_w[0].flags)

print("\n[6] dt comes from the scan clock; CORE_TIMER only checks it")
# CORE_TIMER says 0.2 s while the scan clock says 0.1 s -> dropped scans. The
# reported dt must stay with the scan clock, and the disagreement must be loud.
bad_ticks = ramp(0, 80000, 101)
gates_b, _ = ts.gates_from_scans(ramp(0, 100, 101), bad_ticks, 100, scan_rate_actual=1000.0)
check("mismatch flagged", "TIMING_FAULT" in gates_b[0].flags, gates_b[0].flags)
check("but dt is still the scan clock's", close(gates_b[0].dt_s, 0.1), gates_b[0].dt_s)
check("and the disagreeing value is kept for diagnosis",
      close(gates_b[0].dt_check_s, 0.2), gates_b[0].dt_check_s)
# the tolerance tightened from 1e-3 to 1e-4, so 0.05 % now flags
gates_t, _ = ts.gates_from_scans(ramp(0, 100, 101), ramp(0, 40020, 101), 100,
                                 scan_rate_actual=1000.0)
check("0.05 % exceeds the 0.01 % tolerance", "TIMING_FAULT" in gates_t[0].flags,
      gates_t[0].dt_check_s)
gates_f, _ = ts.gates_from_scans(ramp(0, 100, 101), ramp(0, 40002, 101), 100,
                                 scan_rate_actual=1000.0)
check("0.005 % is within it", gates_f[0].flags == (), gates_f[0].flags)
# a stalled CORE_TIMER is a loud check failure, never a divide-by-zero, because
# nothing divides by it any more
gates_z, _ = ts.gates_from_scans(ramp(0, 100, 101), [7] * 101, 100, scan_rate_actual=1000.0)
check("a stalled CORE_TIMER flags rather than breaking the gate",
      "TIMING_FAULT" in gates_z[0].flags, gates_z[0].flags)
check("and the rate is still computable", close(gates_z[0].rate_measured, 1e5),
      gates_z[0].rate_measured)
# the scan rate is mandatory now, because the gate is derived from it
for bad in (None, 0):
    try:
        ts.gates_from_scans(ramp(0, 100, 101), ramp(0, 40000, 101), 100,
                            scan_rate_actual=bad)
        check("scan_rate_actual=%r refused" % bad, False, "no exception")
    except ts.StreamError:
        check("scan_rate_actual=%r refused" % bad, True)
try:
    ts.gates_from_scans([1, 2], [1], 1, scan_rate_actual=1000.0)
    check("mismatched array lengths rejected", False, "no exception")
except ts.StreamError:
    check("mismatched array lengths rejected", True)
try:
    ts.gates_from_scans([1, 2], [1, 2], 0, scan_rate_actual=1000.0)
    check("zero scans_per_gate rejected", False, "no exception")
except ValueError:
    check("zero scans_per_gate rejected", True)

print("\n[6b] absolute anchors, because a difference cannot tell a wrap from a gap")
counts_a = ramp(1000, 100, 201)
ticks_a = ramp(5000, 40000, 201)
gates_a, _ = ts.gates_from_scans(counts_a, ticks_a, 100, scan_rate_actual=1000.0)
check("counter_abs is the closing scan's value",
      gates_a[0].counter_abs == counts_a[100], gates_a[0].counter_abs)
check("core_timer_abs likewise", gates_a[0].core_timer_abs == ticks_a[100],
      gates_a[0].core_timer_abs)
check("second gate closes one gate later",
      gates_a[1].counter_abs == counts_a[200], gates_a[1].counter_abs)
# contiguity is then checkable offline: this gate's count must equal the
# difference of the two anchors
check("anchors reconstruct the count",
      ts.wrapped_delta(gates_a[0].counter_abs, gates_a[1].counter_abs)
      == gates_a[1].counts_raw, gates_a[1].counts_raw)
check("they survive a wrap as raw values",
      ts.gates_from_scans(ramp(U32 - 50, 100, 101), ramp(0, 40000, 101), 100,
                          scan_rate_actual=1000.0)[0][0].counter_abs < U32)
check("and reach as_dict for logging", "counter_abs" in gates_a[0].as_dict())

print("\n[6c] a stream never differences across its own restart")
# the modulo is only valid if fewer than 2^32 counts elapsed between samples.
# Inside a running 1 kHz stream the margin is ~4 million fold; across a
# stop/start it is a silent lie, so start() drops any carried scans.
b1 = build_buffer(ramp(0, 100, 100), ramp(0, 40000, 100))
fake = FakeLJM(buffers=[(b1, 0, 0)] * 4, actual_rate=1000.0)
sc = ts.StreamCounter(fake, handle=1, scan_rate_hz=1000.0, gate_s=0.1)
sc.start()
sc.read_gates()                                   # 100 scans now carried
check("scans are carried within a session", len(sc._carry_counter) == 100,
      len(sc._carry_counter))
sc.stop()
sc.start()
check("but dropped on restart, so no gate spans the gap",
      sc._carry_counter == [] and sc._carry_timer == [],
      (len(sc._carry_counter), len(sc._carry_timer)))

print("\n[7] scans_per_gate rounding")
check("exact at 1 kHz", ts.scans_per_gate_for(0.1, 1000.0) == 100)
check("rounds, not truncates", ts.scans_per_gate_for(0.1, 999.9) == 100,
      ts.scans_per_gate_for(0.1, 999.9))
check("never zero", ts.scans_per_gate_for(1e-6, 10.0) == 1)
for bad in ((0, 1000.0), (0.1, 0)):
    try:
        ts.scans_per_gate_for(*bad)
        check("rejects %r" % (bad,), False, "no exception")
    except ValueError:
        check("rejects %r" % (bad,), True)

print("\n[7a] plan_gates: one counting time in, a gate and a gate count out")
# The invariant that makes the parameter honest: the product is exactly what was
# asked for, whatever the split, so nothing is quietly rounded away.
for T in (0.005, 0.01, 0.1, 0.25, 1.0, 3.0, 10.0, 20.0, 20.5, 25.0, 100.0, 3600.0):
    gate, n = ts.plan_gates(T, 1000.0)
    check("%g s: gate * n == T" % T, close(gate * n, T), (gate, n, gate * n))
    check("%g s: gate within the 1 s cap" % T, gate <= ts.MAX_GATE_S + 1e-12, gate)
    check("%g s: at least one gate" % T, n >= 1 and isinstance(n, int), n)

# the default, and the one worth pinning: 1 s at 1 kHz is 20 gates of 50 ms, so
# the variance diagnostic is inside its useful range rather than on the boundary
gate, n = ts.plan_gates(1.0, 1000.0)
check("1 s at 1 kHz -> 20 x 50 ms", n == 20 and close(gate, 0.05), (gate, n))
gate, n = ts.plan_gates(3.0, 1000.0)
check("3 s divides exactly, no stray extra gate",
      n == 20 and close(gate, 0.15), (gate, n))

# the target gives way to the cap, not the other way round
gate, n = ts.plan_gates(20.0, 1000.0)
check("20 s is still 20 gates, right on the cap",
      n == 20 and close(gate, 1.0), (gate, n))
gate, n = ts.plan_gates(20.5, 1000.0)
check("20.5 s takes a 21st gate rather than a 1.025 s one",
      n == 21 and gate < ts.MAX_GATE_S, (gate, n))
gate, n = ts.plan_gates(100.0, 1000.0)
check("100 s is 100 x 1 s", n == 100 and close(gate, 1.0), (gate, n))

# ...and the ten-scan floor gives way before either
gate, n = ts.plan_gates(0.1, 1000.0)
check("0.1 s cannot make 20 useful gates, so it makes 10",
      n == 10 and close(gate, 0.01), (gate, n))
gate, n = ts.plan_gates(0.005, 1000.0)
check("shorter than one ten-scan gate becomes a single short gate",
      n == 1 and close(gate, 0.005), (gate, n))
gate, n = ts.plan_gates(1e-3, 1000.0)
check("and it is not an error, because a short measurement is not wrong",
      n == 1 and close(gate, 1e-3), (gate, n))
# a faster scan rate buys back the split it was denied
gate, n = ts.plan_gates(0.1, 100000.0)
check("raising the scan rate lets 0.1 s split fully",
      n == 20 and close(gate, 0.005), (gate, n))

# the cap is the only hard constraint, so it wins when the two disagree
gate, n = ts.plan_gates(10.0, 5.0)          # ten scans would need a 2 s gate
check("a scan rate too low for ten scans still honours the 1 s cap",
      gate <= ts.MAX_GATE_S + 1e-12 and n == 10, (gate, n))

for bad in ((0.0, 1000.0), (-1.0, 1000.0), (1.0, 0.0), (1.0, -1.0)):
    try:
        ts.plan_gates(*bad)
        check("plan_gates rejects %r" % (bad,), False, "no exception")
    except ValueError:
        check("plan_gates rejects %r" % (bad,), True)

print("\n[8] dummy-sample detection")
check("counts sentinels", ts.count_dummy_samples([1.0, -9999.0, 2.0, -9999.0]) == 2)
check("clean buffer", ts.count_dummy_samples([1.0, 2.0]) == 0)

print("\n[9] scan list order is load-bearing")
names = ts.counter_scan_list(18)
check("guard channel first", names[0] == ts.GUARD_CHANNEL, names[0])
check("counter register second", names[1] == "DIO18_EF_READ_A", names[1])
check("capture immediately after counter", names[2] == "STREAM_DATA_CAPTURE_16", names[2])
check("core timer fourth", names[3] == "CORE_TIMER", names[3])
check("capture immediately after timer", names[4] == "STREAM_DATA_CAPTURE_16", names[4])
check("honours a different pin", ts.counter_scan_list(16)[1] == "DIO16_EF_READ_A")
check("one channel per scan slot", len(names) == ts.StreamCounter.N_CHANNELS, len(names))

# The guard is the whole point of LJM error 1320: it must be a register LabJack
# certifies can never return 0xFFFF. Anything else and LJM either refuses the
# stream or mislocates the dummy scans it inserts after an overflow.
NEVER_FFFF = {"FIO_STATE", "EIO_STATE", "CIO_STATE", "MIO_STATE",
              "EIO_CIO_STATE", "CIO_MIO_STATE"}
check("guard can never read 0xFFFF",
      ts.GUARD_CHANNEL in NEVER_FFFF or ts.GUARD_CHANNEL.startswith("AIN"),
      ts.GUARD_CHANNEL)
check("no 0xFFFF-capable register leads the scan list",
      not (names[0].startswith("DIO") and "_EF_READ" in names[0])
      and names[0] not in ("CORE_TIMER", "STREAM_DATA_CAPTURE_16",
                           "FIO_EIO_STATE"),
      names[0])

print("\n[10] counter configuration: clock preamble first, then disable/index/enable")
fake = FakeLJM()
sc = ts.StreamCounter(fake, handle=1, counter_dio=16)
sc.configure_counter()
check("the whole sequence, in order",
      fake.writes == [
          ("DIO_EF_CLOCK0_ENABLE", 0),
          ("DIO_EF_CLOCK1_ENABLE", 0),
          ("DIO_EF_CLOCK2_ENABLE", 0),
          ("DIO16_EF_ENABLE", 0),
          ("DIO16_EF_INDEX", 7),
          ("DIO16_EF_ENABLE", 1),
      ],
      fake.writes)
check("enable was read back to verify",
      "DIO16_EF_ENABLE" in fake.reads, fake.reads)

print("\n[11] the clock preamble is mandatory and comes first")
# Clock0's factory default is enabled and it blocks BOTH CIO0 and CIO1, so
# without this neither channel counts -- silently
fake = FakeLJM()
ts.StreamCounter(fake, handle=1, counter_dio=17).clock_preamble()
check("all three clocks disabled",
      fake.writes == [("DIO_EF_CLOCK0_ENABLE", 0), ("DIO_EF_CLOCK1_ENABLE", 0),
                      ("DIO_EF_CLOCK2_ENABLE", 0)], fake.writes)
fake = FakeLJM()
sc = ts.StreamCounter(fake, handle=1, counter_dio=17)
sc.configure_counter()
names = fake.written_names()
check("Clock0 is disabled before the counter is enabled",
      names.index("DIO_EF_CLOCK0_ENABLE") < names.index("DIO17_EF_ENABLE"), names)

print("\n[12] a clock conflict is caught, not left silent")
fake = FakeLJM(clock_conflict=True)
sc = ts.StreamCounter(fake, handle=1, counter_dio=16)
try:
    sc.configure_counter()
    check("dead counter raises CounterEnableError", False, "no exception")
except ts.CounterEnableError as exc:
    check("dead counter raises CounterEnableError", True)
    check("the message names Clock0 as the likely cause", "Clock0" in str(exc), str(exc)[:80])
# and the check can be skipped deliberately
fake = FakeLJM(clock_conflict=True)
sc = ts.StreamCounter(fake, handle=1, counter_dio=16)
sc.configure_counter(verify=False)
check("verify=False skips the read-back", "DIO16_EF_ENABLE" not in fake.reads, fake.reads)

print("\n[14] disabling one counter in isolation")
fake = FakeLJM()
sc = ts.StreamCounter(fake, handle=1, counter_dio=16)
sc.disable_counter(17)
check("disable_counter writes a bare 0", fake.writes == [("DIO17_EF_ENABLE", 0)], fake.writes)

print("\n[15] start adopts the device's actual scan rate")
fake = FakeLJM(actual_rate=999.9)
sc = ts.StreamCounter(fake, handle=1, scan_rate_hz=1000.0, gate_s=0.1)
actual = sc.start()
check("returns actual, not requested", actual == 999.9, actual)
check("requested rate was passed through", fake.started["rate"] == 1000.0, fake.started["rate"])
check("scans_per_gate from actual rate", sc.scans_per_gate == 100, sc.scans_per_gate)
check("five addresses streamed", fake.started["n_addr"] == 5, fake.started["n_addr"])

print("\n[16] falls back to the register when eStreamStart reports nothing")
class ZeroRate(FakeLJM):
    def eStreamStart(self, *a):
        FakeLJM.eStreamStart(self, *a)
        return 0.0
fake = ZeroRate(actual_rate=1000.0)
sc = ts.StreamCounter(fake, handle=1)
check("read STREAM_SCANRATE_HZ_ACTUAL", sc.start() == 1000.0 and
      "STREAM_SCANRATE_HZ_ACTUAL" in fake.reads, fake.reads)

print("\n[17] gates across successive reads, with the boundary scan carried")
b1 = build_buffer(ramp(0, 100, 100), ramp(0, 40000, 100))
b2 = build_buffer(ramp(100 * 100, 100, 100), ramp(100 * 40000, 40000, 100))
b3 = build_buffer(ramp(200 * 100, 100, 100), ramp(200 * 40000, 40000, 100))
fake = FakeLJM(buffers=[(b1, 0, 0), (b2, 0, 0), (b3, 0, 0)], actual_rate=1000.0)
sc = ts.StreamCounter(fake, handle=1, scan_rate_hz=1000.0, gate_s=0.1)
sc.start()
g1, s1 = sc.read_gates()
check("first read primes, yields no gate", len(g1) == 0, len(g1))
check("scans counted", s1["scans_read"] == 100, s1["scans_read"])
g2, _ = sc.read_gates()
check("second read yields one gate", len(g2) == 1, len(g2))
check("gate count is exact", g2[0].counts_raw == 10000, g2[0].counts_raw)
check("gate dt is exact", close(g2[0].dt_s, 0.1), g2[0].dt_s)
g3, _ = sc.read_gates()
check("third read yields one more", len(g3) == 1, len(g3))
check("indices continue across reads", g3[0].index == 1, g3[0].index)
check("count still exact after carry", g3[0].counts_raw == 10000, g3[0].counts_raw)

print("\n[18] backlog and dummy samples reach the gate flags")
bad = build_buffer(ramp(0, 100, 100), ramp(0, 40000, 100))
bad2 = build_buffer(ramp(100 * 100, 100, 100), ramp(100 * 40000, 40000, 100))
bad2[5] = -9999.0
fake = FakeLJM(buffers=[(bad, 0, 0), (bad2, 17, 3)], actual_rate=1000.0)
sc = ts.StreamCounter(fake, handle=1)
sc.start()
sc.read_gates()
gates, stats = sc.read_gates()
check("dummy sample reported", stats["dummy_samples"] == 1, stats["dummy_samples"])
check("device backlog reported", stats["device_backlog"] == 17, stats["device_backlog"])
check("LJM_DUMMY_SEEN flagged", "LJM_DUMMY_SEEN" in gates[0].flags, gates[0].flags)
check("DEVICE_BACKLOG flagged", "DEVICE_BACKLOG" in gates[0].flags, gates[0].flags)

print("\n[19] reading before start is refused")
sc = ts.StreamCounter(FakeLJM(), handle=1)
try:
    sc.read_gates()
    check("read before start raises", False, "no exception")
except ts.StreamError:
    check("read before start raises", True)

print("\n[20] context manager configures and stops")
fake = FakeLJM(buffers=[(build_buffer([0], [0]), 0, 0)], actual_rate=1000.0)
with ts.StreamCounter(fake, handle=1, counter_dio=18) as sc:
    check("counter enabled inside the block", ("DIO18_EF_ENABLE", 1) in fake.writes)
    check("stream clock source set", ("STREAM_CLOCK_SOURCE", 0) in fake.writes)
check("stream stopped on exit", fake.stopped == 1, fake.stopped)

print("\n[21] Gate carries the raw quantities for reversibility")
g = ts.Gate(3, 12345, 0.1, ["X"])
d = g.as_dict()
check("raw count preserved", d["counts_raw"] == 12345)
check("dt preserved", close(d["dt_s"], 0.1))
check("rate derived", close(d["rate_measured"], 123450.0), d["rate_measured"])
check("flags preserved", d["flags"] == ["X"], d["flags"])
check("repr is informative", "counts_raw=12345" in repr(g), repr(g))

print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
sys.exit(1 if failures else 0)
