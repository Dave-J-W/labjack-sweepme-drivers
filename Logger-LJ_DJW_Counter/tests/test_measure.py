"""Drive the driver's semantic functions end to end against a fake device.

This is the wiring test: it loads main.py exactly as SweepMe! would, then
substitutes a fake LJM into the base class so configure(), measure() and call()
can run without a LabJack. What it checks is that the pieces are connected -- the
clock preamble reaches the device, the gate arithmetic reaches the correction,
and the correction reaches the nine data columns.

Needs pysweepme and numpy. Skips cleanly without them.

    python tests/test_measure.py
"""
import math
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
DRIVER_DIR = os.path.dirname(DRIVER_PATH)
DRIVER_NAME = os.path.basename(DRIVER_PATH)

failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def close(a, b, rel=1e-9):
    return abs(a - b) <= rel * max(1.0, abs(a), abs(b))


class FakeLJM:
    """Serves a counter advancing at a fixed rate on a 1 kHz scan clock."""

    def __init__(self, counts_per_scan=100, ticks_per_scan=40000, actual_rate=1000.0):
        self.counts_per_scan = counts_per_scan
        self.ticks_per_scan = ticks_per_scan
        self.actual_rate = actual_rate
        self.writes = []
        self.reads = []
        self.registers = {}
        self.scan = 0
        self.scans_per_read = None
        self.stopped = 0
        self.n_channels = 4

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
        self.n_channels = n_addr
        return self.actual_rate

    def eStreamRead(self, handle):
        data = []
        for _ in range(self.scans_per_read):
            c = (self.scan * self.counts_per_scan) % (2 ** 32)
            t = (self.scan * self.ticks_per_scan) % (2 ** 32)
            data += [c % 65536, c // 65536, t % 65536, t // 65536]
            self.scan += 1
        return (data, 0, 0)

    def eStreamStop(self, handle):
        self.stopped += 1

    def written_names(self):
        return [w[0] for w in self.writes]


def gui_params(mod, **overrides):
    dev = mod.Device()
    params = dict(dev.set_GUIparameter())
    for key, value in list(params.items()):
        if isinstance(value, list):
            params[key] = value[0]
    params["Port"] = "T7:SN470012345"
    params.update(overrides)
    return params


def main():
    try:
        from pysweepme import DeviceManager
    except ImportError as exc:
        print("SKIP: pysweepme is not installed in this interpreter (%s)" % exc)
        return 0

    mod = DeviceManager.get_driver_module(DRIVER_DIR, DRIVER_NAME)
    base = sys.modules[DRIVER_NAME + ".BaseClass"]
    dtm = sys.modules[DRIVER_NAME + ".deadtime"]

    print("python     :", sys.version.split()[0])
    print("driver     :", DRIVER_NAME)

    print("\n[1] the thirteen columns are declared as variables")
    dev = mod.Device()
    check("thirteen variables", len(dev.variables) == 13, len(dev.variables))
    check("named as the brief specifies",
          dev.variables == list(dtm.Correction.COLUMNS), dev.variables)
    check("units line up", len(dev.units) == 13 and dev.units[1] == "s", dev.units)
    check("rate columns carry 1/s",
          dev.units[dev.variables.index("rate_corrected")] == "1/s", dev.units)
    check("flags is saved but not plotted",
          dev.savetype[-1] is True and dev.plottype[-1] is False,
          (dev.savetype[-1], dev.plottype[-1]))
    check("everything else is plotted", all(dev.plottype[:-1]), dev.plottype)

    print("\n[2] GUI parsing and the guards on it")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod))
    check("serial parsed", dev.parameters["serial number"] == 470012345,
          dev.parameters["serial number"])
    check("channel A selected by default", dev.channel_name == "A_H8259", dev.channel_name)
    check("and resolves to CIO0", dev.parameters["counter_dio"] == 16,
          dev.parameters["counter_dio"])
    check("type I model recorded", dev.parameters["deadtime_model"] == "type1",
          dev.parameters["deadtime_model"])
    check("tau recorded for the data file", close(dev.parameters["tau_nom_s"], 67e-9),
          dev.parameters["tau_nom_s"])

    # a T4 has no CORE_TIMER stream capability in this design, and no CIO0/CIO1
    # counter wiring here either
    try:
        mod.Device().get_GUIparameter(gui_params(mod, Port="T4:SN440017833"))
        check("a non-T7 device is refused", False, "no exception")
    except ValueError as exc:
        check("a non-T7 device is refused", "Only T7" in str(exc), str(exc)[:60])

    for bad, field in ((0.0, "Gate time in s"), (-1.0, "Gate time in s"),
                       (0.0, "Scan rate in Hz")):
        try:
            mod.Device().get_GUIparameter(gui_params(mod, **{field: bad}))
            check("rejects %s=%r" % (field, bad), False, "no exception")
        except ValueError:
            check("rejects %s=%r" % (field, bad), True)
    try:
        mod.Device().get_GUIparameter(
            gui_params(mod, **{"Gate time in s": 0.0001, "Scan rate in Hz": 10.0}))
        check("rejects a gate shorter than one scan", False, "no exception")
    except ValueError as exc:
        check("rejects a gate shorter than one scan", "less than one scan" in str(exc))

    print("\n[3] channel B needs its shaping, and gets it")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, Channel="B_R7154_590A",
                                    **{"590A shaping in us": "0.5"}))
    check("channel B resolves to CIO1", dev.parameters["counter_dio"] == 17,
          dev.parameters["counter_dio"])
    # as shipped the correction is withheld on channel B: the tau band is 127 % of
    # nominal, past break-even, so correcting is worse than reporting raw
    check("the correction is withheld by default",
          dev.parameters["deadtime_model"] == "none",
          dev.parameters["deadtime_model"])
    check("tau 1.1 us", close(dev.parameters["tau_nom_s"], 1.1e-6),
          dev.parameters["tau_nom_s"])
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, Channel="B_R7154_590A",
                                    **{"590A shaping in us": "1.5"}))
    check("moving the shaping switch moves tau", close(dev.parameters["tau_nom_s"], 3.3e-6),
          dev.parameters["tau_nom_s"])
    # channel A must not be handed a shaping value even though the GUI always has one
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, Channel="A_H8259",
                                    **{"590A shaping in us": "3.0"}))
    check("channel A ignores the shaping field", close(dev.parameters["tau_nom_s"], 67e-9),
          dev.parameters["tau_nom_s"])

    print("\n[4] a provisional front end needs the opt-in")
    # the 9302's figures came from its manual via Communique 5, so only the
    # SR400 is still a guess
    try:
        mod.Device().get_GUIparameter(
            gui_params(mod, Channel="B_R7154_590A", **{"Front end": "SRS_SR400"}))
        check("SR400 refused without the opt-in", False, "no exception")
    except Exception as exc:  # noqa: BLE001
        check("SR400 refused without the opt-in", "provisional" in str(exc).lower(),
              str(exc)[:70])
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, Channel="B_R7154_590A",
                                    **{"Front end": "ORTEC_9302"}))
    check("the 9302 resolves without one now",
          dev.parameters["frontend"] == "ORTEC_9302", dev.parameters["frontend"])
    # ... but initialize() still refuses it, because the NIM level cannot drive a T7
    message = ""
    try:
        dev.initialize()
        check("initialize refuses an incompatible front end", False, "no exception")
    except ValueError as exc:
        message = str(exc)
        check("initialize refuses an incompatible front end",
              "wiring problem" in message, message[:70])
    check("and says what is wrong", "NIM->TTL" in message or "stretcher" in message,
          message[:90])

    print("\n[5] the dead-time model can be overridden for diagnostics")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod, **{"Dead-time model": "none"}))
    check("override reaches the spec", dev.parameters["deadtime_model"] == "none",
          dev.parameters["deadtime_model"])

    print("\n[6] configure() runs the preamble and starts the stream")
    dev = mod.Device()
    dev.get_GUIparameter(gui_params(mod))
    dev.initialize()
    fake = FakeLJM()
    base.ljm = fake                       # the driver reaches ljm through the base class
    dev.handle = 1
    dev.dev_type = "T7"
    dev.infos = {"FIRMWARE_VERSION": 1.0300}
    dev.configure()
    names = fake.written_names()
    # order that matters: pin to input, then the clocks, then the EF. Asserting
    # position 0 would just pin the pin-direction step in place.
    check("pin direction is set before the clock preamble",
          names.index("DIO_INHIBIT") < names.index("DIO_EF_CLOCK0_ENABLE"), names[:6])
    check("Clock0 is disabled with a zero",
          ("DIO_EF_CLOCK0_ENABLE", 0) in fake.writes, fake.writes[:6])
    check("all three clocks disabled",
          all(("DIO_EF_CLOCK%d_ENABLE" % i, 0) in fake.writes for i in (0, 1, 2)),
          fake.writes[:3])
    check("counter enabled on CIO0", ("DIO16_EF_ENABLE", 1) in fake.writes)
    check("EF index 7 written while disabled",
          names.index("DIO16_EF_INDEX") < len(names) - 1 and
          fake.registers["DIO16_EF_INDEX"] == 7)
    check("enable was read back", "DIO16_EF_ENABLE" in fake.reads, fake.reads)
    check("preamble precedes the counter enable",
          names.index("DIO_EF_CLOCK0_ENABLE") < names.index("DIO16_EF_INDEX"))
    check("actual scan rate adopted", dev.parameters["scan_rate_actual_hz"] == 1000.0,
          dev.parameters.get("scan_rate_actual_hz"))
    check("100 scans per gate", dev.parameters["scans_per_gate"] == 100,
          dev.parameters.get("scans_per_gate"))
    check("stream configured", ("STREAM_CLOCK_SOURCE", 0) in fake.writes)

    print("\n[7] measure() produces the thirteen columns, correctly")
    dev.measure()
    row = dev.call()
    cols = dict(zip(dev.variables, row))
    check("thirteen values returned", len(row) == 13, len(row))
    # 100 counts/scan x 100 scans = 10000 counts in 0.1 s -> 100 kcps measured
    check("counts_raw = 10000", cols["counts_raw"] == 10000, cols["counts_raw"])
    check("dt_s = 0.1 exactly", close(cols["dt_s"], 0.1), cols["dt_s"])
    check("rate_measured = 100 kcps", close(cols["rate_measured"], 1e5),
          cols["rate_measured"])
    check("tau_used recorded", close(cols["tau_used_s"], 67e-9), cols["tau_used_s"])
    # m = 100 kcps, tau = 67 ns -> C = 1/(1-m*tau) = 1.00674
    check("correction_factor = 1.0067", abs(cols["correction_factor"] - 1.00674) < 1e-4,
          cols["correction_factor"])
    check("rate_corrected = m*C", close(cols["rate_corrected"],
                                        cols["rate_measured"] * cols["correction_factor"]),
          cols["rate_corrected"])
    check("sigma_stat = n/sqrt(N_raw)",
          close(cols["sigma_stat"], cols["rate_corrected"] / math.sqrt(10000)),
          cols["sigma_stat"])
    check("sigma_sys is non-zero and small",
          0 < cols["sigma_sys"] < 0.01 * cols["rate_corrected"], cols["sigma_sys"])
    check("flags is a number, not text", isinstance(cols["flags"], float),
          type(cols["flags"]))
    check("no flags set on a clean gate", cols["flags"] == 0.0, cols["flags"])
    check("every value is a number, as SweepMe! needs",
          all(isinstance(v, (int, float)) for v in row),
          [type(v).__name__ for v in row])

    print("\n[8] the flag bitfield round-trips")
    check("bits pack", dtm.flags_to_bits(("LOSS_HIGH", "PROVISIONAL_TAU")) == (1 | 32))
    check("and unpack", dtm.bits_to_flags(1 | 32) == ["LOSS_HIGH", "PROVISIONAL_TAU"],
          dtm.bits_to_flags(33))
    check("an unknown name is not silently dropped",
          dtm.flags_to_bits(("SOMETHING_NEW",)) == dtm.UNKNOWN_FLAG_BIT)
    check("and reads back as unknown",
          "UNKNOWN_FLAG" in dtm.bits_to_flags(dtm.UNKNOWN_FLAG_BIT))
    check("no flag shares a bit",
          len(set(dtm.FLAG_BITS.values())) == len(dtm.FLAG_BITS), dtm.FLAG_BITS)

    print("\n[9] each measure() gets a fresh gate inside its own dwell")
    first = dev.call()[0]
    dev.measure()
    second = dev.call()[0]
    check("both gates hold the same count at a steady rate", first == second,
          (first, second))
    check("the counter kept advancing, so these are different gates",
          fake.scan > 200, fake.scan)

    print("\n[10] a flagged gate reaches the data")
    # a rate above channel A's 1 Mcps cap
    hot = FakeLJM(counts_per_scan=1500)         # 1.5e6 cps measured
    base.ljm = hot
    dev2 = mod.Device()
    dev2.get_GUIparameter(gui_params(mod))
    dev2.initialize()
    dev2.handle = 1
    dev2.dev_type = "T7"
    dev2.infos = {"FIRMWARE_VERSION": 1.0300}
    dev2.configure()
    dev2.measure()
    cols = dict(zip(dev2.variables, dev2.call()))
    flags = dtm.bits_to_flags(int(cols["flags"]))
    check("RATE_ABOVE_CAP reaches the column", "RATE_ABOVE_CAP" in flags, flags)
    check("and the rate is still reported", cols["rate_corrected"] > 0,
          cols["rate_corrected"])

    print("\n[11] a refused gate still records the raw columns")
    # channel B past the paralyzable turnover
    turn = FakeLJM(counts_per_scan=200)         # 200 kcps, past 167 kcps worst case
    base.ljm = turn
    dev3 = mod.Device()
    # the AMBIGUOUS refusal only exists when the correction is actually applied,
    # and channel B now withholds it by default -- so override the model, which is
    # what the GUI dropdown is for
    dev3.get_GUIparameter(gui_params(mod, Channel="B_R7154_590A",
                                     **{"590A shaping in us": "0.5",
                                        "Dead-time model": "type2"}))
    dev3.initialize()
    dev3.handle = 1
    dev3.dev_type = "T7"
    dev3.infos = {"FIRMWARE_VERSION": 1.0300}
    dev3.configure()
    check("channel B enabled CIO1", ("DIO17_EF_ENABLE", 1) in turn.writes)
    dev3.measure()
    cols = dict(zip(dev3.variables, dev3.call()))
    flags = dtm.bits_to_flags(int(cols["flags"]))
    check("AMBIGUOUS reaches the column", "AMBIGUOUS" in flags, flags)
    check("raw counts still recorded", cols["counts_raw"] == 20000, cols["counts_raw"])
    check("measured rate still recorded", close(cols["rate_measured"], 2e5),
          cols["rate_measured"])
    check("but no corrected rate is claimed", math.isnan(cols["rate_corrected"]),
          cols["rate_corrected"])
    check("nor an uncertainty", math.isnan(cols["sigma_sys"]), cols["sigma_sys"])

    print("\n[12] unconfigure stops the stream and leaves no counter enabled")
    base.ljm = turn
    before = turn.stopped
    dev3.unconfigure()
    check("stream stopped", turn.stopped == before + 1, turn.stopped)
    check("counter disabled on the way out", turn.registers.get("DIO17_EF_ENABLE") == 0,
          turn.registers.get("DIO17_EF_ENABLE"))
    check("a second unconfigure is harmless", dev3.unconfigure() is None)

    print("\n[12b] the shaping parameter has no usable default")
    # tau_B is 2.2x the shaping, so a wrong value scales every corrected rate on
    # channel B and nothing in the data looks wrong. Blocking beats defaulting.
    gui = mod.Device().set_GUIparameter()
    check("the first shaping option is a placeholder",
          gui["590A shaping in us"][0] not in ("0.5", "1.5", "3.0"),
          gui["590A shaping in us"][0])
    try:
        mod.Device().get_GUIparameter(gui_params(mod, Channel="B_R7154_590A"))
        check("channel B refuses to configure unset", False, "no exception")
    except ValueError as exc:
        check("channel B refuses to configure unset", "no default" in str(exc),
              str(exc)[:70])
    # channel A has no shaping amplifier, so the placeholder must not block it
    dev_a = mod.Device()
    dev_a.get_GUIparameter(gui_params(mod, Channel="A_H8259"))
    check("channel A is unaffected by it", close(dev_a.parameters["tau_nom_s"], 67e-9))

    print("\n[12c] gates longer than a second are refused")
    # LJM's host-side buffering becomes the limit and is uncharacterised here;
    # averaging short gates gives the same statistics and a variance diagnostic
    for gate, ok in ((1.0, True), (1.5, False), (10.0, False)):
        try:
            mod.Device().get_GUIparameter(gui_params(mod, **{"Gate time in s": gate}))
            check("%.1f s gate accepted" % gate, ok)
        except ValueError as exc:
            check("%.1f s gate refused" % gate, not ok, str(exc)[:60])
            check("  and says to average instead", "average many short" in str(exc))

    print("\n[12d] the dead-time branch check")
    check("declared as an action", "verify_deadtime_branch" in mod.Device.actions,
          mod.Device.actions)
    # type I is monotonic and bounded by 1/tau, so there is no branch to resolve
    fake_a = FakeLJM()
    base.ljm = fake_a
    dev_a = mod.Device()
    dev_a.get_GUIparameter(gui_params(mod, Channel="A_H8259"))
    dev_a.handle = 1
    dev_a.dev_type = "T7"
    dev_a.infos = {"FIRMWARE_VERSION": 1.0300}
    dev_a.initialize()
    dev_a.configure()
    verdict = dev_a.verify_deadtime_branch()
    check("declines on a type I channel", "no turnover" in verdict, verdict[:80])
    check("and does nothing", "Nothing done" in verdict, verdict[-40:])
    dev_a.unconfigure()

    # the verdict logic, which is what actually reads the branch
    class G:
        def __init__(self, m):
            self.rate_measured = m
            self.m_tau_max = 0.0
    v = mod.Device.branch_verdict(G(1e4), G(9e3))       # fell with the flux
    check("a fall with the flux confirms the principal branch",
          "Principal branch confirmed" in v, v[:60])
    v = mod.Device.branch_verdict(G(1e4), G(1.1e4))     # rose as flux fell
    check("a rise means past the turnover", "SATURATED" in v, v[:60])
    check("and says every corrected rate is wrong", "wrong" in v)
    v = mod.Device.branch_verdict(G(1e4), G(1.005e4))   # barely moved
    check("insensitivity means near the turnover", "NEAR TURNOVER" in v, v[:60])
    v = mod.Device.branch_verdict(G(0), G(0))
    check("no counts concludes nothing", "nothing to conclude" in v, v[:60])
    # it needs a running stream so both gates share settings
    dev_b = mod.Device()
    dev_b.get_GUIparameter(gui_params(mod, Channel="B_R7154_590A",
                                      **{"590A shaping in us": "0.5"}))
    try:
        dev_b.verify_deadtime_branch()
        check("refuses without a configured measurement", False, "no exception")
    except RuntimeError as exc:
        check("refuses without a configured measurement", "Configure" in str(exc))

    print("\n[12e] averaging gates, and the variance diagnostic it buys")
    # long integrations are built by averaging short gates rather than by
    # lengthening the gate past where LJM's buffering is characterised
    gui = mod.Device().set_GUIparameter()
    check("Gates to average is offered", "Gates to average" in gui)
    check("and defaults to 1", gui["Gates to average"] == 1, gui["Gates to average"])
    dev_one = mod.Device()
    dev_one.get_GUIparameter(gui_params(mod))
    check("one gate: no Fano columns", "fano_measured" not in dev_one.variables,
          dev_one.variables[-3:])
    check("  so thirteen columns", len(dev_one.variables) == 13, len(dev_one.variables))
    dev_avg = mod.Device()
    dev_avg.get_GUIparameter(gui_params(mod, **{"Gates to average": 20}))
    check("averaging adds two Fano columns",
          dev_avg.variables[-3:] == ["flags", "fano_measured", "fano_predicted"],
          dev_avg.variables[-3:])
    check("  so fifteen columns", len(dev_avg.variables) == 15, len(dev_avg.variables))
    check("units keep pace", len(dev_avg.units) == 15 and len(dev_avg.plottype) == 15)
    try:
        mod.Device().get_GUIparameter(gui_params(mod, **{"Gates to average": 0}))
        check("zero gates refused", False, "no exception")
    except ValueError:
        check("zero gates refused", True)

    fake_avg = FakeLJM()
    base.ljm = fake_avg
    dev_avg.handle = 1
    dev_avg.dev_type = "T7"
    dev_avg.infos = {"FIRMWARE_VERSION": 1.0300}
    dev_avg.initialize()
    dev_avg.configure()
    dev_avg.measure()
    row = dev_avg.call()
    cols = dict(zip(dev_avg.variables, row))
    check("fifteen values returned", len(row) == 15, len(row))
    # the fake serves a perfectly steady counter, so every gate is identical and
    # the spread is exactly zero -- Fano 0, well below prediction, and correctly
    # not flagged, because only excess variance means anything
    check("counts_raw is the total across 20 gates",
          cols["counts_raw"] == 20 * 10000, cols["counts_raw"])
    check("dt_s is the total time", close(cols["dt_s"], 20 * 0.1), cols["dt_s"])
    check("rate is still 100 kcps", close(cols["rate_measured"], 1e5),
          cols["rate_measured"])
    check("a perfectly steady source gives Fano 0", cols["fano_measured"] == 0.0,
          cols["fano_measured"])
    check("prediction is (1-m*tau)^2", abs(cols["fano_predicted"] - (1 - 1e5 * 67e-9) ** 2)
          < 1e-9, cols["fano_predicted"])
    check("a deficit is not flagged -- only excess means anything",
          dtm.VARIANCE_EXCESS not in dtm.bits_to_flags(int(cols["flags"])),
          dtm.bits_to_flags(int(cols["flags"])))
    # sigma_stat must improve with the total counts, sigma_sys must not
    single = cols["rate_corrected"] / math.sqrt(20 * 10000)
    check("sigma_stat scales with the total raw counts",
          close(cols["sigma_stat"], single), (cols["sigma_stat"], single))
    one_gate = dtm.correct(10000, 0.1, dev_avg.channel_spec)
    check("sigma_sys does NOT average down -- it is a scale error",
          abs(cols["sigma_sys"] / cols["rate_corrected"]
              - one_gate.sigma_sys / one_gate.rate_corrected) < 1e-6,
          (cols["sigma_sys"] / cols["rate_corrected"],
           one_gate.sigma_sys / one_gate.rate_corrected))

    print("\n[13] measure() before configure() is refused, not silently wrong")
    dev4 = mod.Device()
    dev4.get_GUIparameter(gui_params(mod))
    try:
        dev4.measure()
        check("refused", False, "no exception")
    except RuntimeError as exc:
        check("refused", "before configure" in str(exc))

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
