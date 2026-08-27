# Tests

Three scripts, no test framework, no repo dependencies. They exist because this
driver has to load its base class from a path, and the supported way to do that
differs across the SweepMe! versions it must run on — see
[SweepMe! and Python compatibility](../README.md#sweepme-and-python-compatibility).

Re-run them after upgrading SweepMe!, or after touching the import block at the
top of `main.py`.

SweepMe! only ever loads `main.py`, so this folder is inert as far as the
application is concerned.

## `test_load_source_shim.py`

Runs the real header of `main.py` against a stubbed `pysweepme` — once shaped
like SweepMe! 1.5.6 with no `load_source` anywhere, once like 1.6.1.1+ with it
exported — and checks the right branch is taken each time, that the fallback
actually loads a module, and that it registers under the driver-qualified name
two sibling drivers rely on to avoid colliding.

Needs nothing but a Python 3 interpreter:

```bash
python tests/test_load_source_shim.py
```

8 checks. Worth running under both an old and a new Python, since the point of
the shim is that it does not care whether `imp` still exists:

```bash
py -3.9  tests/test_load_source_shim.py
py -3.12 tests/test_load_source_shim.py
```

## `test_driver_loads.py`

Loads the driver for real through `pysweepme.DeviceManager`, then instantiates
it and drives GUI-parameter parsing: serial-number extraction, analog and
digital pin lists, variable and unit construction, EF config string parsing, and
the T7-only thermocouple guard. Also asserts the counter code is absent from the
driver and still present in the base class.

Needs `pysweepme` and `numpy`; skips cleanly with a message if `pysweepme` is
missing. **No LabJack hardware and no `LabJackM.dll` required** — the vendored
LJM wrapper prints a complaint about the missing DLL and imports anyway, which
is what makes this possible.

```bash
python tests/test_driver_loads.py
```

24 checks. To pin a particular SweepMe! line, install the matching `pysweepme`
into a throwaway venv. `1.5.6.17` is the newest of the 1.5.6 line on PyPI and
`1.5.8.4` the newest published at all; 1.6.x is tagged on GitHub but not
released to PyPI, which is why the 1.6.1.1+ branch is covered by the stub test
above rather than here.

```bash
python -m venv /tmp/v156
/tmp/v156/bin/pip install pysweepme==1.5.6.17 numpy
/tmp/v156/bin/python tests/test_driver_loads.py
```

On Windows the venv puts the interpreter at `\Scripts\python.exe` rather than
`/bin/python`.

## `test_selftest_action.py`

Drives both hardware self-test tiers against a fake T-series device. The fake is
honest about the two things the tiers rest on: its internally grounded channel
returns noise whose amplitude falls with the resolution index, and reads take
longer at a higher index, so the tier-1 noise section exercises real pass/fail
logic rather than always agreeing. Its DACs are optionally jumpered to AIN0/AIN1
with a settable gain and offset, so a known converter fault can be injected and
the ladder checked for catching it.

Two fake behaviours are load-bearing and easy to get wrong:

- **Config registers must be answered before the voltage branch.** `AIN0_RANGE`
  also `startswith("AIN")`; answering it with a voltage made every read-back and
  every restore look broken.
- **Busy-wait, do not sleep,** for the per-read cost. Windows' sleep granularity
  is ~15 ms, so `sleep(2e-5)` and `sleep(1.6e-4)` both take about 15 ms and the
  ordering the timing check looks for vanishes.

Also covers: tier 1 driving nothing and changing no pin direction, the busy
refusals including the inverted `is_run_stopped` sense, the jumper probe
distinguishing a missing cable from a plausible floating reading, a T4 skipping
the T7-only sections rather than failing, every AIN setting and both DACs
restored against a full snapshot, a stale `selftest.py` costing two buttons
rather than the driver, and the report keeping its failure reason.

Needs `pysweepme` and `numpy`; skips cleanly without them.

```bash
python tests/test_selftest_action.py
```

## What is not covered

Anything that talks to a LabJack. `connect()`, `configure()`, `measure()`, and
every EF register read and write need the native LJM library and real hardware.
All three scripts stop short of that boundary deliberately, so they can run
anywhere; passing them says the driver loads, parses its configuration correctly
and drives its own self-test logic correctly — not that it measures correctly.

For that last part there are the two self-test **actions**, which do need a
device: `run_self_test` needs no cabling at all and `run_self_test_loopback`
needs one jumper. See
[Hardware self-test](../README.md#hardware-self-test) in the driver README.
