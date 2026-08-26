"""Exercise main.py's load_source shim against both pysweepme generations.

The driver has to load its base class from a path. `imp.load_source` was removed
in Python 3.12; `pysweepme.load_source` only exists from pysweepme 1.6.1.1. This
checks that main.py works either side of that, by running the real header of
main.py against a stubbed pysweepme -- once shaped like SweepMe! 1.5.6 (no
load_source anywhere) and once like 1.6.1.1+ (load_source exported).

Needs no pysweepme, no numpy, no LabJack hardware. Run it with any Python 3.x:

    python tests/test_load_source_shim.py
"""
import io
import os
import shutil
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
DRIVER = os.path.dirname(TESTS_DIR)

FOLDERMANAGER = "def addFolderToPATH(path_to_add: str = '') -> bool:\n    return True\n"

failures = []


def check(label, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + label + ((" -- " + str(detail)) if detail else ""))
    if not cond:
        failures.append(label)


def make_fake_pysweepme(root, with_load_source):
    """Build a minimal pysweepme package; mimics 1.5.6 unless with_load_source."""
    pkg = os.path.join(root, "pysweepme")
    os.makedirs(pkg)
    init = "from . import FolderManager\nfrom .FolderManager import addFolderToPATH\n"
    if with_load_source:
        init += "from ._utils import load_source\n"
        with io.open(os.path.join(pkg, "_utils.py"), "w", encoding="utf-8") as fh:
            fh.write(
                "def load_source(modname, filename):\n"
                "    raise AssertionError('SENTINEL: pysweepme branch taken')\n",
            )
    with io.open(os.path.join(pkg, "__init__.py"), "w", encoding="utf-8") as fh:
        fh.write(init)
    with io.open(os.path.join(pkg, "FolderManager.py"), "w", encoding="utf-8") as fh:
        fh.write(FOLDERMANAGER)


def driver_header():
    """The real main.py, truncated just before the first load_source() call."""
    with io.open(os.path.join(DRIVER, "main.py"), encoding="utf-8") as fh:
        src = fh.read()
    marker = "Labjack_T_Series_BaseClass = load_source("
    if marker not in src:
        msg = "marker not found in main.py; this test needs updating"
        raise AssertionError(msg)
    return src[: src.index(marker)]


def run(with_load_source):
    """Exec main.py's header against a stub pysweepme, return its load_source."""
    root = tempfile.mkdtemp()
    try:
        make_fake_pysweepme(root, with_load_source)
        saved_path, saved_mods = list(sys.path), dict(sys.modules)
        for name in [m for m in sys.modules if m.split(".")[0] == "pysweepme"]:
            del sys.modules[name]
        sys.path.insert(0, root)
        try:
            ns = {"__file__": os.path.join(DRIVER, "main.py"), "__name__": "driver_under_test"}
            exec(compile(driver_header(), "main.py", "exec"), ns)  # noqa: S102
            return ns["load_source"]
        finally:
            sys.path[:] = saved_path
            sys.modules.clear()
            sys.modules.update(saved_mods)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main():
    try:
        import imp  # noqa: F401,PLC0415
        has_imp = True
    except ImportError:
        has_imp = False
    print("driver     :", DRIVER)
    print("python     :", sys.version.split()[0], "| imp importable:", has_imp)

    print("\n[1] pysweepme shaped like SweepMe! 1.5.6 (no load_source)")
    load_source = run(with_load_source=False)
    check("header executed and load_source is defined", callable(load_source))
    check(
        "fallback used, not pysweepme's",
        getattr(load_source, "__module__", "") == "driver_under_test",
    )

    tmp = tempfile.mkdtemp()
    try:
        target = os.path.join(tmp, "sample_mod.py")
        with io.open(target, "w", encoding="utf-8") as fh:
            fh.write("VALUE = 'loaded'\n\n\ndef greet():\n    return 'hi'\n")

        mod = load_source("Some-Driver.BaseClass", target)
        check("loaded module exposes its attributes", mod.VALUE == "loaded" and mod.greet() == "hi")
        check(
            "registered in sys.modules under qualified name",
            sys.modules.get("Some-Driver.BaseClass") is mod,
        )
        check("module __name__ is the qualified name", mod.__name__ == "Some-Driver.BaseClass")

        # the driver-name-qualified trick: two names must give two modules, so
        # sibling Labjack drivers can carry different base class versions
        again = load_source("Other-Driver.BaseClass", target)
        check("same file under a second name gives a distinct module", again is not mod)

        try:
            load_source("Missing.Mod", os.path.join(tmp, "does_not_exist.py"))
            check("missing file raises", False, "no exception raised")
        except (FileNotFoundError, ImportError):
            check("missing file raises", True)
        finally:
            sys.modules.pop("Some-Driver.BaseClass", None)
            sys.modules.pop("Other-Driver.BaseClass", None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[2] pysweepme shaped like 1.6.1.1+ (load_source exported)")
    load_source_new = run(with_load_source=True)
    try:
        load_source_new("x", "y")
        check("pysweepme's load_source preferred when present", False, "sentinel never raised")
    except AssertionError as exc:
        check("pysweepme's load_source preferred when present", "SENTINEL" in str(exc))
    except Exception as exc:  # noqa: BLE001
        check("pysweepme's load_source preferred when present", False, repr(exc))

    print("\n" + ("%d FAILED" % len(failures) if failures else "all checks passed"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
