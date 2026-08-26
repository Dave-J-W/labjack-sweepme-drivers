"""End-to-end load of the counter driver under whatever pysweepme is installed.

No LabJack hardware and no native LabJackM.dll are needed: the vendored LJM
wrapper reports the missing DLL and imports anyway, so loading, GUI-parameter
parsing, the CIO->DIO translation in configure(), and the Hz conversion in
measure() can all be exercised. The two base class methods that actually reach
the device are stubbed where a test needs to see what is passed to them.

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


def base_params(gui, **overrides):
    """A GUI parameter dict as SweepMe! would hand it over."""
    params = dict(gui)
    params["Port"] = "T4:SN440017833"
    params.update(overrides)
    return params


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
    check(
        "BaseClass loaded under driver-qualified name",
        DRIVER_NAME + ".BaseClass" in sys.modules,
    )
    expected_fallback = not hasattr(pysweepme, "load_source")
    used_fallback = getattr(mod.load_source, "__module__", "") != "pysweepme._utils"
    check(
        "load_source branch matches this pysweepme",
        used_fallback == expected_fallback,
        "used fallback=%s, expected=%s" % (used_fallback, expected_fallback),
    )

    print("\n[2] declared metadata")
    dev = mod.Device()
    check("shortname set", dev.shortname == "LJ Counter", dev.shortname)
    check(
        "description is non-empty HTML",
        isinstance(dev.description, str) and "<" in dev.description,
    )
    gui = dev.set_GUIparameter()
    for field in (
        "Counter read pins",
        "Count time s",
        "Correct counting to Hz",
        "Bus time correction in s",
        "Override clock",
    ):
        check("declares %r" % field, field in gui)

    print("\n[3] GUI parsing")
    dev.get_GUIparameter(base_params(gui))
    check(
        "serial number parsed",
        dev.parameters["serial number"] == 440017833,
        dev.parameters["serial number"],
    )
    check("counter pins parsed", dev.counter_pins == ["CIO0"], dev.counter_pins)
    check("count time parsed", dev.count_time == 1.0, dev.count_time)
    check("bus correction parsed", dev.bus_correction == 30e-6, dev.bus_correction)
    check("override clock parsed", dev.override_clock is True, dev.override_clock)
    check("variables from pin names", dev.variables == ["CIO0"], dev.variables)
    # variables must be a copy: configure() rebinds counter_pins to DIO names
    # and the columns should keep the GUI-chosen names
    check("variables is not an alias of counter_pins", dev.variables is not dev.counter_pins)

    print("\n[4] units track the Hz conversion")
    # regression: the flag used to be parsed after units were set, so rates came
    # out labelled as if they were raw counts
    dev_hz = mod.Device()
    dev_hz.get_GUIparameter(base_params(gui, **{"Correct counting to Hz": True}))
    check("units are Hz when converting", dev_hz.units == ["Hz"], dev_hz.units)

    dev_raw = mod.Device()
    dev_raw.get_GUIparameter(base_params(gui, **{"Correct counting to Hz": False}))
    check("units are blank for raw counts", dev_raw.units == [""], dev_raw.units)

    dev_multi = mod.Device()
    dev_multi.get_GUIparameter(
        base_params(gui, **{"Counter read pins": "CIO0, CIO1", "Correct counting to Hz": True}),
    )
    check("one unit per pin", dev_multi.units == ["Hz", "Hz"], dev_multi.units)
    check("one variable per pin", dev_multi.variables == ["CIO0", "CIO1"], dev_multi.variables)

    print("\n[5] empty pin list is rejected")
    dev_empty = mod.Device()
    try:
        dev_empty.get_GUIparameter(base_params(gui, **{"Counter read pins": ""}))
        check("empty pin list raises", False, "no exception raised")
    except ValueError as exc:
        check("empty pin list raises", "specify counter pins" in str(exc), exc)

    print("\n[6] configure() translates CIO to DIO without touching the columns")
    dev_cfg = mod.Device()
    dev_cfg.get_GUIparameter(base_params(gui, **{"Counter read pins": "CIO0, CIO3"}))
    dev_cfg.dev_type = "T4"
    passed = {}
    dev_cfg.set_pins_to_hs_counter = lambda pins, override_clock=True: passed.update(
        pins=list(pins), override_clock=override_clock,
    )
    dev_cfg.configure()
    check("counter pins translated to DIO", passed.get("pins") == ["DIO16", "DIO19"], passed.get("pins"))
    check("override_clock forwarded", passed.get("override_clock") is True, passed.get("override_clock"))
    check("variables still the GUI names", dev_cfg.variables == ["CIO0", "CIO3"], dev_cfg.variables)

    print("\n[7] measure() converts counts to a rate")
    # read_counter_pins() is the boundary that needs hardware, so stub it and
    # check only the arithmetic this driver adds on top
    import numpy as np

    dev_m = mod.Device()
    dev_m.get_GUIparameter(
        base_params(gui, **{"Counter read pins": "CIO0, CIO1", "Count time s": 2.0,
                            "Correct counting to Hz": True}),
    )
    dev_m.read_counter_pins = lambda count_time, bus_correction=0: np.array([100, 250])
    dev_m.measure()
    check("counts divided by gate time", list(dev_m.call()) == [50.0, 125.0], dev_m.call())

    dev_n = mod.Device()
    dev_n.get_GUIparameter(
        base_params(gui, **{"Counter read pins": "CIO0, CIO1", "Count time s": 2.0,
                            "Correct counting to Hz": False}),
    )
    dev_n.read_counter_pins = lambda count_time, bus_correction=0: np.array([100, 250])
    dev_n.measure()
    check("raw counts passed through unchanged", list(dev_n.call()) == [100, 250], dev_n.call())

    # the gate time handed to read_counter_pins must be the configured one; the
    # bus correction is applied inside the base class, not here
    seen = {}

    def spy(count_time, bus_correction=0):
        seen.update(count_time=count_time, bus_correction=bus_correction)
        return np.array([10, 20])

    dev_s = mod.Device()
    dev_s.get_GUIparameter(base_params(gui, **{"Counter read pins": "CIO0, CIO1"}))
    dev_s.read_counter_pins = spy
    dev_s.measure()
    check("count time forwarded", seen.get("count_time") == 1.0, seen.get("count_time"))
    check("bus correction forwarded", seen.get("bus_correction") == 30e-6, seen.get("bus_correction"))

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
