"""Drive the two ADC self-test tiers against a fake T-series device.

The fake is honest about the two things the tiers actually rest on. Its
internally grounded channel returns noise whose amplitude falls with the
resolution index, and reads take longer at a higher index -- so the tier-1 noise
section exercises real pass/fail logic rather than always agreeing. Its DACs are
optionally wired to AIN0/AIN1 with a settable gain and offset, so the tier-2
ladder can be given a known fault and checked for catching it.

Needs pysweepme and numpy. Skips cleanly without them.

    python tests/test_selftest_action.py
"""
import os
import shutil
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
DRIVER_DIR = os.path.dirname(DRIVER_PATH)
DRIVER_NAME = os.path.basename(DRIVER_PATH)

failures = []


def check(label, cond, detail=""):
    # Report excerpts use the same "  FAIL  " prefix this harness does, so an
    # echoed line starting at column 0 would read as a harness verdict and make
    # a green run look red. Collapse details to one line.
    if detail:
        detail = " ".join(str(detail).split())
        if len(detail) > 300:
            detail = detail[:300] + "..."
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + detail) if detail else ""))
    if not cond:
        failures.append(label)


class FakeADC:
    """A T-series whose AIN readings follow its registers.

    loopback: which DACs are jumpered to which AIN. {} means no cable at all.
    gain / offset: applied to the looped-back voltage, so a known converter
    fault can be injected and the ladder checked for noticing it.
    noise_at: LSB-scale noise by resolution index, so the tier-1 noise section
    has something real to measure.
    """

    def __init__(self, loopback=None, gain=1.0, offset=0.0, die_k=305.0,
                 model="T7", floating_v=1.234, honour_range=True):
        self.loopback = {"DAC0": "AIN0", "DAC1": "AIN1"} if loopback is None else loopback
        self.gain = gain
        self.offset = offset
        self.die_k = die_k
        self.model = model
        # What an unconnected AIN input sits at. Deliberately a plausible-looking
        # voltage rather than zero: a floating input can read like a real signal,
        # which is exactly why the probe steps the DAC instead of trusting one
        # reading.
        self.floating_v = floating_v
        self.honour_range = honour_range
        self.writes = []
        self.reads = []
        self.registers = {}
        self._seed = 12345

    # -- a cheap deterministic PRNG, so runs are reproducible --
    def _noise(self, scale):
        self._seed = (1103515245 * self._seed + 12345) % (2 ** 31)
        return ((self._seed / (2 ** 31)) - 0.5) * 2.0 * scale

    def _resolution(self, ain):
        return int(self.registers.get(ain + "_RESOLUTION_INDEX", 1) or 1)

    def _noise_scale(self, ain):
        # Halves per resolution index step, which is the right shape: more
        # averaging, less noise.
        return 3e-4 / (2 ** (self._resolution(ain) - 1))

    def _value_of(self, name):
        if name == "TEMPERATURE_DEVICE_K":
            return self.die_k
        # Config registers must be answered before the voltage branch below --
        # AIN0_RANGE also startswith("AIN"), and answering it with a voltage made
        # every read-back and every restore look wrong.
        if name.startswith("AIN") and any(
                name.endswith(suffix) or "_EF_" in name
                for suffix in ("_RANGE", "_RESOLUTION_INDEX", "_SETTLING_US",
                               "_INDEX", "_NEGATIVE_CH")):
            return self.registers.get(name, 0.0)
        if name == "AIN14":
            return self.die_k
        if name == "AIN15":
            # internally grounded: offset-free, noise only
            return self._noise(self._noise_scale("AIN15"))
        if name.startswith("AIN"):
            driver = None
            for dac, ain in self.loopback.items():
                if ain == name:
                    driver = dac
            if driver is None:
                return self.floating_v + self._noise(self._noise_scale(name))
            volts = self.registers.get(driver, 0.0) * self.gain + self.offset
            if self.honour_range:
                span = self.registers.get(name + "_RANGE", 10.0) or 10.0
                volts = max(-span, min(span, volts))
            return volts + self._noise(self._noise_scale(name))
        if name == "DIO_DIRECTION":
            return self.registers.get("DIO_DIRECTION", 0.0)
        if name == "DIO_STATE":
            return self.registers.get("DIO_STATE", 0.0)
        return self.registers.get(name, 0.0)

    # -- register interface --
    def eWriteName(self, handle, name, value):
        self.writes.append((name, value))
        if name.endswith("_RANGE") and not self.honour_range:
            return              # accepted and ignored, the failure worth catching
        self.registers[name] = value

    def eWriteNames(self, handle, n, names, values):
        for name, value in zip(names, values):
            self.eWriteName(handle, name, value)

    def eReadName(self, handle, name):
        self.reads.append(name)
        # A higher resolution index costs time. The tier-1 section uses this as
        # independent evidence that the index reached the hardware.
        #
        # Busy-wait rather than sleep: Windows' sleep granularity is ~15 ms, so
        # time.sleep(2e-5) and time.sleep(1.6e-4) both take about 15 ms and the
        # ordering the test is checking disappears into the noise.
        if name.startswith("AIN") and not any(
                s in name for s in ("_RANGE", "_RESOLUTION", "_SETTLING", "_EF_")):
            import time as _t
            target = 2e-4 * self._resolution(name)
            start = _t.perf_counter()
            while _t.perf_counter() - start < target:
                pass
        return float(self._value_of(name))

    def eReadNames(self, handle, n, names):
        return [self.eReadName(handle, name) for name in names]


def gui_params(mod, **overrides):
    dev = mod.Device()
    params = dict(dev.set_GUIparameter())
    for key, value in list(params.items()):
        if isinstance(value, list):
            params[key] = value[0]
    params["Port"] = "T7:SN470012345"
    params.update(overrides)
    return params


def make_device(mod, base, fake, model="T7", **overrides):
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, **overrides))
    base.ljm = fake
    dev.handle = 1
    dev.dev_type = model
    dev.infos = {"dev_type": model, "SN": 470012345, "CNXN": "USB", "address": 1,
                 "HARDWARE_VERSION": 1.0, "FIRMWARE_VERSION": 1.0300,
                 "BOOTLOADER_VERSION": 0.94}
    return dev


def instrument(dev, tmpdir):
    dev.boxes = []
    dev.notes = []
    dev.message_box = lambda msg, blocking=False: dev.boxes.append(msg)
    dev.message_info = lambda msg: dev.notes.append(msg)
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
    st = sys.modules[DRIVER_NAME + ".selftest"]

    tmpdir = tempfile.mkdtemp(prefix="adcselftest_")
    st.NOISE_SAMPLES = 25          # the fake sleeps per read; 200 would be slow
    st.DAC_SETTLE_S = 0.0
    st.LADDER_SETTLE_S = 0.0

    print("python     :", sys.version.split()[0])

    print("\n[1] two tiers, declared as actions")
    check("both actions declared",
          mod.Device.actions == ["run_self_test", "run_self_test_loopback"],
          mod.Device.actions)
    for name in ("run_self_test", "run_self_test_loopback"):
        check("%s exists" % name, callable(getattr(mod.Device, name, None)))
    check("tier 1 is the top button", mod.Device.actions[0] == "run_self_test")
    check("the selftest module loaded", mod.selftest is not None, mod.selftest_error)
    check("and recorded no load error", mod.selftest_error == "", mod.selftest_error)

    print("\n[2] tier 1 on a healthy T7, with nothing plugged in")
    fake = FakeADC(loopback={})          # no cable anywhere: tier 1 must not care
    dev = instrument(make_device(mod, base, fake), tmpdir)
    report, path = st.run_tier1(dev)
    check("it completed without raising", report.checks > 0, report.checks)
    check("every check passed", not report.failures, report.failures[:4])
    check("with enough checks to mean something", report.checks >= 10, report.checks)
    text = read_report(path)
    for section in ("device and firmware", "internal references",
                    "configuration registers read back", "resolution index against",
                    "the configured analog channels", "digital pin states",
                    "what tier 1 does not cover", "restore"):
        check("report has the %r section" % section, section in text, section)

    # the point of tier 1: it drives nothing
    check("tier 1 never wrote a DAC",
          not any(n in ("DAC0", "DAC1") for n, _ in fake.writes),
          [w for w in fake.writes if w[0] in ("DAC0", "DAC1")])
    check("and says so in the report", "tier 1 drives nothing" in text)
    check("it never wrote DIO_DIRECTION",
          not any(n == "DIO_DIRECTION" for n, _ in fake.writes),
          [w for w in fake.writes if w[0] == "DIO_DIRECTION"])
    check("and says why it read the bitfields instead",
          "no pin direction was changed by looking" in text)

    print("\n[2a] the internal references are a real known-answer test")
    check("the grounded channel is checked against zero",
          "internally grounded channel is within" in text, text[:2000])
    check("and the die temperature for plausibility",
          "die temperature is plausible" in text)
    check("the report distinguishes offset from noise",
          "This is the ADC's offset, not its noise" in text)

    # a device whose reference is broken reads a wild temperature
    cold = FakeADC(loopback={}, die_k=4.0)
    dev = instrument(make_device(mod, base, cold), tmpdir)
    report, path = st.run_tier1(dev)
    check("an implausible die temperature fails",
          any("die temperature is plausible" in f for f in report.failures),
          report.failures)
    check("and explains that the reference is shared",
          "they share the reference" in read_report(path))

    print("\n[2b] the resolution index has to actually buy noise")
    fake = FakeADC(loopback={})
    dev = instrument(make_device(mod, base, fake), tmpdir)
    report, path = st.run_tier1(dev)
    text = read_report(path)
    check("noise is measured at both indices", "over 25 reads" in text, text[-1500:])
    check("and the higher index is quieter",
          any("no noisier than" in ln and "ok" in ln for ln in text.splitlines()),
          [ln for ln in text.splitlines() if "no noisier" in ln])
    check("the improvement factor is reported, not just passed",
          "Improvement factor" in text)
    check("and the timing is used as independent evidence",
          "would also cost nothing" in text)

    print("\n[2c] a range register that is accepted and ignored is caught")
    ignoring = FakeADC(loopback={}, honour_range=False)
    dev = instrument(make_device(mod, base, ignoring), tmpdir)
    report, path = st.run_tier1(dev)
    check("the read-back mismatch fails",
          any("range reads back as written" in f for f in report.failures),
          report.failures)
    check("and the mismatched value is shown",
          "MISMATCH" in read_report(path))

    print("\n[2d] a T4 skips the T7-only sections rather than failing")
    t4 = FakeADC(loopback={}, model="T4")
    dev = instrument(make_device(mod, base, t4, model="T4"), tmpdir)
    report, path = st.run_tier1(dev)
    text = read_report(path)
    check("it still completes", report.checks > 0, report.checks)
    check("without failures", not report.failures, report.failures[:4])
    check("and says the internal channels are T7 only",
          "T7 only" in text or "not a T7" in text, text[:1800])

    print("\n[3] the tiers refuse when they should")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod))
    dev.handle = None
    check("no connection is refused",
          "open connection" in st._refuse_if_busy(dev), st._refuse_if_busy(dev))

    dev = instrument(make_device(mod, base, FakeADC()), tmpdir)
    check("a healthy device is allowed", st._refuse_if_busy(dev) == "",
          st._refuse_if_busy(dev))

    # only True is meaningful: outside a run the flag is False, so refusing on
    # `not is_run_stopped()` would refuse every click on an idle device
    dev.is_run_stopped = lambda: True
    check("a stop in progress is refused",
          "being stopped" in st._refuse_if_busy(dev), st._refuse_if_busy(dev))
    dev.is_run_stopped = lambda: False
    check("but an idle device is not", st._refuse_if_busy(dev) == "")

    # driving a DAC the user also wants to read is the one real conflict
    clash = instrument(make_device(mod, base, FakeADC(),
                                   **{"Analog read pins": "AIN1, DAC0"}), tmpdir)
    check("tier 1 does not care that a DAC is in the read list",
          st._refuse_if_busy(clash, needs_dac=False) == "")
    check("but tier 2 refuses it",
          "remove them from the read list" in st._refuse_if_busy(clash, needs_dac=True),
          st._refuse_if_busy(clash, needs_dac=True))

    print("\n[4] tier 2 probes for the jumper instead of asking")
    bare = FakeADC(loopback={})
    dev = instrument(make_device(mod, base, bare), tmpdir)
    report, path = st.run_tier2(dev)
    check("it stops rather than running the ladder", report.aborted, report.aborted)
    text = read_report(path)
    check("the probe is what failed",
          any("DAC0 to AIN0" in f for f in report.failures), report.failures)
    check("it names the jumper to fit", "Connect DAC0 to AIN0" in text, text[-600:])
    check("and says nothing else was changed", "STOPPED, and nothing else" in text)
    check("the user was told, with the numbers",
          dev.boxes and "jumper is not connected" in dev.boxes[0], dev.boxes[:1])
    check("no ladder ran", "voltage ladder" not in text)

    # A floating input reads a plausible 1.234 V. A probe that just looked for
    # "a sensible voltage" would be fooled; stepping the DAC is what is not.
    check("a plausible floating reading did not fool it",
          abs(bare.floating_v - 1.234) < 1e-9 and report.aborted,
          bare.floating_v)

    print("\n[5] tier 2 on a healthy loop")
    fake = FakeADC()
    dev = instrument(make_device(mod, base, fake), tmpdir)
    report, path = st.run_tier2(dev)
    check("it passed", not report.failures, report.failures[:4])
    check("not aborted", not report.aborted)
    text = read_report(path)
    check("the core jumper probe passed", "the core jumper" in text)
    check("the ladder ran", "voltage ladder on DAC0" in text)
    check("gain and offset are fitted, not just residuals",
          "straight-line fit" in text)
    check("both ranges were compared", "same voltage read on two ranges" in text)
    check("the optional second jumper was found and used",
          "two channels, with the optional" in text)
    check("it warns that the DAC is the weaker half",
          "weaker half of this loop" in text)
    check("and that the DAC is driven",
          "DRIVES DAC0" in text)
    check("DAC0 was restored to its entry value, not zeroed",
          "returned to the values they held on entry" in text)
    check("and it reminds you to remove the jumper",
          "Remove the jumper" in text)

    print("\n[5a] a real converter fault is caught, and attributed")
    # half-scale gain: a range or reference fault, not DAC tolerance
    halved = FakeADC(gain=0.5)
    dev = instrument(make_device(mod, base, halved), tmpdir)
    report, path = st.run_tier2(dev)
    text = read_report(path)
    check("the ladder fails", any("ladder point" in f for f in report.failures),
          report.failures)
    check("the gain check fails too",
          any("gain is within" in f for f in report.failures), report.failures)
    check("and the report names what a gross gain error means",
          "range or reference fault" in text)

    offsetted = FakeADC(offset=0.4)
    dev = instrument(make_device(mod, base, offsetted), tmpdir)
    report, path = st.run_tier2(dev)
    check("a 400 mV offset fails the offset check",
          any("offset is within" in f for f in report.failures), report.failures)

    print("\n[5b] a percent-level error is tolerated, because it is the DAC's")
    # 1 % is the DAC's own accuracy; flagging it would cry wolf every run
    typical = FakeADC(gain=1.01)
    dev = instrument(make_device(mod, base, typical), tmpdir)
    report, path = st.run_tier2(dev)
    check("1 % gain passes", not report.failures, report.failures[:4])

    print("\n[5c] the optional jumper is optional")
    one_only = FakeADC(loopback={"DAC0": "AIN0"})
    dev = instrument(make_device(mod, base, one_only), tmpdir)
    report, path = st.run_tier2(dev)
    text = read_report(path)
    check("it still passes with only the core jumper",
          not report.failures, report.failures[:4])
    check("and says the optional section was skipped",
          "it is optional" in text, text[-900:])
    check("the two-channel section did not run",
          "two channels, with the optional" not in text)

    print("\n[5d] crossed channels fail one direction, which is the point")
    crossed = FakeADC(loopback={"DAC0": "AIN1", "DAC1": "AIN0"})
    dev = instrument(make_device(mod, base, crossed), tmpdir)
    report, path = st.run_tier2(dev)
    check("a crossed pair is caught somewhere",
          bool(report.failures), report.failures[:4])

    print("\n[6] every AIN setting is restored, against a full snapshot")
    fake = FakeADC()
    dev = instrument(make_device(mod, base, fake), tmpdir)
    # values that are not the defaults the test would leave behind
    for name, value in (("AIN0_RANGE", 0.1), ("AIN0_RESOLUTION_INDEX", 5),
                        ("AIN15_RANGE", 1.0), ("AIN15_RESOLUTION_INDEX", 3),
                        ("DAC0", 1.75)):
        fake.registers[name] = value
    before = {k: fake.registers[k] for k in
              ("AIN0_RANGE", "AIN0_RESOLUTION_INDEX", "AIN15_RANGE",
               "AIN15_RESOLUTION_INDEX", "DAC0")}
    report, path = st.run_tier2(dev)
    after = {k: fake.registers.get(k) for k in before}
    check("tier 2 put every touched setting back", before == after,
          {k: (before[k], after[k]) for k in before if before[k] != after[k]})
    check("including the DAC it drove", after["DAC0"] == 1.75, after["DAC0"])

    fake = FakeADC(loopback={})
    dev = instrument(make_device(mod, base, fake), tmpdir)
    fake.registers["AIN15_RANGE"] = 0.01
    fake.registers["AIN15_RESOLUTION_INDEX"] = 2
    report, path = st.run_tier1(dev)
    check("tier 1 restores too",
          fake.registers["AIN15_RANGE"] == 0.01
          and fake.registers["AIN15_RESOLUTION_INDEX"] == 2,
          (fake.registers["AIN15_RANGE"], fake.registers["AIN15_RESOLUTION_INDEX"]))
    check("and says AIN settings are real user configuration",
          "ARE user configuration" in read_report(path))

    print("\n[7] the action wrappers never raise")
    for action in ("run_self_test", "run_self_test_loopback"):
        dev = instrument(make_device(mod, base, FakeADC()), tmpdir)
        try:
            getattr(dev, action)()
            check("%s returned normally" % action, True)
        except Exception as exc:  # noqa: BLE001
            check("%s returned normally" % action, False, "%r" % exc)
        check("  and told the user something", bool(dev.boxes), dev.boxes[:1])
        check("  with a pass count in it",
              "checks passed" in (dev.boxes or [""])[0], (dev.boxes or [""])[0][:80])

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

    dev = instrument(make_device(mod, base, FakeADC()), tmpdir)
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

    print("\n[8] the report keeps the reason when it cannot be written")
    dev = instrument(make_device(mod, base, FakeADC(loopback={})), tmpdir)
    dev.get_folder = lambda identifier: os.path.join(tmpdir, "no", "such", "dir")
    report, path = st.run_tier1(dev)
    check("no path is returned", path == "", path)
    check("but the reason is kept", report.write_error, report.write_error)
    check("and the checks still ran", report.checks > 0, report.checks)

    print("\n[9] end-of-run tests: ticked in the GUI, run in deinitialize()")
    labels = [entry[0] for entry in mod.Device.END_OF_RUN_TESTS]
    gui = mod.Device().set_GUIparameter()
    check("both tiers are GUI checkboxes, unticked by default",
          len(labels) == 2 and all(gui.get(label) is False for label in labels), labels)

    def after_a_run(fake, **ticked):
        """A device that has measured one point, as SweepMe! leaves it for deinitialize()."""
        dev = instrument(make_device(mod, base, fake, **ticked), tmpdir)
        dev.is_run_stopped = lambda: False
        dev.configure()
        dev.measure()
        dev.call()
        return dev

    fake = FakeADC()
    dev = after_a_run(fake)
    writes_before = len(fake.writes)
    dev.deinitialize()
    check("nothing ticked: deinitialize() writes and shows nothing",
          len(fake.writes) == writes_before and dev.boxes == [], dev.boxes)

    fake = FakeADC(loopback={})
    dev = after_a_run(fake, **{labels[0]: True})
    check("a ticked tier does not run during the measurement", dev.boxes == [], dev.boxes)
    dev.deinitialize()
    check("tier 1 runs in deinitialize() and reports a pass count",
          len(dev.boxes) == 1 and "self-test tier 1" in dev.boxes[0]
          and "checks passed" in dev.boxes[0], dev.boxes)
    check("and passes on a healthy T7", "Failed:" not in (dev.boxes or [""])[0],
          (dev.boxes or [""])[0][:300])
    check("tier 1 alone still drives no DAC",
          not any(n in ("DAC0", "DAC1") for n, _ in fake.writes))

    dev = after_a_run(FakeADC(), **{labels[1]: True, labels[0]: True})
    dev.deinitialize()
    check("both ticked: tier 1 reports before tier 2",
          len(dev.boxes) == 2 and "tier 1" in dev.boxes[0] and "tier 2" in dev.boxes[1],
          [b[:40] for b in dev.boxes])

    dev = after_a_run(FakeADC(loopback={}), **{labels[1]: True})
    try:
        dev.deinitialize()
        raised = ""
    except Exception as exc:  # noqa: BLE001
        raised = repr(exc)
    check("a failing end-of-run tier does not raise", raised == "", raised)
    check("  and its failure is in the summary",
          dev.boxes and "STOPPED EARLY" in dev.boxes[-1], dev.boxes[-1:])

    fake = FakeADC()
    dev = after_a_run(fake, **{labels[0]: True, labels[1]: True})
    writes_before = len(fake.writes)
    dev.is_run_stopped = lambda: True
    dev.deinitialize()
    check("a stopped run skips the end-of-run tests",
          dev.boxes == [] and len(fake.writes) == writes_before, dev.boxes)

    dev = after_a_run(FakeADC(), **{labels[1]: True, "Analog read pins": "AIN1, DAC0"})
    dev.deinitialize()
    check("the busy refusal still applies to an end-of-run tier",
          dev.boxes and "remove them from the read list" in dev.boxes[0], dev.boxes)

    shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
