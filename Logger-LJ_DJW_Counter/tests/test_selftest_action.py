"""Drive the loopback self-test action against a fake device.

The fake PWM is honest: it works out how many edges a real T7 would produce for
the ROLL and CONFIG_A last written, and serves that many counts per scan. So the
ladders actually exercise the pass/fail logic rather than always agreeing, and a
configurable minimum countable width lets the width sweep be tested for a known
answer.

Needs pysweepme and numpy. Skips cleanly without them.

    python tests/test_selftest_action.py
"""
import json
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
DRIVER_DIR = os.path.dirname(DRIVER_PATH)
DRIVER_NAME = os.path.basename(DRIVER_PATH)

CORE = 80e6
failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


class FakePWMDevice:
    """A T7 whose counter sees whatever the PWM registers say it should.

    min_high_ns / min_low_ns model the counter's real limits: an edge is only
    counted when both the high time and the gap clear them. That is what makes
    the high- and low-time ladders return a known answer.
    """

    def __init__(self, min_high_ns=0.0, min_low_ns=0.0, actual_rate=1000.0,
                 extra_edge_factor=1.0):
        self.min_high_ns = min_high_ns
        self.min_low_ns = min_low_ns
        self.actual_rate = actual_rate
        self.extra_edge_factor = extra_edge_factor
        self.writes = []
        self.reads = []
        self.registers = {}
        self.scans_per_read = None
        self.stopped = 0
        self._count = 0.0
        self._ticks = 0.0
        self._frac = 0.0

    # -- register interface --

    def eWriteName(self, handle, name, value):
        self.writes.append((name, value))
        self.registers[name] = value

    def eReadName(self, handle, name):
        self.reads.append(name)
        if name == "STREAM_SCANRATE_HZ_ACTUAL":
            return self.actual_rate
        return self.registers.get(name, 0.0)

    def namesToAddresses(self, n, names):
        return ([1000 + i for i in range(len(names))], [3] * len(names))

    def eStreamStart(self, handle, scans_per_read, n_addr, scan_list, rate):
        self.scans_per_read = scans_per_read
        return self.actual_rate

    def eStreamStop(self, handle):
        self.stopped += 1

    # -- what the counter would actually see --

    def _counted_hz(self):
        clock = None
        for c in (0, 1, 2):
            if self.registers.get("DIO_EF_CLOCK%d_ENABLE" % c):
                clock = c
        if clock is None:
            return 0.0          # every clock disabled: PWM cannot run
        roll = self.registers.get("DIO_EF_CLOCK%d_ROLL_VALUE" % clock, 0)
        divisor = self.registers.get("DIO_EF_CLOCK%d_DIVISOR" % clock, 1) or 1
        pwm_on = any(self.registers.get("DIO%d_EF_ENABLE" % p) for p in (0, 2, 3, 4, 5))
        if not roll or not pwm_on:
            return 0.0
        config_a = 0
        for p in (0, 2, 3, 4, 5):
            if self.registers.get("DIO%d_EF_ENABLE" % p):
                config_a = self.registers.get("DIO%d_EF_CONFIG_A" % p, 0)
        tick_ns = divisor / CORE * 1e9
        high_ns = config_a * tick_ns
        low_ns = (roll - config_a) * tick_ns
        if high_ns < self.min_high_ns or low_ns < self.min_low_ns:
            return 0.0          # edges not registered at this geometry
        return CORE / (divisor * roll) * self.extra_edge_factor

    def eStreamRead(self, handle):
        hz = self._counted_hz()
        per_scan = hz / self.actual_rate
        ticks_per_scan = 40e6 / self.actual_rate
        data = []
        for _ in range(self.scans_per_read):
            data += [int(self._count) % 65536, int(self._count) // 65536 % 65536,
                     int(self._ticks) % 65536, int(self._ticks) // 65536 % 65536]
            self._frac += per_scan
            whole = int(self._frac)
            self._count += whole
            self._frac -= whole
            self._ticks += ticks_per_scan
        return (data, 0, 0)


def gui_params(mod, **overrides):
    dev = mod.Device()
    params = dict(dev.set_GUIparameter())
    for key, value in list(params.items()):
        if isinstance(value, list):
            params[key] = value[0]
    params["Port"] = "T7:SN470012345"
    # The self-test reuses the measurement's gate, so pin it explicitly rather
    # than letting simple mode derive one: what is under test here is the
    # loopback, not the gate planner.
    params["Simple mode"] = False
    # the fake serves reads instantly, so a real 210 s rollover loop would
    # just spin. The duration is a GUI parameter precisely so it can be cut.
    params["Self-test rollover in s"] = 0.2
    params.update(overrides)
    return params


def make_device(mod, base, fake, **overrides):
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, **overrides))
    base.ljm = fake
    dev.handle = 1
    dev.dev_type = "T7"      # normally set by connect()
    dev.infos = {"FIRMWARE_VERSION": 1.0300}
    return dev


def main():
    try:
        from pysweepme import DeviceManager
    except ImportError as exc:
        print("SKIP: pysweepme is not installed in this interpreter (%s)" % exc)
        return 0

    mod = DeviceManager.get_driver_module(DRIVER_DIR, DRIVER_NAME)
    base = sys.modules[DRIVER_NAME + ".BaseClass"]
    lb = sys.modules[DRIVER_NAME + ".loopback_selftest"]

    print("python     :", sys.version.split()[0])

    print("\n[1] the action is declared, and its GUI options exist")
    check("declared as a SweepMe! action",
          mod.Device.actions == ["run_loopback_selftest", "verify_deadtime_branch"],
          mod.Device.actions)
    check("the method exists", callable(mod.Device.run_loopback_selftest))
    gui = mod.Device().set_GUIparameter()
    for field in ("Self-test PWM pin", "Self-test scope", "Self-test cable"):
        check("declares %r" % field, field in gui)
    check("PWM pins are the five T7 can do",
          gui["Self-test PWM pin"] == ["FIO0", "FIO2", "FIO3", "FIO4", "FIO5"],
          gui["Self-test PWM pin"])
    check("FIO0 is the default", gui["Self-test PWM pin"][0] == "FIO0")
    check("scope labels state their runtime",
          all("(~" in s for s in gui["Self-test scope"]), gui["Self-test scope"])
    check("the quick scope is the default",
          lb.SCOPE_QUICK == mod.SCOPE_OPTIONS[gui["Self-test scope"][0]])
    check("rollover duration is settable",
          "Self-test rollover in s" in gui, sorted(gui))
    check("and defaults past the 107 s CORE_TIMER wrap",
          gui["Self-test rollover in s"] > lb.CORE_TIMER_WRAP_S,
          gui["Self-test rollover in s"])
    check("cable choice exists for the sidecar rule",
          gui["Self-test cable"] == ["short_jumper", "production"],
          gui["Self-test cable"])

    print("\n[2] it refuses to run when it should")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod))
    dev.handle = None
    try:
        dev.run_loopback_selftest()
        check("refuses without a connection", False, "no exception")
    except RuntimeError as exc:
        check("refuses without a connection", "open connection" in str(exc))

    fake = FakePWMDevice()
    dev = make_device(mod, base, fake)
    dev.initialize()
    dev.configure()                      # a measurement is now running
    try:
        dev.run_loopback_selftest()
        check("refuses while a measurement is configured", False, "no exception")
    except RuntimeError as exc:
        check("refuses while a measurement is configured", "concurrently" in str(exc))
    dev.unconfigure()

    # the other channel's counter still enabled: the test's clock would kill it
    fake2 = FakePWMDevice()
    fake2.registers["DIO17_EF_ENABLE"] = 1
    dev2 = make_device(mod, base, fake2)
    try:
        dev2.run_loopback_selftest()
        check("refuses while the other counter is enabled", False, "no exception")
    except lb.LoopbackError as exc:
        check("refuses while the other counter is enabled", "DIO17" in str(exc),
              str(exc)[:70])

    print("\n[3] quick scope on a healthy chain")
    fake = FakePWMDevice()
    dev = make_device(mod, base, fake)
    summary = dev.run_loopback_selftest()
    check("reports PASS", "self-test PASS" in summary, summary[:80])
    check("plumbing counted 10000", "10000/10000" in summary, summary[:120])
    check("names the sidecar it wrote", ".json" in summary)
    # channel A resolves to CIO0, which must be tested with Clock2
    check("used Clock2 for CIO0", fake.registers.get("DIO_EF_CLOCK2_ENABLE") == 0,
          "clock left disabled after teardown")
    check("PWM was driven on FIO0",
          any(n == "DIO0_EF_CONFIG_A" for n, _ in fake.writes), "no PWM config")
    check("PWM disabled on the way out", fake.registers.get("DIO0_EF_ENABLE") == 0,
          fake.registers.get("DIO0_EF_ENABLE"))
    check("counter disabled on the way out", fake.registers.get("DIO16_EF_ENABLE") == 0,
          fake.registers.get("DIO16_EF_ENABLE"))
    check("all clocks disabled on the way out",
          all(fake.registers.get("DIO_EF_CLOCK%d_ENABLE" % c) == 0 for c in (0, 1, 2)),
          [fake.registers.get("DIO_EF_CLOCK%d_ENABLE" % c) for c in (0, 1, 2)])
    check("stream stopped", fake.stopped >= 1, fake.stopped)

    print("\n[4] the sidecar it wrote")
    path = os.path.join(DRIVER_PATH, "loopback_selftest_A_H8259.json")
    check("written where expected", os.path.exists(path), path)
    with open(path, encoding="utf-8") as fh:
        sidecar = json.load(fh)
    check("schema stamped", sidecar["schema"] == "t7_loopback_selftest/1")
    check("records the pin pair and clock",
          sidecar["pins"] == {"pwm_dio": 0, "counter_dio": 16, "clock": 2},
          sidecar["pins"])
    check("records the cable, for the applicability rule",
          sidecar["cable"] == "short_jumper", sidecar["cable"])
    check("records the actual scan rate",
          sidecar["stream"]["scan_rate_actual"] == 1000.0, sidecar["stream"])
    check("carries the source-impedance caveat",
          "730 ohm" in sidecar["recommendations"]["note"])
    check("plumbing result stored", sidecar["tests"]["plumbing"]["pass"] is True)
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 16, "short_jumper")
    check("applicable to the setup that produced it", ok, why)
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 16, "production")
    check("but not to a different cable", not ok, why)

    print("\n[5] a broken chain is diagnosed, not just failed")
    # nothing counted: the classic missing jumper or clock conflict
    dead = FakePWMDevice(min_high_ns=1e9)      # no geometry can satisfy this
    dev = make_device(mod, base, dead)
    summary = dev.run_loopback_selftest()
    check("reports FAIL", "self-test FAIL" in summary, summary[:80])
    check("diagnoses a missing jumper or clock conflict",
          "jumper missing" in summary or "clock conflict" in summary, summary[:200])

    print("\n[6] the width ladders find a known minimum")
    # a counter that needs 100 ns high and 50 ns of gap
    limited = FakePWMDevice(min_high_ns=100.0, min_low_ns=50.0)
    dev = make_device(mod, base, limited,
                      **{"Self-test scope": "and width ladders (~5 min)"})
    summary = dev.run_loopback_selftest()
    check("min_high recovered as 100 ns", "min_high_ns = 100.0 ns" in summary,
          summary[-220:])
    check("min_low recovered as 50 ns", "min_low_ns = 50.0 ns" in summary,
          summary[-220:])
    check("and a min_period is reported", "min_period_ns" in summary, summary[-220:])

    path = os.path.join(DRIVER_PATH, "loopback_selftest_A_H8259.json")
    with open(path, encoding="utf-8") as fh:
        sidecar = json.load(fh)
    check("measured values in the sidecar",
          sidecar["measured"]["min_high_ns"] == 100.0, sidecar["measured"])
    # tau seeded from min_low: 30 ns H8259 pulse + 50 ns re-arm + discriminator
    rec = sidecar["recommendations"]
    check("tau recommendation derived from min_low",
          abs(rec["tau_nom_s"] - 100e-9) < 1e-12, rec.get("tau_nom_s"))
    check("tau_min keeps the synchroniser floor",
          abs(rec["tau_min_s"] - 65e-9) < 1e-12, rec.get("tau_min_s"))

    print("\n[7] ringing shows up as extra edges")
    ringing = FakePWMDevice(extra_edge_factor=1.05)
    dev = make_device(mod, base, ringing,
                      **{"Self-test scope": "and width ladders (~5 min)"})
    dev.run_loopback_selftest()
    with open(path, encoding="utf-8") as fh:
        sidecar = json.load(fh)
    check("extra edges detected", sidecar["tests"]["extra_edges"]["count"] > 0,
          sidecar["tests"]["extra_edges"])
    check("and flagged as a failure", sidecar["tests"]["extra_edges"]["pass"] is False)
    check("with the ratio recorded",
          sidecar["tests"]["extra_edges"]["max_ratio"] > 1.0,
          sidecar["tests"]["extra_edges"]["max_ratio"])

    print("\n[8] channel B uses Clock1, and only needs the acquisition check")
    fakeb = FakePWMDevice()
    dev = make_device(mod, base, fakeb, Channel="B_R7154_590A",
                      **{"Shaping time in us": "0.5"})
    summary = dev.run_loopback_selftest()
    check("passes on channel B", "self-test PASS" in summary, summary[:80])
    check("counter was CIO1", any(n == "DIO17_EF_INDEX" for n, _ in fakeb.writes))
    bpath = os.path.join(DRIVER_PATH, "loopback_selftest_B_R7154_590A.json")
    with open(bpath, encoding="utf-8") as fh:
        sb = json.load(fh)
    check("sidecar records Clock1 for CIO1",
          sb["pins"] == {"pwm_dio": 0, "counter_dio": 17, "clock": 1}, sb["pins"])

    # tidy up the artifacts this test wrote
    for p in (path, bpath):
        if os.path.exists(p):
            os.remove(p)

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
