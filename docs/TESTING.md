# How the tests run on this machine

Notes for whoever picks this up. Two independent halves:

- **[Host-side suites](#there-is-no-python-on-path)** — everything down to
  "where the checks are asserted against physics". **Nothing there needs a
  LabJack.** Passing means the driver loads and computes correctly against known
  inputs.
- **[Bench validation](#bench-validation-on-real-hardware)** — the last part.
  Needs a T7, a jumper wire, and eventually a PMT. This is the half that tells
  you it *measures* correctly.

Neither substitutes for the other.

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

Five of the suites load `main.py` through `pysweepme.DeviceManager`, so they need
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
dev.infos    = {"dev_type": "T7", "SN": 470012345, "CNXN": "USB",
                "FIRMWARE_VERSION": 1.0300}      # initialize() checks it
```

Forget `dev_type` and you get `KeyError: None` from deep inside the base class.
`initialize()` needs only `FIRMWARE_VERSION`, but the tier-1 self-test tables the
whole `get_infos()` dict and checks the model, so a bare firmware version makes
it report "device reports as a T7 (got None)".

Two things a fake needs for the self-test that a measurement never asks for:

- **`CORE_TIMER` on a direct `eReadName`.** Tier 1 times it against the host
  clock — outside the scan list entirely — so returning `registers.get(...)`
  gives 0 twice and a measured 0 MHz. `test_selftest_action.py`'s fake derives it
  from real elapsed time and wraps at 2³².
- **Counts that are not from the PWM.** The tier-2 jumper probe has to tell a PMT
  left on the terminal apart from the loopback, so the fake needs a
  `quiescent_hz` it can add on top.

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
run "$V"     Logger-LJ_ADC_DJW/tests/test_selftest_action.py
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

---

# Bench validation on real hardware

Everything above runs on a laptop. This part does not. The host suites
deliberately **do not cover** `connect()`, `configure()`, `measure()`,
`eStreamStart` onward, or any EF register access — those need the native library
and a device, and are driven by fakes in the suites. So a green suite tells you
the arithmetic is right, not that the T7 is counting.

Work through this in order. Steps 1–7 need **no PMT**; only step 8 does.
Step 4 needs no cabling change at all.

## Step 1 — the pin, which is the easy thing to get wrong

The loopback jumper goes from an FIO output to **the selected channel's own
counter pin**. This rig is wired to CIO0 and CIO1:

| `Channel` | Counter pin | Jumper FIO0 to | Clock the test uses |
|---|---|---|---|
| `A_H8259` | DIO16 = **CIO0** | CIO0 | **Clock2** |
| `B_R7154_590A` | DIO17 = **CIO1** | CIO1 | **Clock1** |

**Not CIO2.** DIO18/CIO2 is the conflict-free counter *in general*, and earlier
revisions of the design specified it, but it is not what is connected here.

Note the inversion, which reads backwards: CIO0 is tested with Clock**2** and
CIO1 with Clock**1**, because each counter is blocked by the *other* 16-bit
clock. You do not choose the clock — `resolve_clock()` derives it from the
counter pin, and the loopback tiers refuse if it disagrees with the
channel's declared `loopback_clock`. If you see that error, the jumper is on the
wrong pin.

FIO0 is the default because it is on the **screw terminals**, so it is the
easiest jumper to reach the DB15 counter pins. Only FIO0 and FIO2–FIO5 can do
PWM Out on a T7; anything else raises.

## Step 2 — physical prep

1. **Disconnect the PMT from the counter terminal.** The driver prints a
   reminder but cannot enforce it. A detector left connected adds its own edges
   to the PWM's, and every count comes out high.
2. Fit the jumper FIO0 to the pin from step 1. Keep it **short** — step 7
   explains why wire length changes what the measurement is worth.
3. While you are in there: confirm **channel A is terminated 560 Ω at the T7,
   not 50 Ω.** The H8259 gives +2.0 V into 50 Ω against a ~2.1 V threshold, so a
   50 Ω terminator sits the pulse *below* threshold. The resulting loss is
   amplitude-dependent and no dead-time model describes it. 560 Ω puts 3.67 V at
   the pin.

## Step 3 — run a tier at the end of a short run

Every tier needs a device handle, but refuses to run while a measurement is
configured — tiers 2 and 3 need a DIO_EF clock, and that clock blocks one of the
counters. The end-of-run self-tests give exactly that state:

1. Select the device in the sequencer, with a one-point sequence.
2. Under **End-of-run self-tests**, tick the tier you want (and only that one,
   unless the cabling suits several).
3. **Start the run.** It measures one point. `unconfigure()` then tears the
   stream down while the handle stays open, and `deinitialize()` runs the ticked
   tier on that handle.
4. **Untick the tier** before the next real run — the checkbox is saved with the
   sequence.

The `run_self_test*` action buttons still exist. On SweepMe! 1.5.7.9 an action
clicked outside a run is expected to have no open connection and to refuse with
`open connection` — this is what the SR400 driver measured on 2026-11-10, and has
not yet been checked on this driver. **Worth recording at the bench:** click
`run_self_test` once after a run, and note whether it refuses or runs.

Refusals arrive as a message box, never as an exception, and each names what to
do:

| Message contains | Cause |
|---|---|
| `open connection` | never connected; run a point first |
| `stop the sequencer` | a measurement is still configured |
| `being stopped` | a run is mid-teardown; let it finish |
| `pick a different 'Self-test PWM pin'` | the PWM pin and the counter pin are the same (tiers 2–3 only) |

Note the `is_run_stopped()` asymmetry, which is easy to get backwards: it returns
"the user asked for the current run to stop", **not** "a run is active". Outside
a run it is simply `False`, so only `True` is meaningful — refusing on
`not is_run_stopped()` would refuse every click on an idle device.

## Step 4 — tier 1 first: `run_self_test`, seconds, no cabling

Run this before touching a cable. It **never drives an output pin**, so it is
safe on an unmodified rig, and it is the only tier you can run without deciding
anything about FIO0.

It tests against the T7's own reference rather than an injected signal:
`CORE_TIMER` is a 40 MHz ramp arriving through the scan list, so the timebase,
the 32-bit reconstruction and the gate arithmetic are all checkable **with
nothing connected**. Sections, in order:

| Section | What a failure means |
|---|---|
| device and firmware | below 1.0071 the timer registers cannot be streamed at all |
| state found on entry | Clock0 enabled is the T7 factory default and blocks **both** CIO0 and CIO1 — reported, not silently fixed, because it explains any past zero-count run |
| clock preamble takes effect | the preamble wrote but the register did not clear |
| counter enable and stream start | two causes, told apart by the error text. **A clock conflict**: the enable write succeeds and the counter sits at zero, which is what the read-back catches. **LJM error 1320, `LJME_DIGITAL_AUTO_RECOVERY_ERROR_DETECTED`**: LJM refuses the scan list because its first channel can return `0xFFFF`, so it would have nowhere safe to mark a buffer overrun. A code fault — the list must lead with `t7_stream.GUARD_CHANNEL`. See below |
| timebase | `CORE_TIMER` vs the host clock. Bounds the crystal rather than measuring it, but a core/1 vs core/2 mix-up shows as 100 % |
| 32-bit reconstruction | `STREAM_DATA_CAPTURE_16` misplaced — the reconstructed timer is then wrong by a factor of thousands, not a percent |
| gate length | the scan clock and `CORE_TIMER` disagree by more than 1e-4, i.e. the `TIMING_FAULT` rule firing for real |
| sustained read | LJM `-9999` sentinels: the device buffer overflowed and samples are gone |
| quiescent count rate | **reported, never asserted.** With a detector attached this is its dark rate; with nothing attached it means a floating input or pickup |
| gate plan | `plan_gates()` recomputed against the rate the device actually achieved |

The quiescent rate is the one to read before going further: anything it sees adds
to every loopback count in tiers 2 and 3, so the report says to disconnect the
PMT if it is high.

#### LJM error 1320 at stream start

Found by tier 1 on 2026-12-02 — T7 SN470029281, firmware 1.0299, USB — and the
first thing this suite caught that the host tests could not have. The device was
clean: all three clocks disabled, neither counter enabled, every check above the
stream-start line passing. `eStreamStart` refused anyway.

LJM inspects **the first channel of the scan list only** to find where a scan
buffer overrun happened, because that is where the firmware writes its `0xFFFF`
gap marker. If that channel can itself return `0xFFFF`, LJM cannot tell a gap
from data and declines. Every register this driver wants — `DIO#_EF_READ_A`,
`CORE_TIMER`, `STREAM_DATA_CAPTURE_16` — is on LabJack's can-return-`0xFFFF`
list; the analogue inputs and the `*_STATE` registers are the ones that cannot.
The scan list now leads with `CIO_STATE`, which is discarded on arrival.

Two things about this are worth remembering rather than just the fix:

- **LabJack documents 1320 as an `eStreamRead` error.** On this LJM it arrives
  from `eStreamStart`, before a single scan exists. If you are matching a
  symptom against their page, the function name will not match.
- **The suppression config is not the fix.**
  `LJM_STREAM_DIGITAL_AUTO_RECOVERY_ERROR_DETECTION_DISABLED` removes the
  refusal and leaves the hazard: LJM still uses channel 0 to place its dummy
  scans, so after a real overrun they land at the wrong offset and move a gate
  boundary with nothing said. Tier 1's own `sustained read` check counts `-9999`
  sentinels and would be reading them in the wrong places.

The host suite cannot reach this — a fake LJM accepts any scan list you hand it.
What it can do is hold the shape: `test_t7_stream.py` block `[9]` asserts the
guard leads, that it is a register certified never to return `0xFFFF`, and that
no `0xFFFF`-capable register can take the lead again.

## Step 5 — tier 2: `run_self_test_loopback`, ~5 s, one jumper

Runs the two tests that need an exactly-known pulse train. It probes for the
jumper first — see step 5a — and stops without changing anything if it is
missing.

**The gate is pinned to 0.1 s** for both loopback tiers, whatever the
measurement is set to, so the expected counts are always the documented ones.
(Before this the self-test reused the measurement's gate, which meant simple
mode's derived 0.05 s silently halved every reference number below. Fixed; no
longer something to remember.)

### Test 1 — plumbing

One PWM geometry: `roll=800`, `config_a=400`, `divisor=1`. On the 80 MHz core
clock that is a 12.5 ns tick, so:

- **100 kHz**, 50 % duty — 5 µs high, 5 µs low
- at a 0.1 s gate, **exactly 10 000 counts**

Exactly, not approximately: source and gate share the same crystal, so the
expected count is an integer and any deviation is the chain losing or inventing
edges rather than noise. That one number validates the counter enable, the 32-bit
LSW/MSW reconstruction, the stream differencing and `scans_per_gate` at once.

The tolerance is **two-sided** — `0.999 ≤ ratio ≤ 1 + 1/expected`, so at 10 000
expected the pass window is measured ∈ **[9990, 10001]**. Two-sided on purpose:
over-counting is not a lesser fault than under-counting. It looks like *negative*
dead time — a super-linear response no correction model can represent — so it has
to be caught, not fitted.

> **Read the raw counts, not just `pass`.** The window is lopsided: 0.999 on the
> low side is 10 counts at 10 000 expected, where the high side allows 1. A
> ~5-count shortfall passes. If you care about small systematics, look at `ratio`
> in the sidecar rather than trusting the boolean.

`diagnosis` names the failure mode for you:

| `ratio` | `diagnosis` says | What to actually do |
|---|---|---|
| < 0.01 | jumper missing, wrong counter pin, or clock conflict | Check the jumper seats. Re-check step 1's pin. Clock0 is enabled by factory default and blocks **both** CIO0 and CIO1 |
| ≈ 0.5 or ≈ 2.0 | 32-bit LSW/MSW recombination wrong, or `STREAM_DATA_CAPTURE_16` misplaced | A code fault, not a wiring one. The capture register must *immediately* follow each 32-bit register in the scan list |
| > 1.0 | ringing or double counting on the jumper | Shorten the jumper. Worth fixing — it mimics negative dead time |
| slightly < 1 | edges missed at this width or period | Run tier 3 (step 6) to find where |

### Test 2 — gate scaling

The same 100 kHz PWM across three gate lengths: **0.01 s, 0.1 s, 1.0 s** →
expected **1 000 / 10 000 / 100 000** counts. These are fixed in the test,
independent of the GUI gate. This is what catches a `scans_per_gate` arithmetic
error, which test 1 alone cannot see because it uses a single gate length.

Check `worst_abs_error_counts` in the summary. It should be **≤ ~1 count**.

## Step 5a — the jumper probe, which does not ask

Tier 2 measures with the PWM **off**, then **on**. The difference is the jumper.

Comparing the two rather than looking for "any counts" is the whole point: a PMT
left on the counter terminal produces plenty of counts, and a probe that just
looked for counts would report a cable that is not there — after which every
ladder below would fail for the wrong reason. A high PWM-off count is reported as
what it is, with the terminal named.

If the jumper is missing the action names both pins, says nothing else was
changed, and stops. Nothing to interpret.

## Step 6 — tier 3: `run_self_test_loopback_full`, ~9 min, same jumper

One action, adding tests 3–6 to tier 2's. Everything below is part of it.

### Test 3 — rollover

`CORE_TIMER` is 32 bits at 40 MHz, so it wraps every **107.37 s**. The wrapped
difference is reasoned about everywhere in this design; this is the only thing
that exercises it for real.

- Leave `Self-test rollover in s` at **210** — comfortably past one wrap. Below
  107.4 s the modular path is never crossed, and the report says so explicitly
  rather than claiming a pass. It does **not** fail in that case: the duration is
  a GUI parameter precisely so it can be cut, and the suite cuts it to 0.2 s.
- Expect `core_timer_wraps` **≥ 1** in the result.
- The metric is the **worst single gate**, not an average: a rollover bug shows
  up as one wildly wrong gate, which an average would bury. Any gate off by
  **> 1.0 count** lands in `bad_gates` (first 10 kept) and fails the test.

### Tests 4–6 — the width ladders

Needed if test 1 came back slightly low, or if you want a measured τ instead of a
datasheet-reasoned one.

Three ladders, each holding one thing fixed so a shortfall is attributable:

| Ladder | Sweep | Held fixed | Measures |
|---|---|---|---|
| 4, frequency | 10 kHz → 40 MHz at 50 % duty | duty cycle | `min_period_ns` |
| 5, high time | `config_a` 800 → 1 at `roll=8000` | period ~100 µs, so the gap can never be the limit | `min_high_ns` |
| 6, low time | `roll` 8000 → 18 at `config_a=16` | high time 200 ns | **`min_low_ns`** |

Ladder 6 is the one that matters: it measures the **counter's re-arm interval**,
which is the term that actually enters τ. All of channel A's ±12.5 ns τ
uncertainty is that unmeasured re-arm.

Pass here is **one-sided** (`passes()`, shortfall only), because the ladders walk
*down* until edges start being missed. Over-counting is caught separately by
`detect_extra_edges()` and reported as `extra_edges` — a non-zero count there
means ringing, and it fails.

### The criterion that decides whether this was worth doing

`recommend_tau()` maps `min_low_ns` onto driver τ parameters, and the band it
produces is **asymmetric on purpose**: τ_min keeps the 25 ns synchroniser floor
rather than the measured `min_low`, because the measurement is an *upper bound*
inflated by the loopback's own source impedance, and using it as a lower bound
too would understate the uncertainty.

The consequence, stated plainly:

| `min_low` measures | Resulting band | Verdict |
|---|---|---|
| ~25 ns | ±13 ns | The advertised win. 1 % ceiling moves 800 kcps → ~3.3 Mcps |
| ~50 ns | ±25 ns | Barely better than the ±32 ns a-priori band |
| **> ~90 ns** | worse than ±32 ns | **Worse than not calibrating.** Do not ship it |

If you land above ~90 ns: **shorten the jumper and re-run.** The loopback drives
an FIO output (~550 Ω) into a CIO input (~180 Ω) — ~730 Ω total against ~230 Ω
for a real 50 Ω driver, so the path is about **3× slower than production**, and a
50 ns `min_low` is entirely plausible from the cable alone. Every `min_high` and
`min_low` this test reports is a **conservative upper bound, not a dead time.**

## Step 7 — the sidecar, and why the cable field is load-bearing

Results are written to `loopback_selftest_<channel>.json` in the driver folder,
and a one-line summary is returned to the GUI. Keys: `schema`, `timestamp_utc`,
`device`, `pins`, `cable`, `stream`, `tests`, `measured`, `recommendations`.

Set **`Self-test cable`** honestly — `short_jumper` for a bench jumper,
`production` for the real installation. `sidecar_is_applicable()` refuses to seed
τ from a run whose device serial, pins **or cable** differ from the current
setup. A τ measured on a short jumper and applied to a 6 ft coax run is worse
than no calibration at all: it biases confidently in the wrong direction instead
of merely being uncertain.

`recommendations` always carries a `note` repeating the impedance caveat, so the
number cannot travel without it.

### Teardown — what every tier guarantees

On the way out, in a `finally` block so a mid-test failure cannot skip it:

1. PWM disabled on the FIO pin.
2. **All three DIO_EF clocks re-disabled.** A clock left enabled would block the
   counter on the next measurement — silently, with the enable write appearing to
   succeed.
3. The counter's DIO_EF disabled, so no stale EF blocks the other channel.

Then remove the jumper and reconnect the PMT.

## Step 8 — what actually needs a real PMT

Only two things, and only one of them is a test.

**Dark sanity.** Reconnect the PMT, take one point at defaults. Check the log for
the firmware verdict and the new timing-plan line (`1 s counting time -> 20 gates
of 0.05 s … about 1.05 s`). Expect `flags` = 0 and a small non-zero `counts_raw`.

**`verify_deadtime_branch`** needs real light *and* an actuator, and is **channel
B only** — it declines on channel A, which is monotonic and has no branch to
resolve. Configure and start a measurement, run the action, and when it prompts,
**reduce the flux by a known factor** (attenuator, slit, HV, shutter). Rate fell
→ principal branch. Rate rose → `SATURATED`, and every corrected rate from that
channel is wrong. Barely moved → too near the turnover. Run it at setup and at
the **brightest point** of any planned sweep.

Two notes on the diagnostics real data gives back:

- `fano_measured` vs `fano_predicted` is a free check on τ and the wiring, and
  simple mode now turns it on by default (20 gates). But `fano_predicted` is NaN
  unless the model is `type1`, and channel B ships with its correction withheld
  (`none`) — so **in practice this check works on channel A only.** One-sided:
  excess variance means something, a deficit means nothing.
- On channel B, `loss_expected` is the only column telling you the raw rate is
  low, and the shaping setting scales it. If the 590A's front panel is at 1.5 or
  3.0 µs, set `Shaping time in us` to match. It moves no reported rate, but it
  stops that advisory column being 3–6× optimistic.
