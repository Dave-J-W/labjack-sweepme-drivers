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
import shutil
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
DRIVER_DIR = os.path.dirname(DRIVER_PATH)
DRIVER_NAME = os.path.basename(DRIVER_PATH)

CORE = 80e6
failures = []


def check(label, cond, detail=""):
    # Details here are often an excerpt of the report file, and the report uses
    # the same "  FAIL  " prefix for its own checks. Left as-is, an echoed
    # report line starts at column 0 and reads exactly like a harness verdict,
    # so a green run looks red. Collapse to one line so it cannot.
    if detail:
        detail = " ".join(str(detail).split())
        if len(detail) > 300:
            detail = detail[:300] + "..."
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + detail) if detail else ""))
    if not cond:
        failures.append(label)


class FakePWMDevice:
    """A T7 whose counter sees whatever the PWM registers say it should.

    min_high_ns / min_low_ns model the counter's real limits: an edge is only
    counted when both the high time and the gap clear them. That is what makes
    the high- and low-time ladders return a known answer.
    """

    def __init__(self, min_high_ns=0.0, min_low_ns=0.0, actual_rate=1000.0,
                 extra_edge_factor=1.0, quiescent_hz=0.0, timer_offset=0.0):
        self.min_high_ns = min_high_ns
        self.min_low_ns = min_low_ns
        self.actual_rate = actual_rate
        self.extra_edge_factor = extra_edge_factor
        # Counts arriving on the counter pin from something other than the PWM --
        # a PMT left on the terminal, or pickup. The tier-2 probe has to tell
        # this apart from the loopback, so the fake has to be able to produce it.
        self.quiescent_hz = quiescent_hz
        self.writes = []
        self.reads = []
        self.registers = {}
        self.scans_per_read = None
        self.stopped = 0
        self._count = 0.0
        self._ticks = 0.0
        self._frac = 0.0
        self._timer_epoch = None
        self._timer_offset = timer_offset

    # -- register interface --

    def eWriteName(self, handle, name, value):
        self.writes.append((name, value))
        self.registers[name] = value

    def eReadName(self, handle, name):
        self.reads.append(name)
        if name == "STREAM_SCANRATE_HZ_ACTUAL":
            return self.actual_rate
        if name == "CORE_TIMER":
            # A free-running 40 MHz counter read directly, not through the scan
            # list. Tier 1 times it against the host clock, so it has to advance
            # with real time -- and it has to wrap at 2**32 like the real one,
            # which is what makes the modular difference worth testing here.
            import time as _t
            if self._timer_epoch is None:
                self._timer_epoch = _t.time()
            elapsed = _t.time() - self._timer_epoch
            return float(int(self._timer_offset + elapsed * 40e6) % (2 ** 32))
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

    def _total_hz(self):
        """What the counter sees: the PWM, plus whatever else is on the pin."""
        return self._counted_hz() + self.quiescent_hz

    def eStreamRead(self, handle):
        hz = self._total_hz()
        per_scan = hz / self.actual_rate
        ticks_per_scan = 40e6 / self.actual_rate
        data = []
        for _ in range(self.scans_per_read):
            # leading 0 is the CIO_STATE guard channel; see t7_stream.GUARD_CHANNEL
            data += [0,
                     int(self._count) % 65536, int(self._count) // 65536 % 65536,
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
    # get_infos() fills all of these from the device; tier 1 tables them and
    # checks the model, so a bare firmware version is not enough here.
    dev.infos = {"dev_type": "T7", "SN": 470012345, "CNXN": "USB",
                 "address": 1, "HARDWARE_VERSION": 1.0,
                 "FIRMWARE_VERSION": 1.0300, "BOOTLOADER_VERSION": 0.94}
    return dev


def instrument(dev, tmpdir):
    """Capture what the driver would have told the user, and pin the report path.

    get_folder("TEMP") reaches SweepMe!'s FolderManager, which may or may not
    resolve outside the application; the report is the deliverable, so the test
    pins it somewhere known rather than depending on that.
    """
    dev.boxes = []
    dev.notes = []
    dev.message_box = lambda msg, blocking=False: dev.boxes.append(msg)
    dev._notify = lambda msg: dev.notes.append(msg)
    dev.get_folder = lambda identifier: tmpdir
    return dev


def read_report(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def main():
    try:
        from pysweepme import DeviceManager
    except ImportError as exc:
        print("SKIP: pysweepme is not installed in this interpreter (%s)" % exc)
        return 0

    mod = DeviceManager.get_driver_module(DRIVER_DIR, DRIVER_NAME)
    base = sys.modules[DRIVER_NAME + ".BaseClass"]
    lb = sys.modules[DRIVER_NAME + ".loopback_selftest"]
    st = sys.modules[DRIVER_NAME + ".selftest"]

    tmpdir = tempfile.mkdtemp(prefix="t7selftest_")

    # Shrink the wall-clock waits. On hardware the defaults are what matter; the
    # fake's CORE_TIMER advances with real time, so a short interval still
    # exercises the arithmetic -- it just measures the timebase less precisely,
    # which is why the tolerance is a module constant too.
    st.TIMEBASE_SECONDS = 0.05
    st.SUSTAINED_SECONDS = 0.05
    st.TIMEBASE_TOLERANCE = 0.60      # 50 ms of host sleep is coarse

    print("python     :", sys.version.split()[0])

    print("\n[1] three tiers, declared as actions, split by what needs cabling")
    check("all four actions declared",
          mod.Device.actions == ["run_self_test", "run_self_test_loopback",
                                 "run_self_test_loopback_full",
                                 "verify_deadtime_branch"],
          mod.Device.actions)
    for name in ("run_self_test", "run_self_test_loopback",
                 "run_self_test_loopback_full"):
        check("%s exists" % name, callable(getattr(mod.Device, name, None)))
    check("tier 1 comes first, so the cheapest button is the top one",
          mod.Device.actions[0] == "run_self_test")
    check("the selftest module loaded", mod.selftest is not None, mod.selftest_error)
    check("and recorded no load error", mod.selftest_error == "", mod.selftest_error)

    gui = mod.Device().set_GUIparameter()
    for field in ("Self-test PWM pin", "Self-test cable", "Self-test rollover in s"):
        check("declares %r" % field, field in gui)
    # the scope dropdown is retired: clicking the tier is the consent, and an
    # action takes no arguments so there is no other way to obtain it
    check("the scope dropdown is gone", "Self-test scope" not in gui, sorted(gui))
    check("and so is its option map", not hasattr(mod, "SCOPE_OPTIONS"))
    check("PWM pins are the five T7 can do",
          gui["Self-test PWM pin"] == ["FIO0", "FIO2", "FIO3", "FIO4", "FIO5"],
          gui["Self-test PWM pin"])
    check("FIO0 is the default", gui["Self-test PWM pin"][0] == "FIO0")
    check("rollover defaults past the 107 s CORE_TIMER wrap",
          gui["Self-test rollover in s"] > lb.CORE_TIMER_WRAP_S,
          gui["Self-test rollover in s"])
    check("cable choice exists for the sidecar rule",
          gui["Self-test cable"] == ["short_jumper", "production"],
          gui["Self-test cable"])

    print("\n[2] tier 1 needs no cabling, and proves the chain against CORE_TIMER")
    fake = FakePWMDevice()
    dev = instrument(make_device(mod, base, fake), tmpdir)
    report, path = st.run_tier1(dev)
    check("it completed without raising", report.checks > 0, report.checks)
    check("every check passed", not report.failures, report.failures[:4])
    check("and there were enough of them to mean something", report.checks >= 15,
          report.checks)
    check("a report file was written", bool(path) and os.path.exists(path), path)
    text = read_report(path)
    for section in ("device and firmware", "state found on entry",
                    "clock preamble takes effect", "counter enable and stream start",
                    "timebase", "32-bit reconstruction", "gate length",
                    "sustained read", "quiescent count rate", "gate plan",
                    "what tier 1 does not cover", "restore"):
        check("report has the %r section" % section, section in text, section)
    check("the timebase was measured against the host clock",
          "40 MHz" in text and "MHz (nominal" in text, "not reported")
    check("sections were announced to the user as they ran",
          len(dev.notes) >= 10, len(dev.notes))

    # the whole point of tier 1: it must not touch an output pin, because FIO0
    # may be wired to apparatus
    check("tier 1 never enabled the PWM pin",
          not any(n == "DIO0_EF_ENABLE" and v for n, v in fake.writes),
          [w for w in fake.writes if w[0] == "DIO0_EF_ENABLE"])
    check("tier 1 never wrote a PWM config",
          not any(n.startswith("DIO0_EF_CONFIG") for n, _ in fake.writes),
          [w for w in fake.writes if w[0].startswith("DIO0_EF_CONFIG")])
    check("and says so in the report", "PWM pin was never touched" in text)
    check("it left all clocks disabled",
          all(fake.registers.get("DIO_EF_CLOCK%d_ENABLE" % c) == 0 for c in (0, 1, 2)),
          [fake.registers.get("DIO_EF_CLOCK%d_ENABLE" % c) for c in (0, 1, 2)])
    check("and no counter enabled",
          all(fake.registers.get("DIO%d_EF_ENABLE" % d) == 0 for d in (16, 17)),
          [fake.registers.get("DIO%d_EF_ENABLE" % d) for d in (16, 17)])
    check("and stopped its stream", fake.stopped >= 1, fake.stopped)

    print("\n[2a] tier 1 names the factory-default trap when it finds it")
    # Clock0 enabled on entry blocks BOTH CIO0 and CIO1 and is the T7 default,
    # so finding it is worth saying rather than silently fixing
    trapped = FakePWMDevice()
    trapped.registers["DIO_EF_CLOCK0_ENABLE"] = 1
    dev = instrument(make_device(mod, base, trapped), tmpdir)
    report, path = st.run_tier1(dev)
    text = read_report(path)
    check("Clock0 found enabled is reported", "Clock0 was enabled on entry" in text)
    check("and explains the consequence", "blocks BOTH CIO0 and CIO1" in text)
    check("but it is not treated as a failure -- the preamble fixes it",
          not any("Clock0" in f for f in report.failures), report.failures[:3])
    check("and the preamble still read back clean",
          trapped.registers.get("DIO_EF_CLOCK0_ENABLE") == 0)

    print("\n[2b] tier 1 reports a quiescent rate rather than demanding zero")
    warm = FakePWMDevice(quiescent_hz=5000.0)
    dev = instrument(make_device(mod, base, warm), tmpdir)
    report, path = st.run_tier1(dev)
    text = read_report(path)
    check("the rate is measured and reported", "cps on DIO16" in text)
    check("a high rate is not a failure", not report.failures, report.failures[:4])
    check("but it is called out as something to fix before tier 2",
          "disconnect the PMT from the counter terminal" in text, text[-500:])

    print("\n[3] the tiers refuse when they should")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod))
    dev.handle = None
    check("no connection is refused",
          "open connection" in st._refuse_if_busy(dev),
          st._refuse_if_busy(dev))

    fake = FakePWMDevice()
    dev = instrument(make_device(mod, base, fake), tmpdir)
    dev.initialize()
    dev.configure()                      # a measurement is now running
    check("a configured measurement is refused",
          "stop the sequencer" in st._refuse_if_busy(dev), st._refuse_if_busy(dev))
    dev.unconfigure()
    check("and allowed again once it is torn down", st._refuse_if_busy(dev) == "",
          st._refuse_if_busy(dev))

    # is_run_stopped() means "the user asked to stop", not "a run is active", so
    # only True may refuse -- otherwise every click on an idle device would
    dev.is_run_stopped = lambda: True
    check("a stop in progress is refused",
          "being stopped" in st._refuse_if_busy(dev), st._refuse_if_busy(dev))
    dev.is_run_stopped = lambda: False
    check("but an idle device is not", st._refuse_if_busy(dev) == "",
          st._refuse_if_busy(dev))

    # the PWM pin and the counter pin cannot be the same, and only the loopback
    # tiers care
    same = instrument(make_device(mod, base, FakePWMDevice()), tmpdir)
    same.selftest_pwm_dio = same.channel_spec["counter_dio"]
    check("tier 1 does not care about the PWM pin",
          st._refuse_if_busy(same, needs_pwm_pin=False) == "")
    check("but the loopback tiers refuse a pin clash",
          "different" in st._refuse_if_busy(same, needs_pwm_pin=True),
          st._refuse_if_busy(same, needs_pwm_pin=True))

    print("\n[4] tier 2 probes for the jumper instead of asking")
    # nothing counts at any geometry: the jumper is not there
    dead = FakePWMDevice(min_high_ns=1e9)
    dev = instrument(make_device(mod, base, dead), tmpdir)
    report, path = st.run_tier2(dev)
    check("it stops rather than running the ladders", report.aborted, report.aborted)
    text = read_report(path)
    check("the probe is what failed",
          any("jumper is present" in f for f in report.failures), report.failures)
    check("it names both pins to join", "FIO0 to DIO16" in text, text[-400:])
    check("and says nothing else was changed", "STOPPED, and nothing else" in text)
    check("the user was told, with the numbers", dev.boxes and "jumper" in dev.boxes[0],
          dev.boxes[:1])
    check("no ladder ran", "width ladders" not in text)
    check("and it still left the device safe",
          dead.registers.get("DIO0_EF_ENABLE") == 0
          and all(dead.registers.get("DIO_EF_CLOCK%d_ENABLE" % c) == 0
                  for c in (0, 1, 2)),
          dead.registers.get("DIO0_EF_ENABLE"))

    print("\n[4a] a PMT on the terminal is not mistaken for the jumper")
    # This is why the probe compares PWM-off against PWM-on rather than looking
    # for any counts at all: a detector left connected produces plenty.
    pmt_only = FakePWMDevice(min_high_ns=1e9, quiescent_hz=100000.0)
    dev = instrument(make_device(mod, base, pmt_only), tmpdir)
    report, path = st.run_tier2(dev)
    text = read_report(path)
    check("counts alone do not satisfy the probe", report.aborted, report.aborted)
    check("and the report says where they came from",
          "PMT or pickup on the counter terminal" in text, text[-600:])

    print("\n[5] tier 2 on a healthy chain")
    fake = FakePWMDevice()
    dev = instrument(make_device(mod, base, fake), tmpdir)
    report, path = st.run_tier2(dev)
    check("it passed", not report.failures, report.failures[:4])
    check("not aborted", not report.aborted)
    text = read_report(path)
    check("the jumper probe passed", "the jumper is present" in text)
    check("plumbing counted the exact integer", "measured 10000" in text, text[-900:])
    check("and says why the tolerance is two-sided",
          "negative dead time" in text)
    check("gate scaling was checked", "gate scaling holds" in text)
    check("the PWM was driven this time",
          any(n == "DIO0_EF_CONFIG_A" for n, _ in fake.writes), "no PWM config")
    check("and warns that FIO0 is driven as an output",
          "driven as an output" in text)
    check("PWM disabled on the way out", fake.registers.get("DIO0_EF_ENABLE") == 0)
    check("counter disabled on the way out", fake.registers.get("DIO16_EF_ENABLE") == 0)
    check("clocks disabled on the way out",
          all(fake.registers.get("DIO_EF_CLOCK%d_ENABLE" % c) == 0 for c in (0, 1, 2)))
    check("and it reminds you to restore the cabling",
          "Remove the jumper and reconnect the PMT" in text)
    check("tier 2 does not run the ladders", "width ladders" not in text)

    print("\n[6] the sidecar tier 2 wrote")
    spath = os.path.join(DRIVER_PATH, "loopback_selftest_A_H8259.json")
    check("written where expected", os.path.exists(spath), spath)
    with open(spath, encoding="utf-8") as fh:
        sidecar = json.load(fh)
    check("schema stamped", sidecar["schema"] == "t7_loopback_selftest/1")
    check("records the pin pair and clock",
          sidecar["pins"] == {"pwm_dio": 0, "counter_dio": 16, "clock": 2},
          sidecar["pins"])
    check("records the cable, for the applicability rule",
          sidecar["cable"] == "short_jumper", sidecar["cable"])
    check("pins the reference gate, not the measurement's",
          sidecar["stream"]["gate_s"] == st.REFERENCE_GATE_S, sidecar["stream"])
    check("records the firmware it ran against",
          sidecar["device"]["firmware"] == 1.0300, sidecar["device"])
    check("carries the source-impedance caveat",
          "730 ohm" in sidecar["recommendations"]["note"])
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 16, "short_jumper")
    check("applicable to the setup that produced it", ok, why)
    ok, why = lb.sidecar_is_applicable(sidecar, 470012345, 0, 16, "production")
    check("but not to a different cable", not ok, why)

    print("\n[7] tier 3 runs the ladders and judges the result")
    # a counter that needs 100 ns high and 50 ns of gap
    limited = FakePWMDevice(min_high_ns=100.0, min_low_ns=50.0)
    dev = instrument(make_device(mod, base, limited), tmpdir)
    report, path = st.run_tier3(dev)
    text = read_report(path)
    check("min_high recovered as 100 ns", "min_high_ns" in text and "100.0 ns" in text,
          text[-800:])
    check("min_low recovered as 50 ns", "50.0 ns" in text, text[-800:])
    check("the rollover section ran", "CORE_TIMER rollover" in text)
    check("the ladder section ran", "width ladders" in text)
    check("the impedance caveat travels with the numbers", "730 ohm" in text)

    # min_low = 50 ns is the case the docs call out: barely better than the
    # a-priori band. The verdict has to say so rather than just reporting numbers.
    check("a tau verdict is given", "a-priori" in text, text[-800:])
    check("50 ns is judged marginal, not a win",
          "marginally better" in text or "Only marginally" in text, text[-800:])

    print("\n[7a] a jumper too slow to be worth calibrating is refused")
    slow = FakePWMDevice(min_high_ns=100.0, min_low_ns=400.0)
    dev = instrument(make_device(mod, base, slow), tmpdir)
    report, path = st.run_tier3(dev)
    text = read_report(path)
    check("the band is called out as worse than not calibrating",
          "WORSE THAN NOT CALIBRATING" in text, text[-700:])
    check("and it counts as a failure",
          any("a-priori" in f for f in report.failures), report.failures)
    check("with the remedy named", "Shorten the jumper" in text)

    print("\n[8] ringing shows up as extra edges")
    ringing = FakePWMDevice(extra_edge_factor=1.05)
    dev = instrument(make_device(mod, base, ringing), tmpdir)
    report, path = st.run_tier3(dev)
    text = read_report(path)
    check("extra edges reported", "extra edges" in text, text[-600:])
    check("and counted as a failure",
          any("extra edges" in f for f in report.failures), report.failures)
    with open(spath, encoding="utf-8") as fh:
        sidecar = json.load(fh)
    check("recorded in the sidecar too",
          sidecar["tests"]["extra_edges"]["pass"] is False,
          sidecar["tests"]["extra_edges"])

    print("\n[9] channel B is tested on CIO1 with Clock1")
    fakeb = FakePWMDevice()
    dev = instrument(make_device(mod, base, fakeb, Channel="B_R7154_590A",
                                 **{"Shaping time in us": "0.5"}), tmpdir)
    report, path = st.run_tier2(dev)
    check("it passed on channel B", not report.failures, report.failures[:4])
    text = read_report(path)
    check("the clock inverts: CIO1 takes Clock1", "Clock1" in text, text[:900])
    check("counter was CIO1", any(n == "DIO17_EF_INDEX" for n, _ in fakeb.writes))
    bpath = os.path.join(DRIVER_PATH, "loopback_selftest_B_R7154_590A.json")
    with open(bpath, encoding="utf-8") as fh:
        sb = json.load(fh)
    check("sidecar records Clock1 for CIO1",
          sb["pins"] == {"pwm_dio": 0, "counter_dio": 17, "clock": 1}, sb["pins"])

    print("\n[10] the action wrappers never raise, whatever happens")
    # An action can be clicked in any state and must report rather than throw.
    for action in ("run_self_test", "run_self_test_loopback",
                   "run_self_test_loopback_full"):
        dev = instrument(make_device(mod, base, FakePWMDevice()), tmpdir)
        try:
            getattr(dev, action)()
            check("%s returned normally" % action, True)
        except Exception as exc:  # noqa: BLE001
            check("%s returned normally" % action, False, "%r" % exc)
        check("  and told the user something", bool(dev.boxes), dev.boxes[:1])
        check("  with a pass count in it", "checks passed" in (dev.boxes or [""])[0],
              (dev.boxes or [""])[0][:80])

    # a device with no connection at all: the refusal must reach the user as a
    # message, not an exception
    dev = instrument(mod.Device(), tmpdir)
    dev.get_GUIparameter(gui_params(mod))
    dev.handle = None
    try:
        dev.run_self_test()
        check("an unconnected device is told, not raised at", True)
    except Exception as exc:  # noqa: BLE001
        check("an unconnected device is told, not raised at", False, "%r" % exc)
    check("  and the message says what to do",
          dev.boxes and "run one point first" in dev.boxes[0], dev.boxes[:1])

    # a broken selftest module must cost three buttons, not the driver
    dev = instrument(make_device(mod, base, FakePWMDevice()), tmpdir)
    saved_module, saved_error = mod.selftest, mod.selftest_error
    mod.selftest, mod.selftest_error = None, "simulated import failure"
    try:
        dev.run_self_test()
        check("a missing selftest module degrades to a message", True)
    except Exception as exc:  # noqa: BLE001
        check("a missing selftest module degrades to a message", False, "%r" % exc)
    check("  naming the cause and the file",
          dev.boxes and "simulated import failure" in dev.boxes[0]
          and "selftest.py" in dev.boxes[0], dev.boxes[:1])
    mod.selftest, mod.selftest_error = saved_module, saved_error

    print("\n[11] the report keeps the reason when it cannot be written")
    dev = instrument(make_device(mod, base, FakePWMDevice()), tmpdir)
    dev.get_folder = lambda identifier: os.path.join(tmpdir, "no", "such", "dir")
    report, path = st.run_tier1(dev)
    check("no path is returned", path == "", path)
    check("but the reason is kept", report.write_error, report.write_error)
    check("and the checks still ran", report.checks > 0, report.checks)

    print("\n[12] end-of-run tests: ticked in the GUI, run in deinitialize()")
    labels = [entry[0] for entry in mod.Device.END_OF_RUN_TESTS]
    gui = mod.Device().set_GUIparameter()
    check("all three tiers are GUI checkboxes, unticked by default",
          len(labels) == 3 and all(gui.get(label) is False for label in labels), labels)

    def after_a_run(fake, **ticked):
        """A device as unconfigure() leaves it: handle open, stream torn down."""
        dev = instrument(make_device(mod, base, fake, **ticked), tmpdir)
        dev.is_run_stopped = lambda: False
        check("  (precondition: no stream is left configured)", dev.stream is None)
        return dev

    fake = FakePWMDevice()
    dev = after_a_run(fake)
    dev.deinitialize()
    check("nothing ticked: deinitialize() writes and shows nothing",
          fake.writes == [] and dev.boxes == [], (fake.writes[:3], dev.boxes))

    fake = FakePWMDevice()
    dev = after_a_run(fake, **{labels[0]: True})
    dev.deinitialize()
    check("tier 1 runs in deinitialize() and reports a pass count",
          len(dev.boxes) == 1 and "self-test tier 1" in dev.boxes[0]
          and "checks passed" in dev.boxes[0] and "Failed:" not in dev.boxes[0],
          dev.boxes)

    dev = after_a_run(FakePWMDevice(), **{labels[2]: True, labels[0]: True,
                                          labels[1]: True})
    dev.deinitialize()
    tiers = [b.split(":")[0] for b in dev.boxes if "checks passed" in b]
    check("all ticked: they run in tier order",
          tiers == ["LJ Counter self-test tier 1", "LJ Counter self-test tier 2",
                    "LJ Counter self-test tier 3"], tiers)

    dev = after_a_run(FakePWMDevice(min_high_ns=1e9), **{labels[1]: True})
    try:
        dev.deinitialize()
        raised = ""
    except Exception as exc:  # noqa: BLE001
        raised = repr(exc)
    check("a failing end-of-run tier does not raise", raised == "", raised)
    check("  and its failure is in the summary",
          dev.boxes and "Failed:" in dev.boxes[-1], dev.boxes[-1:])

    fake = FakePWMDevice()
    dev = after_a_run(fake, **{labels[0]: True, labels[1]: True})
    dev.is_run_stopped = lambda: True
    dev.deinitialize()
    check("a stopped run skips the end-of-run tests",
          dev.boxes == [] and fake.writes == [], (fake.writes[:3], dev.boxes))

    dev = after_a_run(FakePWMDevice(), **{labels[0]: True})
    dev.stream = object()      # deinitialize() before unconfigure(): must not happen
    dev.deinitialize()
    check("the busy refusal still applies to an end-of-run tier",
          dev.boxes and "stop the sequencer" in dev.boxes[0], dev.boxes)

    # tidy up the artifacts this test wrote
    for p in (spath, bpath):
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
