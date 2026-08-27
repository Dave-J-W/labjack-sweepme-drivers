"""Load the counter driver through pysweepme and check its declared surface.

Loading and metadata only. The GUI parsing, acquisition and correction behaviour
are covered by test_measure.py, which drives the semantic functions against a
fake device; this file is the narrower question of whether SweepMe! can pick the
driver up at all and what it advertises when it does.

No LabJack hardware and no native LabJackM.dll needed: the vendored LJM wrapper
reports the missing DLL and imports anyway.

Needs pysweepme and numpy. To check a specific SweepMe! line, point a throwaway
venv at the matching pysweepme -- 1.5.6.17 is the newest of the 1.5.6 line on
PyPI, 1.5.8.4 the newest published at all:

    python -m venv /tmp/v && /tmp/v/bin/pip install pysweepme==1.5.6.17 numpy
    /tmp/v/bin/python tests/test_driver_loads.py
"""
import os
import re
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER_PATH = os.path.dirname(TESTS_DIR)
DRIVER_DIR = os.path.dirname(DRIVER_PATH)      # folder SweepMe! scans
DRIVER_NAME = os.path.basename(DRIVER_PATH)    # also the qualified module prefix

failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def main():
    try:
        import pysweepme
        from pysweepme import DeviceManager
    except ImportError as exc:
        print("SKIP: pysweepme is not installed in this interpreter (%s)" % exc)
        print("      see this file's docstring for how to set one up")
        return 0

    print("driver     :", DRIVER_NAME)
    print("in folder  :", DRIVER_DIR)
    print("python     :", sys.version.split()[0])
    print("pysweepme  :", getattr(pysweepme, "__version__", "(unknown)"))
    print("pysweepme exports load_source:", hasattr(pysweepme, "load_source"))

    print("\n[1] entry point and module load")
    if hasattr(DeviceManager, "get_main_py_path"):
        picked = DeviceManager.get_main_py_path(DRIVER_PATH)
        check("entry point is main.py", os.path.basename(picked) == "main.py", picked)

    mod = DeviceManager.get_driver_module(DRIVER_DIR, DRIVER_NAME)
    check("module loaded", mod is not None)
    check("module exposes Device", hasattr(mod, "Device"))
    expected_fallback = not hasattr(pysweepme, "load_source")
    used_fallback = getattr(mod.load_source, "__module__", "") != "pysweepme._utils"
    check("load_source branch matches this pysweepme",
          used_fallback == expected_fallback,
          "used fallback=%s, expected=%s" % (used_fallback, expected_fallback))

    print("\n[2] every helper module loads under a driver-qualified name")
    # so two Labjack drivers installed side by side cannot collide in sys.modules
    for helper in ("BaseClass", "html_docu", "t7_stream", "channels", "deadtime"):
        check("%s loaded as %s.%s" % (helper, DRIVER_NAME, helper),
              DRIVER_NAME + "." + helper in sys.modules)
    check("and none of them under a bare name",
          not any(h in sys.modules for h in ("t7_stream", "channels", "deadtime")),
          [h for h in ("t7_stream", "channels", "deadtime") if h in sys.modules])

    print("\n[3] declared metadata")
    dev = mod.Device()
    check("shortname set", dev.shortname == "LJ Counter", dev.shortname)
    check("description is non-empty HTML",
          isinstance(dev.description, str) and "<h3>" in dev.description)
    check("the description gives channel A's termination and its amplitude",
          "560 ohm" in dev.description and "3.67 V" in dev.description, "not mentioned")
    check("and warns off 50 ohm", "50 ohm terminator" in dev.description)
    check("and about the paralyzable turnover", "turns over" in dev.description)
    # every action the driver declares must be documented, or the buttons are
    # unexplained -- and the description is the only place the GUI shows them
    check("documents every self-test tier",
          all(name in dev.description for name in mod.Device.actions),
          [n for n in mod.Device.actions if n not in dev.description])
    check("and says tier 1 needs no cabling",
          "no cabling change" in dev.description)
    check("and that the loopback tiers drive an output pin",
          "driven as an output" in dev.description)
    check("and that it is offline-only",
          "Offline maintenance only" in dev.description)
    check("and that its width numbers are upper bounds",
          "upper bound" in dev.description)
    check("no unresolved f-string braces in the rendered HTML",
          "{" not in dev.description and "}" not in dev.description)

    print("\n[4] the thirteen output columns")
    dtm = sys.modules[DRIVER_NAME + ".deadtime"]
    check("variables are the thirteen columns",
          dev.variables == list(dtm.Correction.COLUMNS), dev.variables)
    check("units are declared for each", len(dev.units) == len(dev.variables))
    check("plottype and savetype line up",
          len(dev.plottype) == 13 and len(dev.savetype) == 13)

    print("\n[5] the GUI fields the stream path needs")
    gui = dev.set_GUIparameter()
    for field in ("Channel", "Counting time in s", "Simple mode", "Gate time in s",
                  "Gates to average", "Scan rate in Hz", "Dead-time model",
                  "Front end", "Shaping time in us", "Allow provisional tau",
                  "Pulse width at the T7 in ns", "Pulse amplitude at the T7 in V"):
        check("declares %r" % field, field in gui)
    check("Channel offers both detector chains",
          set(gui["Channel"]) == {"A_H8259", "B_R7154_590A"}, gui["Channel"])
    check("Front end offers all three, plus the default",
          set(gui["Front end"]) >= {"ORTEC_590A", "ORTEC_9302", "SRS_SR400"},
          gui["Front end"])
    check("shaping offers the switch positions",
          gui["Shaping time in us"] == ["0.5", "1.5", "3.0"],
          gui["Shaping time in us"])
    # It used to have no usable default and blocked acquisition. Communique 6
    # withheld channel B's correction, so the shaping now scales only the
    # advisory columns -- not a reason to refuse to take data, especially on a
    # channel whose front end is expected to change.
    check("and the shortest is the default",
          gui["Shaping time in us"][0] == "0.5", gui["Shaping time in us"][0])
    check("provisional tau is off by default", gui["Allow provisional tau"] is False)

    print("\n[5a] the simple path: three fields, then advanced overrides")
    # every advanced field is below its heading, so ordering carries the meaning
    order = list(gui)
    check("Channel, counting time and the mode switch come first",
          order[:4] == ["Acquisition", "Channel", "Counting time in s", "Simple mode"],
          order[:4])
    for heading in ("Advanced - gate timing", "Advanced - signal path",
                    "Advanced - loopback self-test"):
        check("%r is a section heading" % heading,
              heading in gui and gui[heading] is None, gui.get(heading, "missing"))
    for field, heading in (("Gate time in s", "Advanced - gate timing"),
                           ("Gates to average", "Advanced - gate timing"),
                           ("Scan rate in Hz", "Advanced - gate timing"),
                           ("Front end", "Advanced - signal path"),
                           ("Shaping time in us", "Advanced - signal path"),
                           ("Dead-time model", "Advanced - signal path"),
                           ("Self-test PWM pin", "Advanced - loopback self-test")):
        check("%r sits below %r" % (field, heading),
              order.index(field) > order.index(heading),
              (order.index(field), order.index(heading)))
    check("simple mode is on by default", gui["Simple mode"] is True)
    check("and the counting time is a plain number, not a dropdown",
          isinstance(gui["Counting time in s"], float) and gui["Counting time in s"] > 0,
          gui["Counting time in s"])
    # the whole point: the counting time is what governs, and it is derived into
    # a gate and a gate count that never appear in the GUI at all
    ts = sys.modules[DRIVER_NAME + ".t7_stream"]
    gate_s, n_gates = ts.plan_gates(gui["Counting time in s"], gui["Scan rate in Hz"])
    check("the default counting time derives a legal gate",
          0 < gate_s <= ts.MAX_GATE_S and n_gates >= 1, (gate_s, n_gates))
    check("and enough gates for the variance diagnostic to mean something",
          n_gates >= mod.FANO_MIN_USEFUL_GATES, n_gates)

    print("\n[5b] the two signal-path overrides default to the front end's own")
    for field in ("Pulse width at the T7 in ns", "Pulse amplitude at the T7 in V"):
        check("%r defaults to the front end" % field, gui[field] == mod.FROM_FRONTEND,
              gui[field])

    # the command-response parameters are gone on purpose, and so is the shaping
    # field's old 590A-specific name -- channel B's front end is expected to change
    for gone in ("Counter read pins", "Count time s", "Correct counting to Hz",
                 "Bus time correction in s", "Override clock",
                 "590A shaping in us"):
        check("%r no longer offered" % gone, gone not in gui)

    print("\n[6] what replaced them")
    # Hz is no longer a toggle: rates are always per second, and labelled so
    check("rate columns are always in 1/s",
          dev.units[dev.variables.index("rate_measured")] == "1/s" and
          dev.units[dev.variables.index("rate_corrected")] == "1/s", dev.units)
    # the bus-time correction existed to patch a host-timed gate; dt now comes
    # from CORE_TIMER, so there is nothing to patch
    check("dt_s is a measured column, not a fudge factor",
          "dt_s" in dev.variables and dev.units[dev.variables.index("dt_s")] == "s")
    # the clock override is no longer optional -- the preamble always runs
    ts = sys.modules[DRIVER_NAME + ".t7_stream"]
    check("the clock preamble is unconditional",
          [n for n, _ in ts.CLOCK_PREAMBLE] ==
          ["DIO_EF_CLOCK0_ENABLE", "DIO_EF_CLOCK1_ENABLE", "DIO_EF_CLOCK2_ENABLE"],
          ts.CLOCK_PREAMBLE)

    print("\n[7] the base class is untouched and still complete")
    base = sys.modules[DRIVER_NAME + ".BaseClass"]
    check("connect/disconnect still provided",
          hasattr(base.LabjackBaseClass, "connect") and
          hasattr(base.LabjackBaseClass, "disconnect"))
    # the driver no longer uses these, but they are upstream's and stay untouched
    check("upstream counter helpers still present",
          hasattr(base.LabjackBaseClass, "set_pins_to_hs_counter") and
          hasattr(base.LabjackBaseClass, "read_counter_pins"))
    check("Device no longer has configure_counter",
          not hasattr(mod.Device, "configure_counter"))


    print("\n[%s] the shared pin tables are well formed" % '8')
    # This section exists because of a one-character bug that lived here for a
    # while: a missing comma after 'AIN13' in ALL_PIN_NAMES["T7"] made Python
    # concatenate the adjacent literals into 'AIN13CIO0', so the table contained
    # neither 'AIN13' nor 'CIO0' and write_pin() refused both on a T7.
    #
    # Adjacent-literal concatenation is silent, survives review, and produces a
    # name that looks almost right in a traceback. The general check is cheap, so
    # it guards every name in the table rather than just the one that broke.
    consts = sys.modules[DRIVER_NAME + ".BaseClass"].ljm_constants
    name_re = re.compile(r"^(AIN|DIO|FIO|EIO|CIO|MIO|DAC)\d+$|^(10uA|200uA)$")

    for model, names in sorted(consts.ALL_PIN_NAMES.items()):
        malformed = [n for n in names if not name_re.match(n)]
        check("%s pin names are all well formed" % model, not malformed, malformed)
        check("%s has no duplicates" % model,
              len(names) == len(set(names)),
              [n for n in set(names) if names.count(n) > 1])

    t7 = consts.ALL_PIN_NAMES["T7"]
    # the two the concatenation actually swallowed
    check("AIN13 survived the literal list", "AIN13" in t7)
    check("CIO0 survived the literal list", "CIO0" in t7)
    check("and no name looks like two joined together",
          not [n for n in t7 if len(n) > 6 and name_re.match(n) is None],
          [n for n in t7 if len(n) > 6 and name_re.match(n) is None])

    # every CIO/FIO/EIO alias in ALL_PIN_NAMES should also be resolvable to a
    # number, because write_pin validates against one table and the rest of the
    # base class indexes the other
    for model in sorted(consts.ALL_PIN_NAMES):
        dio_map = consts.DIO_PINS[model]
        aliased = [n for n in consts.ALL_PIN_NAMES[model]
                   if n.startswith(("FIO", "EIO", "CIO", "MIO", "DIO"))]
        missing = [n for n in aliased if n not in dio_map]
        check("%s: every digital name in ALL_PIN_NAMES is in DIO_PINS too" % model,
              not missing, missing)

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
