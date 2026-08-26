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
    check("documents the self-test action",
          "run_loopback_selftest" in dev.description)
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
    for field in ("Channel", "Gate time in s", "Scan rate in Hz", "Dead-time model",
                  "Front end", "590A shaping in us", "Allow provisional tau"):
        check("declares %r" % field, field in gui)
    check("Channel offers both detector chains",
          set(gui["Channel"]) == {"A_H8259", "B_R7154_590A"}, gui["Channel"])
    check("Front end offers all three, plus the default",
          set(gui["Front end"]) >= {"ORTEC_590A", "ORTEC_9302", "SRS_SR400"},
          gui["Front end"])
    check("shaping offers the switch positions",
          gui["590A shaping in us"][1:] == ["0.5", "1.5", "3.0"],
          gui["590A shaping in us"])
    # no usable default: tau_B is 2.2x the shaping, so a silently wrong value
    # scales every corrected rate on channel B
    check("and the first option is not a usable value",
          gui["590A shaping in us"][0] not in ("0.5", "1.5", "3.0"),
          gui["590A shaping in us"][0])
    check("provisional tau is off by default", gui["Allow provisional tau"] is False)

    # the command-response parameters are gone on purpose
    for gone in ("Counter read pins", "Count time s", "Correct counting to Hz",
                 "Bus time correction in s", "Override clock"):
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

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
