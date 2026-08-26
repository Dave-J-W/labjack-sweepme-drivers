# How the tests run on this machine

Notes for whoever picks this up. Nothing here needs a LabJack.

## There is no `python` on PATH

`python` resolves to the Windows Store stub and fails. Anaconda is installed but
not on PATH. Find the interpreters with:

```bash
cat ~/.conda/environments.txt
```

which on this machine gives three, and each is used for a different reason:

| Interpreter | Version | Why this one |
|---|---|---|
| `~/AppData/Local/anaconda3/python.exe` | 3.12.4 | `imp` is **gone** here — proves the `load_source` shim's fallback path. scipy is ABI-broken (numpy 2.5.1 vs scipy 1.13.1) and *throws*, which is itself worth knowing |
| `~/AppData/Local/anaconda3/envs/LSS_reader/python.exe` | 3.9.23 | Same minor version SweepMe! 1.5.6 ships. scipy **works** here, so it is where the Lambert-W cross-check actually runs |
| a throwaway venv (below) | 3.9.23 | Has real `pysweepme`, for anything that loads the driver |

Run the pure-logic suites on **both** 3.9 and 3.12. Several of them exist
specifically because behaviour differs between those two.

## The venv, for anything that imports the driver

Four of the suites load `main.py` through `pysweepme.DeviceManager`, so they need
it installed. Build a throwaway venv from the 3.9 interpreter:

```bash
PY39="$HOME/AppData/Local/anaconda3/envs/LSS_reader/python.exe"
"$PY39" -m venv /tmp/venv156
/tmp/venv156/Scripts/python.exe -m pip install pysweepme==1.5.6.17 numpy
```

On Windows the venv interpreter is `Scripts/python.exe`, **not** `bin/python`.

In Git Bash `/tmp` resolves to `C:/Users/<you>/AppData/Local/Temp`, so it is a
real writable directory and survives between sessions. Check before rebuilding:

```bash
/tmp/venv156/Scripts/python.exe -c "import pysweepme, numpy, sys; print(sys.version.split()[0], pysweepme.__version__, numpy.__version__)"
```

`3.9.23 1.5.6.17 2.0.2` means it is good and the build step above can be skipped.

### If you are Claude Code, you will build a second one

The harness directs temp files to a session scratchpad instead of `/tmp`:

```
C:/Users/<you>/AppData/Local/Temp/claude/<project-slug>/<session-uuid>/scratchpad
```

so an agent following its own instructions ends up with `<scratchpad>/venv156`
alongside the `/tmp` one. Both work; they are byte-for-byte the same install.
Two things to know:

- **The `<session-uuid>` changes every session, so never copy a scratchpad path
  into a file.** Derive it from the scratchpad path the harness gives you, or
  just use `/tmp/venv156` and skip the duplicate — it is the shared one, and
  it is what the run-all block below expects.
- Check `/tmp/venv156` first. Building a venv and installing pysweepme takes a
  few minutes for nothing if one already exists.

Version choice matters:

- **1.5.6.17** is the newest 1.5.6-line release on PyPI, and `run.ini` records
  SweepMe! 1.5.6.30 — so this is the closest thing to the target install.
- **1.5.8.4** is the newest published at all. Worth a second run occasionally.
- **1.6.x exists only as a GitHub tag**, never on PyPI. That is why the
  `pysweepme.load_source` branch of the shim is covered by a stub rather than by
  a real install.

## No hardware, and no `LabJackM.dll`

This is the thing that makes everything testable and it is not obvious: the
vendored LJM Python wrapper **prints a complaint about the missing DLL and
imports anyway**. So `main.py`, the base class, and all the helpers load fine on
a machine that has never seen a LabJack. Only calls that actually reach the
device fail, and those are stubbed.

Expect this on stderr and filter it out, it is not an error:

```
Cannot load the LJM library LabJackM.dll...
```

## Test style — plain scripts, no framework

Every suite is a standalone script with a `check(label, cond, detail)` helper
that prints `  PASS  ` / `  FAIL  `, appends failures to a list, prints
`all checks passed` as its **last line**, and exits 1 if anything failed. That
last-line contract is what the run-all loop below greps for.

Suites needing `pysweepme` print `SKIP: ...` and **exit 0** rather than failing,
so the pure-logic ones can be run anywhere.

Paths are derived from `__file__`, never hardcoded — `DRIVER_PATH` is the tests
folder's parent, `DRIVER_DIR` its parent. That matters because the driver loads
its base class under a *folder-name-qualified* module name, so the tests keep
working if the folder is renamed.

## Faking the device

The driver reaches LJM through the base class, so substitute it there:

```python
mod  = DeviceManager.get_driver_module(DRIVER_DIR, DRIVER_NAME)
base = sys.modules[DRIVER_NAME + ".BaseClass"]
base.ljm = FakeLJM()          # <- the injection point
```

A fake needs `eWriteName`, `eReadName`, `namesToAddresses`, `eStreamStart`,
`eStreamRead`, `eStreamStop`. Keeping a `registers` dict and serving reads from
it is enough to make the enable read-back meaningful.

Then set what `connect()` would normally have set, because the tests skip it:

```python
dev.handle   = 1
dev.dev_type = "T7"                              # base class methods need it
dev.infos    = {"FIRMWARE_VERSION": 1.0300}      # initialize() checks it
```

Forget `dev_type` and you get `KeyError: None` from deep inside the base class.

## Running everything

```bash
PY39="$HOME/AppData/Local/anaconda3/envs/LSS_reader/python.exe"
PY312="$HOME/AppData/Local/anaconda3/python.exe"
V="/tmp/venv156/Scripts/python.exe"

fail=0
run() { o=$(timeout 200 "$1" "$2" 2>&1); l=$(echo "$o"|tail -1)
        printf "  %-30s %s\n" "$(basename $2)" "$l"
        case "$l" in *"all checks passed") ;; *) fail=1;; esac; }

for t in test_channels test_frontends test_deadtime test_t7_stream test_loopback_selftest; do
    run "$PY39"  "Logger-LJ_DJW_Counter/tests/$t.py"
    run "$PY312" "Logger-LJ_DJW_Counter/tests/$t.py"
done
for t in test_load_source_shim test_driver_loads test_measure test_selftest_action; do
    run "$V" "Logger-LJ_DJW_Counter/tests/$t.py"
done
run "$PY312" Logger-LJ_ADC_DJW/tests/test_load_source_shim.py
run "$V"     Logger-LJ_ADC_DJW/tests/test_driver_loads.py
echo "OVERALL: $([ $fail -eq 0 ] && echo PASS || echo FAIL)"
```

Use `timeout` — see the rollover gotcha below.

## Gotchas that cost me time

**Heredocs mangle backslashes.** Writing Python via `<<'PYEOF'` in this shell
collapses `\\n` to a real newline, so a pattern like `'print("\\n[6] ...")'`
silently fails to match, and a string literal written that way becomes a syntax
error. Use `chr(10)` instead of `"\n"`, or use the Edit tool for anything
containing escapes. I broke three test files this way before spotting it.

**Don't split paths on `:`.** `${var%%:*}` eats the drive letter. Use another
delimiter or pass paths separately.

**Quote every path.** The repo lives in `Labjack Drivers`, with a space.

**`except X as exc` unbinds after the block.** Capture `str(exc)` into a variable
inside the `except` if you need it later, or you get
`UnboundLocalError: local variable 'exc' referenced before assignment`.

**`sys.stdlib_module_names` is 3.10+.** Fine in a test that only runs on 3.12,
fatal in one that also runs on 3.9. Use `try: import imp` instead.

**Long-running loops spin against the real clock.** The self-test's rollover
scope defaults to 210 s, and the fake serves reads instantly, so it burns 210
real seconds doing nothing. That duration is a GUI parameter precisely so tests
can cut it to 0.2 s — see `gui_params()` in `test_selftest_action.py`. A
`timeout` on the runner is a good backstop.

**`message_log()` raises headless.** It writes to a SweepMe! temp logbook that
does not exist outside the application, so any driver code path calling it dies
under `pysweepme`. The driver routes notifications through a guarded `_notify()`
for this reason; keep it that way.

**Verify edits landed, don't trust the report.** A string-replace anchored on
text an earlier change had already rewritten writes nothing and says nothing.
`grep` for the result afterwards.

## Where the checks are asserted against physics

Several suites assert numbers straight out of `docs/` — the per-channel budget
tables, the loopback ladder geometries, the break-even figures. That is
deliberate: if a communique is revised and the code is not, a test fails and
names the discrepancy. `docs/analysis/*.py` are the scripts those numbers came
from, and they run standalone (the ones importing scipy need the 3.9 env).
