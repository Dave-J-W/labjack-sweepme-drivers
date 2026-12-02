"""Tiered hardware self-test for the T7 photon-counting driver.

The suites in tests/ verify the driver's arithmetic against fakes built from the
same documents the driver was written from. What they cannot verify is anything
about a real T7: that the clock preamble actually takes effect, that CORE_TIMER
really runs at 40 MHz, that STREAM_DATA_CAPTURE_16 is where the datasheet says,
that the host keeps up with the stream. docs/TESTING.md lists exactly those as
uncovered. This module closes them out, and the report file is the deliverable.

Three tiers, split by what has to be cabled:

  * **Tier 1** needs no cabling change at all, and deliberately never touches
    the PWM pin -- FIO0 may be driving apparatus. It can still do a real
    known-answer test, because the T7 carries its own reference: CORE_TIMER is
    a 40 MHz ramp in the scan list, so the timebase, the 32-bit reconstruction
    and the gate arithmetic can all be checked against it with **no signal
    present**. That is the part worth having.
  * **Tier 2** needs one jumper, FIO0 to the active channel's counter pin, and
    gives an exactly-known pulse train: source and gate share the one crystal,
    so the expected count is an integer and any shortfall is the chain losing
    edges rather than noise.
  * **Tier 3** is the same jumper for longer: past CORE_TIMER's 107 s wrap, then
    the width ladders that measure the counter re-arm which actually enters tau.

One action per tier rather than one action and a dropdown. An action takes no
arguments and message_box cannot return an answer, so clicking the tier *is* the
consent -- and tiers 2 and 3 drive an output pin and want the PMT off the counter
terminal, which is not something to do because a dropdown was left somewhere.
Neither tier asks about cabling either: it probes. A count that does not move
when the PWM turns on beats a human confirmation.
"""

import os
import time

# --- report -----------------------------------------------------------------


class Report:
    """A check accumulator that also builds the report file.

    Deliberately the same shape as the check() helper in tests/, so the host
    suites and the hardware self-test read alike and a failure in either is
    recognisable to someone who has only ever read the other.
    """

    def __init__(self, device, title):
        self.device = device
        self.title = title
        self.lines = []
        self.checks = 0
        self.failures = []
        self.aborted = False
        self.write_error = ""

    # -- accumulating -------------------------------------------------------
    def check(self, condition, description):
        self.checks += 1
        self.lines.append(("  ok    " if condition else "  FAIL  ") + description)
        if not condition:
            self.failures.append(description)
        return bool(condition)

    def section(self, name):
        self.lines.append("")
        self.lines.append("== %s" % name)
        self.device._notify("%s self-test: %s" % (self.device.shortname, name))

    def note(self, text):
        self.lines.append("        %s" % text)

    def table(self, rows, header):
        width = max([len(header[0])] + [len(r[0]) for r in rows]) if rows else len(header[0])
        self.lines.append("        %-*s  %s" % (width, header[0], header[1]))
        self.lines.append("        %s  %s" % ("-" * width, "-" * 44))
        for name, value in rows:
            self.lines.append("        %-*s  %s" % (width, name, value))

    @property
    def passed(self):
        return self.checks - len(self.failures)

    # -- writing out --------------------------------------------------------
    def write(self, timestamp):
        """Write the report and return its path, or '' if it could not be."""
        infos = getattr(self.device, "infos", None) or {}
        spec = self.device.channel_spec or {}
        head = [
            "T7 photon counter %s" % self.title,
            "=" * 72,
            "when            : %s" % timestamp,
            "device          : %s SN%s over %s"
            % (infos.get("dev_type", "?"), infos.get("SN", "?"), infos.get("CNXN", "?")),
            "firmware        : %s" % infos.get("FIRMWARE_VERSION", "?"),
            "channel         : %s (DIO%s)"
            % (spec.get("name", "?"), spec.get("counter_dio", "?")),
            "driver          : %s"
            % os.path.basename(os.path.dirname(os.path.abspath(__file__))),
            "",
            "Nothing here is a stored instrument setup: the T7's DIO_EF registers are",
            "acquisition scratch, not a user configuration, and the driver rewrites them",
            "before every measurement. So this test restores the *safe* state rather than",
            "the entry state -- all three clocks disabled and no counter enabled -- which",
            "is what a following measurement needs anyway. Anything found enabled on entry",
            "is reported below rather than put back.",
        ]
        body = head + self.lines + [
            "",
            "=" * 72,
            "%d/%d checks passed" % (self.passed, self.checks),
        ]
        for failure in self.failures:
            body.append("  FAILED: %s" % failure)

        safe = "".join(c if c.isalnum() else "_" for c in self.title.lower())
        stamp = timestamp.replace(":", "").replace(" ", "_")
        name = "T7counter_%s_%s.txt" % (safe, stamp)
        try:
            path = os.path.join(self.device.get_folder("TEMP"), name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(body) + "\n")
        except Exception as exc:  # noqa: BLE001 - the report is the point, not fatal
            # Keep the reason. "Could not be written" with no cause is the kind of
            # message that wastes an afternoon.
            self.write_error = "%s: %s" % (type(exc).__name__, exc)
            return ""

        return path


# --- shared scaffolding -----------------------------------------------------

# Timings, module-level so the bench can shrink them. On hardware these are the
# values that matter -- the timebase check is only as good as its interval, and
# the sustained read only proves the host keeps up for as long as it runs.
# Against the fakes every quantity is exact by construction whatever the
# duration, so the suite loses nothing by running them short.
TIMEBASE_SECONDS = 1.0
SUSTAINED_SECONDS = 2.0
TIER1_GATES = 5
PROBE_GATE_S = 0.05

# The gate the loopback tiers pin themselves to. The self-test reuses the
# measurement's gate elsewhere, but a reference run wants the documented
# geometry: at 0.1 s the plumbing test's expected count is exactly 10 000, which
# is the number every write-up quotes.
REFERENCE_GATE_S = 0.1

# CORE_TIMER's nominal rate. Not a fitted parameter -- it is core/2 by
# construction, and the whole gate check rests on it.
CORE_TIMER_HZ = 40e6

# How far the measured timebase may sit from nominal before it is a finding. The
# crystal is ~20 ppm; this is loose because the *interval* is host-timed, and
# Windows' sleep granularity is the dominant term at a one-second interval.
TIMEBASE_TOLERANCE = 0.02

# Above this, a quiescent counter is telling you something -- a floating input,
# a PMT left on the terminal, or pickup. Not a failure: with a detector attached
# a real dark rate belongs here. It is reported either way.
QUIESCENT_NOTABLE_CPS = 1000.0


def _refuse_if_busy(device, needs_pwm_pin=False):
    """Return a reason to refuse, or '' when it is safe to proceed.

    An action can be clicked at any moment, including mid-experiment. The states
    where interfering actually destroys something are checked against the driver
    and the device rather than assumed.
    """
    if getattr(device, "handle", None) is None:
        return ("there is no open connection. Select the device in the sequencer and "
                "run one point first, then click again. If this keeps happening, this "
                "SweepMe! version does not give actions the run's connection: tick the "
                "tier under 'End-of-run self-tests' and start a one-point run instead")

    if getattr(device, "channel_spec", None) is None:
        return ("no channel is resolved yet, so there is nothing to test. Run one "
                "point first")

    # is_run_stopped() returns pysweepme's _is_run_stopped flag, which means "the
    # user asked for the current run to stop" -- NOT "a run is active". Outside a
    # run it is simply False, so refusing on `not is_run_stopped()` would refuse
    # every click on an idle device. Only True is meaningful.
    if hasattr(device, "is_run_stopped"):
        try:
            if device.is_run_stopped():
                return ("a run is being stopped right now. Let it finish, then click "
                        "again -- this test reprograms the counter and the driver is "
                        "still tearing down")
        except Exception:  # noqa: BLE001 - not always available outside a run
            pass

    if getattr(device, "stream", None) is not None:
        return ("a measurement is configured. This test needs the counter and, above "
                "tier 1, a DIO_EF clock that blocks it -- stop the sequencer first")

    if needs_pwm_pin:
        pwm = getattr(device, "selftest_pwm_dio", None)
        counter_dio = (device.channel_spec or {}).get("counter_dio")
        if pwm is not None and counter_dio is not None and pwm == counter_dio:
            return ("the self-test PWM pin and the counter pin are the same. Pick a "
                    "different 'Self-test PWM pin'")

    return ""


def _timestamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _tell(device, msg):
    """A dialog if there is a SweepMe! around, the log otherwise.

    message_box reaches for the application's UI, which does not exist when the
    driver is driven from a pysweepme script -- and a self-test is exactly the
    kind of thing to run from a script. The message always matters more than the
    dialog, so falling back beats raising.
    """
    try:
        device.message_box(msg)
    except Exception:  # noqa: BLE001 - no UI, or a headless pysweepme script
        device._notify(msg)


def _clock_registers():
    return ["DIO_EF_CLOCK%d_ENABLE" % n for n in (0, 1, 2)]


def _snapshot(device, ljm):
    """What was enabled on entry. Diagnostic, not something to restore.

    Clock0 is enabled by T7 factory default and blocks *both* CIO0 and CIO1, so
    finding it enabled is the single most common reason a counter reads zero with
    no error at all. Worth naming rather than silently fixing.
    """
    found = {}
    for name in _clock_registers() + ["DIO16_EF_ENABLE", "DIO17_EF_ENABLE"]:
        try:
            found[name] = float(ljm.eReadName(device.handle, name))
        except Exception:  # noqa: BLE001 - an unreadable register is not an enabled one
            found[name] = None
    return found


def _restore_safe_state(device, ljm, pwm_dio=None):
    """Leave no clock and no counter enabled. Returns anything that would not go.

    This is the state a following measurement wants: the driver's own preamble
    disables all three clocks before enabling a counter, so leaving them off is
    both safe and what configure() would do anyway. A stale DIO_EF left behind
    would block the other channel silently.
    """
    failed = []
    if pwm_dio is not None:
        try:
            ljm.eWriteName(device.handle, "DIO%d_EF_ENABLE" % pwm_dio, 0)
        except Exception:  # noqa: BLE001
            failed.append("DIO%d_EF_ENABLE" % pwm_dio)
    for name in _clock_registers():
        try:
            ljm.eWriteName(device.handle, name, 0)
        except Exception:  # noqa: BLE001
            failed.append(name)
    for dio in (16, 17):
        try:
            ljm.eWriteName(device.handle, "DIO%d_EF_ENABLE" % dio, 0)
        except Exception:  # noqa: BLE001
            failed.append("DIO%d_EF_ENABLE" % dio)
    return failed


def _open_stream(device, gate_s, scans_per_read=None):
    """A StreamCounter on the resolved channel, configured and started."""
    t7_stream = device._t7_stream()
    spec = device.channel_spec
    if scans_per_read is None:
        scans_per_read = max(1, int(round(gate_s * device.scan_rate_hz)))
    counter = t7_stream.StreamCounter(
        ljm=device._ljm(),
        handle=device.handle,
        counter_dio=spec["counter_dio"],
        scan_rate_hz=device.scan_rate_hz,
        gate_s=gate_s,
        scans_per_read=scans_per_read,
    )
    device._set_counter_pin_to_input(spec["counter_dio"])
    counter.configure_counter()
    counter.configure_stream()
    counter.start()
    return counter


def _collect_gates(counter, wanted, timeout_s):
    """Read until `wanted` gates have arrived, or the deadline passes."""
    gates, stats = [], {}
    deadline = time.time() + timeout_s
    while len(gates) < wanted and time.time() < deadline:
        new, stats = counter.read_gates()
        gates.extend(new)
    return gates, stats


# ==========================================================================
#  TIER 1 -- no cabling change, and the PWM pin is never touched
# ==========================================================================

def run_tier1(device):
    """Everything checkable against the T7's own 40 MHz reference."""
    ljm = device._ljm()
    report = Report(device, "self-test tier 1")
    entry = _snapshot(device, ljm)
    counter = None

    try:
        _tier1_device(device, report)
        _tier1_entry_state(device, report, entry)
        _tier1_clock_preamble(device, report, ljm)

        counter = _tier1_stream_start(device, report)
        if counter is None:
            report.aborted = True
            return report, report.write(_timestamp())

        _tier1_timebase(device, report, ljm)
        _tier1_reconstruction(device, report, counter)
        _tier1_gate_arithmetic(device, report, counter)
        _tier1_sustained(device, report, counter)
        _tier1_quiescent(device, report, counter)
        _tier1_plan(device, report, counter)
        _tier1_coverage(device, report)
    finally:
        if counter is not None:
            try:
                counter.stop()
            except Exception:  # noqa: BLE001 - teardown must not mask a real failure
                pass
        failed = _restore_safe_state(device, ljm)
        report.section("restore")
        report.check(
            not failed,
            "all clocks and counters left disabled (unwritable: %s)" % (failed or "none"),
        )
        report.note("The PWM pin was never touched: tier 1 changes no output.")

    return report, report.write(_timestamp())


def _tier1_device(device, report):
    """Identity and firmware, which gate the whole streaming scheme."""
    report.section("device and firmware")
    infos = getattr(device, "infos", None) or {}
    rows = [(k, str(infos.get(k, "(not read)"))) for k in
            ("dev_type", "SN", "CNXN", "address", "HARDWARE_VERSION",
             "FIRMWARE_VERSION", "BOOTLOADER_VERSION")]
    report.table(rows, ("register", "value"))

    report.check(str(infos.get("dev_type", "")).find("T7") >= 0,
                 "device reports as a T7 (got %r)" % infos.get("dev_type"))

    version = infos.get("FIRMWARE_VERSION")
    if version is None:
        report.check(False, "firmware version was read")
        return
    version = float(version)
    main = device._main_module()
    report.check(version >= main.FIRMWARE_MIN_STREAM_TIMERS,
                 "firmware %.4f can stream CORE_TIMER and STREAM_DATA_CAPTURE_16 "
                 "(needs %.4f)" % (version, main.FIRMWARE_MIN_STREAM_TIMERS))
    if version < main.FIRMWARE_RECOMMENDED:
        report.note("firmware %.4f is below the recommended %.4f -- streaming works, "
                    "but newer is advised" % (version, main.FIRMWARE_RECOMMENDED))


def _tier1_entry_state(device, report, entry):
    """What was already enabled. The classic silent failure lives here."""
    report.section("state found on entry")
    report.table([(k, "(unreadable)" if v is None else "%g" % v)
                  for k, v in sorted(entry.items())], ("register", "value"))

    clock0 = entry.get("DIO_EF_CLOCK0_ENABLE")
    if clock0:
        report.note("Clock0 was enabled on entry. That is the T7 factory default and it "
                    "blocks BOTH CIO0 and CIO1, so a counter would read zero with no "
                    "error at all. The driver's preamble disables it before every "
                    "measurement, so this is informational -- but if you have ever seen "
                    "this rig count zero, that was why.")

    spec = device.channel_spec
    other = [d for d in (16, 17) if d != spec["counter_dio"]]
    for dio in other:
        report.check(not entry.get("DIO%d_EF_ENABLE" % dio),
                     "the other channel's counter (DIO%d) is not enabled" % dio)


def _tier1_clock_preamble(device, report, ljm):
    """The preamble is mandatory, and its failure mode is silence."""
    report.section("clock preamble takes effect")
    t7_stream = device._t7_stream()
    for name, value in t7_stream.CLOCK_PREAMBLE:
        ljm.eWriteName(device.handle, name, value)
    for name in _clock_registers():
        try:
            read = float(ljm.eReadName(device.handle, name))
        except Exception as exc:  # noqa: BLE001
            report.check(False, "%s read back after the preamble (%s)" % (name, exc))
            continue
        report.check(read == 0, "%s reads 0 after the preamble (got %g)" % (name, read))


def _tier1_stream_start(device, report):
    """Counter enable with read-back, then the stream and its achieved rate."""
    report.section("counter enable and stream start")
    spec = device.channel_spec
    try:
        counter = _open_stream(device, REFERENCE_GATE_S)
    except Exception as exc:  # noqa: BLE001 - this is the finding, not a crash
        report.check(False, "the counter enabled and the stream started (%s)" % exc)
        report.note("Nothing below this can run. Two causes account for almost "
                    "every failure here, and the error text tells them apart. A "
                    "clock conflict: the enable write succeeds and the counter "
                    "stays at zero, which is what configure_counter()'s read-back "
                    "catches -- check the clock preamble section above, since a "
                    "clock left enabled blocks the counter pin. LJM error 1320, "
                    "LJME_DIGITAL_AUTO_RECOVERY_ERROR_DETECTED: LJM is refusing "
                    "the scan list because its first channel can return 0xFFFF. "
                    "That one is a code fault, not a wiring one -- the list must "
                    "lead with t7_stream.GUARD_CHANNEL.")
        return None

    report.check(True, "counter enabled on DIO%d and read back" % spec["counter_dio"])

    actual = counter.scan_rate_actual
    requested = device.scan_rate_hz
    report.check(actual is not None and actual > 0,
                 "the device reported an achieved scan rate (%r)" % actual)
    if actual:
        deviation = abs(actual - requested) / requested
        report.note("requested %.3f Hz, achieved %.6f Hz (%.3f %% off). The device "
                    "quantises the scan interval, so the driver adopts what it reports "
                    "-- this is expected, not an error."
                    % (requested, actual, deviation * 100))
        report.check(deviation < 0.05,
                     "achieved scan rate is within 5 %% of requested")
        report.check(counter.scans_per_gate >= 1,
                     "scans_per_gate resolved to %r" % counter.scans_per_gate)
    return counter


def _tier1_timebase(device, report, ljm):
    """CORE_TIMER against the host clock. The one known-answer test needing nothing.

    Read the register directly rather than through the stream: this is the
    timebase itself under test, so it should not depend on the gate machinery
    that will later be checked against it.
    """
    report.section("timebase: CORE_TIMER against the host clock")
    t7_stream = device._t7_stream()

    first = float(ljm.eReadName(device.handle, "CORE_TIMER"))
    t0 = time.time()
    time.sleep(TIMEBASE_SECONDS)
    second = float(ljm.eReadName(device.handle, "CORE_TIMER"))
    elapsed = time.time() - t0

    ticks = t7_stream.wrapped_delta(first, second)
    measured = ticks / elapsed if elapsed > 0 else 0.0
    error = (measured - CORE_TIMER_HZ) / CORE_TIMER_HZ

    report.note("%.0f ticks in %.4f s host-measured -> %.4f MHz (nominal 40 MHz, "
                "%+.3f %%)" % (ticks, elapsed, measured / 1e6, error * 100))
    report.check(abs(error) < TIMEBASE_TOLERANCE,
                 "CORE_TIMER runs at 40 MHz within %.0f %% (%+.3f %%)"
                 % (TIMEBASE_TOLERANCE * 100, error * 100))
    report.note("The interval is host-timed, so this bounds the timebase rather than "
                "measuring the crystal's 20 ppm. It is here to catch a factor -- a "
                "core/1 vs core/2 mix-up would show as 100 %.")
    report.check(ticks > 0, "CORE_TIMER advanced (it is free-running and read-only)")


def _tier1_reconstruction(device, report, counter):
    """STREAM_DATA_CAPTURE_16 placement, proved with no signal at all.

    This is the part that makes tier 1 worth running. CORE_TIMER is a known
    40 MHz ramp arriving through the scan list, so if the capture register were
    misplaced the reconstructed timer would be garbage -- and that shows up
    whether or not anything is connected to the counter. The loopback proves the
    same path via counts, but needs a cable to do it.
    """
    report.section("32-bit reconstruction, via CORE_TIMER as a known ramp")
    gates, _ = _collect_gates(counter, 2, timeout_s=max(5.0, 20.0 * REFERENCE_GATE_S))
    if not gates:
        report.check(False, "at least one gate arrived to check")
        return

    expected_per_gate = REFERENCE_GATE_S * CORE_TIMER_HZ
    rows = []
    ok = True
    previous = None
    for gate in gates:
        rows.append(("gate %d" % gate.index,
                     "core_timer_abs=%.0f dt_check=%.6f s" % (gate.core_timer_abs,
                                                              gate.dt_check_s)))
        if previous is not None and gate.core_timer_abs <= previous:
            ok = False
        previous = gate.core_timer_abs
    report.table(rows, ("gate", "reconstructed"))

    report.check(ok, "the reconstructed CORE_TIMER advances monotonically across gates")
    first = gates[0]
    implied = first.dt_check_s * CORE_TIMER_HZ
    report.check(abs(implied - expected_per_gate) < 0.01 * expected_per_gate,
                 "a %.2g s gate spans %.0f timer ticks, within 1 %% of the expected %.0f"
                 % (REFERENCE_GATE_S, implied, expected_per_gate))
    report.note("A misplaced STREAM_DATA_CAPTURE_16 would put the high half of one "
                "register against the low half of another, and this number would be "
                "wrong by a factor of thousands rather than a percent.")


def _tier1_gate_arithmetic(device, report, counter):
    """dt from the scan clock against dt from CORE_TIMER -- the TIMING_FAULT rule."""
    report.section("gate length: scan clock against CORE_TIMER")
    gates, _ = _collect_gates(counter, TIER1_GATES,
                              timeout_s=max(10.0, 30.0 * REFERENCE_GATE_S))
    report.check(len(gates) > 0, "gates arrived (%d)" % len(gates))
    if not gates:
        return

    worst = 0.0
    faulted = []
    for gate in gates:
        rel = abs(gate.dt_check_s - gate.dt_s) / gate.dt_s if gate.dt_s else 1.0
        worst = max(worst, rel)
        if "TIMING_FAULT" in gate.flags:
            faulted.append(gate.index)

    report.note("worst disagreement over %d gates: %.2e relative (the flag threshold "
                "is 1e-4)" % (len(gates), worst))
    report.check(worst < 1e-4,
                 "the two independent clocks agree to better than 1e-4")
    report.check(not faulted,
                 "no gate raised TIMING_FAULT (offenders: %s)" % (faulted or "none"))
    report.note("dt_s is the scan clock's and is what the rate is divided by; "
                "dt_check_s is CORE_TIMER's and is only ever a check. This confirms "
                "the two agree on real hardware, which no fake can establish.")


def _tier1_sustained(device, report, counter):
    """Does the host keep up? Dropped samples are unrecoverable, not cosmetic."""
    report.section("sustained read: dropped samples and backlog")
    deadline = time.time() + SUSTAINED_SECONDS
    dummies, backlog, n_gates = 0, 0, 0
    while time.time() < deadline:
        gates, stats = counter.read_gates()
        n_gates += len(gates)
        dummies += stats.get("dummy_samples", 0)
        backlog = max(backlog, stats.get("device_backlog", 0))

    report.note("%d gates over ~%.1f s; %d LJM dummy samples, worst device backlog %d"
                % (n_gates, SUSTAINED_SECONDS, dummies, backlog))
    report.check(dummies == 0,
                 "no LJM -9999 sentinels (they mean the device buffer overflowed and "
                 "samples are gone, so any gate spanning them is not a measurement)")
    report.check(n_gates > 0, "the stream delivered gates for the whole interval")


def _tier1_quiescent(device, report, counter):
    """What the counter reads with nothing driving it. Reported, not asserted."""
    report.section("quiescent count rate")
    gates, _ = _collect_gates(counter, 2, timeout_s=max(5.0, 20.0 * REFERENCE_GATE_S))
    if not gates:
        report.check(False, "a gate arrived to measure the quiescent rate")
        return

    gate = gates[-1]
    rate = gate.rate_measured
    report.note("%d counts in %.4f s -> %.1f cps on DIO%d"
                % (gate.counts_raw, gate.dt_s, rate,
                   device.channel_spec["counter_dio"]))
    report.check(True, "the quiescent rate was measured (%.1f cps)" % rate)

    if rate > QUIESCENT_NOTABLE_CPS:
        report.note("That is above %.0f cps. With a detector attached this may simply "
                    "be its dark rate. With nothing attached it means a floating input "
                    "or pickup, and it will add to every loopback count in tiers 2 and "
                    "3 -- disconnect the PMT from the counter terminal before running "
                    "those." % QUIESCENT_NOTABLE_CPS)
    else:
        report.note("Low enough not to disturb the loopback tiers.")


def _tier1_plan(device, report, counter):
    """The counting-time plan, recomputed against the rate the device achieved."""
    report.section("gate plan against the achieved scan rate")
    t7_stream = device._t7_stream()
    actual = counter.scan_rate_actual or device.scan_rate_hz

    gate_s, n_gates = t7_stream.plan_gates(device.counting_time_s, actual)
    report.note("%.4g s counting time at the achieved %.4f Hz -> %d gate(s) of %.4g s"
                % (device.counting_time_s, actual, n_gates, gate_s))
    report.check(abs(gate_s * n_gates - device.counting_time_s)
                 < 1e-9 * max(1.0, device.counting_time_s),
                 "the plan multiplies back to exactly the counting time")
    report.check(gate_s <= t7_stream.MAX_GATE_S + 1e-12,
                 "no gate exceeds the %.1f s cap" % t7_stream.MAX_GATE_S)

    scans = t7_stream.scans_per_gate_for(gate_s, actual)
    report.check(scans >= 1, "scans_per_gate is %d at the achieved rate" % scans)
    report.note("Wall clock per point is about %.4g s -- (1 + 1/K) x the counting "
                "time, one priming read per point."
                % (device.counting_time_s * (1.0 + 1.0 / n_gates)))


def _tier1_coverage(device, report):
    """Say plainly what tier 1 cannot reach."""
    report.section("what tier 1 does not cover")
    report.note("Everything above used the T7's own 40 MHz reference, so it needed no "
                "cabling and touched no output. What it cannot establish:")
    report.note("  * that the counter registers real edges at all. CORE_TIMER proves "
                "the scan list and the arithmetic; only a pulse train proves counting.")
    report.note("  * the countable pulse width and the re-arm interval, which is the "
                "term that actually enters tau.")
    report.note("  * the modular difference across CORE_TIMER's 107.4 s wrap.")
    report.note("Tier 2 (one jumper, ~5 s) covers the first. Tier 3 (~9 min) covers "
                "the other two.")


# ==========================================================================
#  TIER 2 and 3 -- one jumper, FIO0 to the channel's counter pin
# ==========================================================================

# The probe geometry: 100 kHz at 50 % duty, the same point the plumbing test
# uses, so a probe pass means the plumbing test can be trusted to be measuring
# the chain rather than the cable.
PROBE_ROLL = 800
PROBE_CONFIG_A = 400


def run_tier2(device):
    """The acquisition chain against an exactly-known pulse train. ~5 s."""
    return _run_loopback(device, "self-test tier 2 loopback", "quick")


def run_tier3(device):
    """Tier 2 plus the CORE_TIMER wrap and the width ladders. ~9 min."""
    return _run_loopback(device, "self-test tier 3 loopback full", "full")


def _run_loopback(device, title, scope_name):
    """Shared body: probe for the jumper, then run the ladders that scope implies."""
    ljm = device._ljm()
    loopback = device._loopback()
    t7_stream = device._t7_stream()
    report = Report(device, title)
    spec = device.channel_spec
    counter_dio = spec["counter_dio"]
    pwm_dio = device.selftest_pwm_dio
    counter = None

    scope = {"quick": loopback.SCOPE_QUICK, "full": loopback.SCOPE_FULL}[scope_name]

    try:
        report.section("pins and clock")
        other = [p for p in (16, 17) if p != counter_dio
                 and device._counter_is_enabled(p)]
        clock, notes = loopback.validate(pwm_dio, counter_dio, use_stream=True,
                                         other_counters_enabled=other)
        for note in notes:
            report.note(note)
        expected_clock = spec.get("loopback_clock")
        report.check(expected_clock is None or clock == expected_clock,
                     "the pin pair resolves to Clock%d, which is what channel %s expects"
                     % (clock, spec["name"]))
        report.note("Jumper FIO%d to DIO%d (CIO%d). The clock follows from the counter "
                    "pin and inverts: CIO0 uses Clock2, CIO1 uses Clock1, because each "
                    "counter is blocked by the other 16-bit clock."
                    % (pwm_dio, counter_dio, counter_dio - 16))
        report.note("FIO%d is driven as an output for the duration of this test. If it "
                    "is wired to anything else, stop now." % pwm_dio)

        counter = _open_stream(device, REFERENCE_GATE_S)
        report.note("gate pinned to %.2g s for this test, so the expected counts are "
                    "the documented ones" % REFERENCE_GATE_S)

        if not _probe_jumper(device, report, counter, ljm, loopback, pwm_dio,
                             counter_dio, clock):
            report.aborted = True
            return report, report.write(_timestamp())

        runner = loopback.LoopbackRunner(
            ljm=ljm, handle=device.handle, counter=counter,
            pwm_dio=pwm_dio, clock=clock,
        )
        if scope == loopback.SCOPE_FULL:
            rollover_s = device.selftest_rollover_s
            if rollover_s < loopback.CORE_TIMER_WRAP_S:
                report.note("rollover duration %.0f s is below CORE_TIMER's %.0f s "
                            "wrap, so the modular-difference path will not actually be "
                            "exercised" % (rollover_s, loopback.CORE_TIMER_WRAP_S))
        else:
            rollover_s = loopback.ROLLOVER_DEFAULT_S

        results = runner.run(scope=scope, gate_s=REFERENCE_GATE_S,
                             rollover_s=rollover_s)
        _report_results(device, report, results, scope_name, loopback)
        path = _write_sidecar(device, report, results, counter, clock, loopback)
        if path:
            report.note("machine-readable sidecar: %s" % path)
    finally:
        if counter is not None:
            try:
                counter.stop()
            except Exception:  # noqa: BLE001
                pass
        failed = _restore_safe_state(device, ljm, pwm_dio=pwm_dio)
        report.section("restore")
        report.check(
            not failed,
            "PWM, all three clocks and both counters left disabled (unwritable: %s)"
            % (failed or "none"),
        )
        report.note("Remove the jumper and reconnect the PMT before measuring.")

    return report, report.write(_timestamp())


def _probe_jumper(device, report, counter, ljm, loopback, pwm_dio, counter_dio, clock):
    """Probe for the jumper instead of asking, and tell the PMT apart from it.

    Two gates: one with the PWM off, one with it on. The difference is the
    jumper. Doing it this way rather than looking for "any counts" matters,
    because a PMT left on the terminal produces counts of its own -- which would
    make a naive probe report a jumper that is not there, and then every ladder
    below would fail for the wrong reason.
    """
    report.section("probing for the jumper")

    # PWM off: whatever is here is not the loopback.
    try:
        ljm.eWriteName(device.handle, "DIO%d_EF_ENABLE" % pwm_dio, 0)
    except Exception:  # noqa: BLE001
        pass
    counter.reset_gate_boundary()
    quiet, _ = _collect_gates(counter, 1, timeout_s=max(5.0, 20.0 * REFERENCE_GATE_S))
    baseline = quiet[-1].counts_raw if quiet else 0

    geom = loopback.set_pwm(ljm, device.handle, pwm_dio, clock,
                            PROBE_ROLL, PROBE_CONFIG_A, 1)
    time.sleep(0.02)
    counter.reset_gate_boundary()
    driven, _ = _collect_gates(counter, 1, timeout_s=max(5.0, 20.0 * REFERENCE_GATE_S))
    if not driven:
        report.check(False, "a gate arrived while the PWM was running")
        return False

    live = driven[-1].counts_raw
    expected = geom["f_hz"] * driven[-1].dt_s
    delta = live - baseline

    report.note("PWM off: %d counts. PWM on: %d counts. Expected from the PWM: %.0f."
                % (baseline, live, expected))

    if baseline > 0.02 * expected:
        report.note("The counter sees %d counts with the PWM off. That is the PMT or "
                    "pickup on the counter terminal, and it adds to every count below. "
                    "Disconnect the PMT from DIO%d (CIO%d) and run again for a clean "
                    "result." % (baseline, counter_dio, counter_dio - 16))

    if delta < 0.5 * expected:
        report.check(False, "the jumper is present (the PWM moved the count by %d of "
                            "an expected %.0f)" % (delta, expected))
        report.note("STOPPED, and nothing else was changed. Connect FIO%d to DIO%d "
                    "(CIO%d) with a jumper and click the action again. FIO%d is on the "
                    "screw terminals; the counter pins are on the DB15."
                    % (pwm_dio, counter_dio, counter_dio - 16, pwm_dio))
        _tell(device,
              "%s: the loopback jumper is not connected, so nothing was changed.\n\n"
              "Join FIO%d to DIO%d (CIO%d) and click the action again.\n\n"
              "Turning the PWM on moved the count by %d where about %.0f was expected."
              % (device.shortname, pwm_dio, counter_dio, counter_dio - 16,
                 delta, expected))
        return False

    report.check(True, "the jumper is present (the PWM moved the count by %d of an "
                       "expected %.0f)" % (delta, expected))
    return True


def _report_results(device, report, results, scope_name, loopback):
    """Turn the runner's structured result into checks and a readable table."""
    tests = results.get("tests", {})

    report.section("acquisition chain")
    plumbing = tests.get("plumbing") or {}
    if plumbing:
        report.note("100 kHz at 50 %% duty: measured %d of an expected %.0f "
                    "(ratio %.5f)" % (plumbing.get("measured", 0),
                                      plumbing.get("expected", 0),
                                      plumbing.get("ratio", float("nan"))))
        report.check(bool(plumbing.get("pass")),
                     "plumbing: the exact expected integer was counted (%s)"
                     % plumbing.get("diagnosis", "?"))
        report.note("The tolerance is two-sided. Over-counting is not a lesser fault "
                    "than under-counting: it looks like negative dead time, which no "
                    "correction model can represent.")

    scaling = tests.get("gate_scaling") or {}
    if scaling:
        report.check(bool(scaling.get("pass")),
                     "gate scaling holds across 0.01 / 0.1 / 1.0 s (worst error %.1f "
                     "counts)" % scaling.get("worst_abs_error_counts", float("nan")))

    rollover = tests.get("rollover")
    if rollover:
        report.section("CORE_TIMER rollover")
        report.note("%d gates over %.0f s, %d wraps, worst single-gate error %.1f counts"
                    % (rollover.get("gates", 0), rollover.get("duration_s", 0),
                       rollover.get("core_timer_wraps", 0),
                       rollover.get("worst_abs_error_counts", float("nan"))))
        report.check(bool(rollover.get("pass")),
                     "every gate across the wrap was exact")
        # Only assert a wrap happened if the run was long enough to produce one.
        # The duration is a GUI parameter precisely so it can be cut, and the
        # note above already says a short run does not exercise the modular
        # path -- failing as well would punish the user for reading it.
        wraps = rollover.get("core_timer_wraps", 0)
        if rollover.get("duration_s", 0) >= loopback.CORE_TIMER_WRAP_S:
            report.check(wraps >= 1,
                         "the run actually crossed a wrap (%d)" % wraps)
        else:
            report.note("ran %.1f s, under CORE_TIMER's %.0f s wrap, so %d wraps "
                        "occurred and the modular-difference path was NOT exercised. "
                        "Raise 'Self-test rollover in s' to prove it."
                        % (rollover.get("duration_s", 0),
                           loopback.CORE_TIMER_WRAP_S, wraps))

    measured = results.get("measured") or {}
    if measured:
        report.section("width ladders")
        report.table([(k, "none passed" if measured[k] is None else "%.1f ns" % measured[k])
                      for k in sorted(measured)], ("quantity", "value"))
        extra = tests.get("extra_edges") or {}
        report.check(bool(extra.get("pass", True)),
                     "no extra edges anywhere on the ladders (%d found, worst ratio "
                     "%.3f)" % (extra.get("count", 0), extra.get("max_ratio", 1.0)))
        report.note(loopback.caveat_note())
        _report_tau_verdict(device, report, measured, loopback)

    report.section("verdict")
    report.check(bool(results.get("pass")),
                 "the %s scope passed as a whole" % scope_name)


def _report_tau_verdict(device, report, measured, loopback):
    """Say whether the calibration is worth keeping, which is not obvious."""
    min_low = measured.get("min_low_ns")
    if not min_low:
        report.note("min_low did not resolve, so no tau recommendation is possible.")
        return

    spec = device.channel_spec
    width = spec.get("presented_width_s") or 30e-9
    try:
        rec = loopback.recommend_tau(min_low, width * 1e9)
    except loopback.LoopbackError as exc:
        report.note("tau recommendation unavailable: %s" % exc)
        return

    # recommend_tau() returns seconds, not nanoseconds -- the keys say so.
    report.table([(k, "%.1f ns" % (v * 1e9) if isinstance(v, (int, float)) else str(v))
                  for k, v in sorted(rec.items())], ("tau parameter", "value"))

    # The asymmetry is deliberate -- tau_min keeps the 25 ns synchroniser floor
    # rather than the measured min_low, because the measurement is an upper bound
    # inflated by the loopback's own source impedance. Using it as a lower bound
    # too would understate the uncertainty.
    half_band = 0.5 * (rec["tau_max_s"] - rec["tau_min_s"]) * 1e9
    report.note("half-band +/-%.1f ns against the a-priori +/-32 ns" % half_band)
    if half_band > 32.0:
        report.check(False, "the measured band (+/-%.1f ns) beats the a-priori "
                            "+/-32 ns" % half_band)
        report.note("WORSE THAN NOT CALIBRATING. Do not adopt this. The loopback path "
                    "is ~730 ohm against ~230 ohm for a real driver, so it is about 3x "
                    "slower than production and min_low is an upper bound inflated by "
                    "the cable. Shorten the jumper and run again.")
    else:
        report.check(True, "the measured band (+/-%.1f ns) beats the a-priori "
                           "+/-32 ns" % half_band)
        if half_band > 20.0:
            report.note("Only marginally better than not calibrating. A shorter jumper "
                        "would be worth trying before adopting these numbers.")


def _write_sidecar(device, report, results, counter, clock, loopback):
    """The machine-readable artifact, with the cable field that gates its reuse."""
    spec = device.channel_spec
    measured = results.get("measured", {})
    recommendations = {}
    min_low = measured.get("min_low_ns")
    if min_low:
        width = spec.get("presented_width_s") or 30e-9
        try:
            recommendations = loopback.recommend_tau(min_low, width * 1e9)
        except loopback.LoopbackError as exc:
            recommendations = {"error": str(exc)}

    infos = getattr(device, "infos", None) or {}
    sidecar = loopback.build_sidecar(
        device={"serial": device.parameters.get("serial number"),
                "model": infos.get("dev_type", "T7"),
                "firmware": infos.get("FIRMWARE_VERSION")},
        pins={"pwm_dio": device.selftest_pwm_dio,
              "counter_dio": spec["counter_dio"], "clock": clock},
        cable=device.selftest_cable,
        stream={"scan_rate_requested": device.scan_rate_hz,
                "scan_rate_actual": counter.scan_rate_actual,
                "scans_per_gate": counter.scans_per_gate,
                "gate_s": REFERENCE_GATE_S},
        tests=results.get("tests", {}),
        measured=measured,
        recommendations=recommendations,
        timestamp_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    filename = "loopback_selftest_%s.json" % spec["name"]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    try:
        loopback.write_sidecar(path, sidecar)
    except Exception as exc:  # noqa: BLE001 - keep the reason, it is the artifact
        report.note("the sidecar could not be written: %s: %s"
                    % (type(exc).__name__, exc))
        return ""
    report.note("cable recorded as %r. sidecar_is_applicable() refuses to seed tau "
                "from a run whose device, pins or cable differ, because a tau measured "
                "on a jumper and applied to a coax run biases confidently in the wrong "
                "direction." % device.selftest_cable)
    return path
