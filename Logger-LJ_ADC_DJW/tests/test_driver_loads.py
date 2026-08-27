"""End-to-end load of the driver under whatever pysweepme is installed.

No LabJack hardware and no native LabJackM.dll are needed: the vendored LJM
wrapper reports the missing DLL and imports anyway, so everything up to and
including GUI-parameter parsing can be exercised. Anything that talks to the
device cannot be, and is not attempted here.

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

EXPECTED_EF_MODES = 19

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

    version = getattr(pysweepme, "__version__", "(unknown)")
    print("driver     :", DRIVER_NAME)
    print("in folder  :", DRIVER_DIR)
    print("python     :", sys.version.split()[0])
    print("pysweepme  :", version)
    print("pysweepme exports load_source:", hasattr(pysweepme, "load_source"))

    print("\n[1] which file does this pysweepme pick as the entry point?")
    if hasattr(DeviceManager, "get_main_py_path"):
        picked = DeviceManager.get_main_py_path(DRIVER_PATH)
        check("entry point is main.py", os.path.basename(picked) == "main.py", picked)
    else:
        import inspect
        src = inspect.getsource(DeviceManager)
        check("loader references main.py", "main.py" in src)
        check("loader never references a folder-named module", (DRIVER_NAME + ".py") not in src)

    print("\n[2] load the driver module")
    mod = DeviceManager.get_driver_module(DRIVER_DIR, DRIVER_NAME)
    check("module loaded", mod is not None)
    check("module exposes Device", hasattr(mod, "Device"))
    # whichever branch of the shim ran, the base class must land under its
    # driver-qualified name so sibling Labjack drivers cannot collide
    check(
        "BaseClass loaded under driver-qualified name",
        DRIVER_NAME + ".BaseClass" in sys.modules,
    )
    check(
        "html_docu loaded under driver-qualified name",
        DRIVER_NAME + ".html_docu" in sys.modules,
    )
    expected_fallback = not hasattr(pysweepme, "load_source")
    used_fallback = getattr(mod.load_source, "__module__", "") != "pysweepme._utils"
    check(
        "load_source branch matches this pysweepme",
        used_fallback == expected_fallback,
        "used fallback=%s, expected=%s" % (used_fallback, expected_fallback),
    )

    print("\n[3] instantiate and read declared metadata")
    dev = mod.Device()
    check("instantiated", dev is not None)
    check("shortname set", dev.shortname == "Labjack Tx ADC", dev.shortname)
    check(
        "description is non-empty HTML",
        isinstance(dev.description, str) and "<h3>" in dev.description,
    )

    gui = dev.set_GUIparameter()
    check("set_GUIparameter returns a dict", isinstance(gui, dict))
    check("declares the analog read field", "Analog read pins" in gui)
    check("declares the digital read field", "Digital read pins" in gui)
    check(
        "EF mode list is populated",
        len(gui["Extended AIN mode"]) == EXPECTED_EF_MODES,
        len(gui["Extended AIN mode"]),
    )
    counter_fields = [k for k in gui if "ount" in k]
    check("no counter fields are exposed", not counter_fields, counter_fields)

    print("\n[4] parse GUI parameters the way SweepMe! would (basic AIN + DIO)")
    params = dict(gui)
    params["Port"] = "T4:SN440017833"
    params["Extended AIN mode"] = "None (disabled)"
    dev.get_GUIparameter(params)
    check(
        "serial number parsed",
        dev.parameters["serial number"] == 440017833,
        dev.parameters["serial number"],
    )
    check("analog pins parsed", dev.analog_in == ["AIN1", "AIN2"], dev.analog_in)
    check("digital pins parsed", dev.digital_in == ["EIO0", "FIO4"], dev.digital_in)
    # note the trailing space on the analog names: the disabled EF mode
    # contributes an empty name suffix. Upstream behaviour, and it reaches
    # saved column headers, so it is asserted rather than quietly tolerated.
    check(
        "variables built",
        dev.variables == ["AIN1 ", "AIN2 ", "EIO0", "FIO4"],
        dev.variables,
    )
    check("units built", dev.units == ["V", "V", "", ""], dev.units)

    print("\n[5] an EF mode with config, and the T7-only thermocouple guard")
    dev2 = mod.Device()
    p2 = dict(gui)
    p2["Port"] = "T7:SN470012345"
    p2["Extended AIN mode"] = "Avg, Max, Min"
    p2["EF config string"] = "A: 100, B:3"
    dev2.get_GUIparameter(p2)
    check("EF config parsed to floats", dev2.ef_config == {"A": 100.0, "B": 3.0}, dev2.ef_config)
    check("EF mode index non-zero", dev2.adc_ef_mode.index != 0, dev2.adc_ef_mode.index)

    tc_modes = [k for k in gui["Extended AIN mode"] if k.startswith("Thermocouple type")]
    if tc_modes:
        dev3 = mod.Device()
        p3 = dict(gui)
        p3["Port"] = "T4:SN440017833"
        p3["Extended AIN mode"] = tc_modes[0]
        p3["EF config string"] = ""
        try:
            dev3.get_GUIparameter(p3)
            check("thermocouple on T4 rejected", False, "no exception raised")
        except ValueError as exc:
            check("thermocouple on T4 rejected", "only available with T7" in str(exc), exc)

    print("\n[6] counter code is gone from the driver but intact in the base class")
    check("Device has no configure_counter", not hasattr(mod.Device, "configure_counter"))
    base = sys.modules[DRIVER_NAME + ".BaseClass"]
    check(
        "base class still offers set_pins_to_hs_counter",
        hasattr(base.LabjackBaseClass, "set_pins_to_hs_counter"),
    )
    check(
        "base class still offers read_counter_pins",
        hasattr(base.LabjackBaseClass, "read_counter_pins"),
    )
    check("counter_pins still initialised to []", mod.Device().counter_pins == [])


    print("\n[%s] the shared pin tables are well formed" % '7')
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
