"""Tiered hardware self-test for the T-series ADC/DIO driver.

The suite in tests/ checks that the driver loads and that its GUI parsing and
unit labelling are right. It cannot check anything about a real device: that the
range and resolution registers take effect, that the resolution index actually
buys noise, that an analog reading corresponds to a voltage at all.

Two tiers, split by what has to be cabled:

  * **Tier 1** needs no cabling change and drives nothing. On a T7 it can still
    do real known-answer tests, because the device carries its own references
    internally: **AIN15 is connected to GND** and **AIN14 is the internal
    temperature sensor**, neither of which is exposed on a terminal. So a
    grounded channel reading ~0 V and a die temperature near ambient are both
    checkable with nothing plugged in -- and repeated reads of the grounded
    channel measure the ADC's own noise, which is what makes the resolution
    index testable without a source.
  * **Tier 2** needs one jumper, DAC0 to AIN0, and turns the device into its own
    voltage reference. One optional second jumper, DAC1 to AIN1, adds a
    two-channel check.

The asymmetry worth stating before anyone reads a tier-2 number as an ADC fault:
**the DAC is the weaker half of that loop.** It is 12-bit over 0-5 V with a
percent-level absolute accuracy, where the ADC on the +/-10 V range resolves far
finer than that. A gain error of a percent in tier 2 is the DAC's, almost
certainly not the ADC's, and the report says so rather than letting it read as a
converter problem.

One action per tier. An action takes no arguments and message_box cannot return
an answer, so clicking the tier is the consent -- and tier 2 drives DAC0, which
should not happen because a dropdown was left somewhere. Tier 2 does not ask
about cabling either: it probes.
"""

import os
import time

# --- report -----------------------------------------------------------------


class Report:
    """A check accumulator that also builds the report file.

    Same shape as the check() helper in tests/, so the host suite and the
    hardware self-test read alike.
    """

    def __init__(self, device, title):
        self.device = device
        self.title = title
        self.lines = []
        self.checks = 0
        self.failures = []
        self.aborted = False
        self.write_error = ""

    def check(self, condition, description):
        self.checks += 1
        self.lines.append(("  ok    " if condition else "  FAIL  ") + description)
        if not condition:
            self.failures.append(description)
        return bool(condition)

    def section(self, name):
        self.lines.append("")
        self.lines.append("== %s" % name)
        _notify(self.device, "%s self-test: %s" % (self.device.shortname, name))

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

    def write(self, timestamp):
        """Write the report and return its path, or '' if it could not be."""
        infos = getattr(self.device, "infos", None) or {}
        head = [
            "T-series ADC %s" % self.title,
            "=" * 72,
            "when            : %s" % timestamp,
            "device          : %s SN%s over %s"
            % (infos.get("dev_type", "?"), infos.get("SN", "?"), infos.get("CNXN", "?")),
            "firmware        : %s" % infos.get("FIRMWARE_VERSION", "?"),
            "analog pins     : %s" % (", ".join(getattr(self.device, "analog_in", [])) or "(none)"),
            "digital pins    : %s" % (", ".join(getattr(self.device, "digital_in", [])) or "(none)"),
            "driver          : %s"
            % os.path.basename(os.path.dirname(os.path.abspath(__file__))),
            "",
            "Every AIN setting this test changes is read back first and restored in a",
            "finally. Unlike the counter driver's DIO_EF registers, AIN range, resolution",
            "and settling ARE user configuration -- they persist in the device and a",
            "measurement that follows would silently inherit whatever was left behind.",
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
        name = "TseriesADC_%s_%s.txt" % (safe, stamp)
        try:
            path = os.path.join(self.device.get_folder("TEMP"), name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(body) + "\n")
        except Exception as exc:  # noqa: BLE001 - the report is the point, not fatal
            self.write_error = "%s: %s" % (type(exc).__name__, exc)
            return ""

        return path


# --- shared scaffolding -----------------------------------------------------

# Timings and sample counts, module-level so the bench can shrink them.
NOISE_SAMPLES = 200
LADDER_SETTLE_S = 0.02
DAC_SETTLE_S = 0.05

# T7 internal channels, not brought out to any terminal. This is what lets tier 1
# do a known-answer test with nothing connected.
GND_CHANNEL = "AIN15"
TEMP_CHANNEL = "AIN14"

# A grounded input should sit at zero. The tolerance is generous because it is
# the *offset* under test, not the noise: on the +/-10 V range one LSB at
# resolution index 1 is already ~300 uV, and a few millivolts of offset is normal
# and harmless. Anything beyond this means a real offset problem or the channel
# is not actually grounded.
GND_TOLERANCE_V = 0.05

# Die temperature. Not ambient -- the T7 runs warm, typically 5-15 K above the
# room -- so this is a plausibility band, not a calibration.
TEMP_MIN_K = 273.0
TEMP_MAX_K = 340.0

# Ranges and resolution indices the T7 accepts. Written and read back; the
# device silently substitutes the nearest supported value if asked for
# something else, which is exactly the failure a read-back catches.
T7_RANGES_V = (10.0, 1.0, 0.1, 0.01)
RESOLUTION_LOW = 1
RESOLUTION_HIGH = 8

# Tolerance on the "a higher resolution index costs more time" check. The
# interval is host-timed, so this only needs to survive scheduling jitter.
TIMING_SLACK = 0.20

# The DAC's own limits. 0-5 V, 12-bit, and its absolute accuracy is the
# dominant error in tier 2 -- see the module docstring.
DAC_MIN_V = 0.0
DAC_MAX_V = 5.0
DAC_LSB_V = 5.0 / 4096

# Tier 2 tolerance, set by the DAC rather than the ADC: a percent of reading plus
# a fixed floor for offset and the DAC's own quantisation.
LADDER_TOLERANCE_FRAC = 0.02
LADDER_TOLERANCE_FLOOR_V = 0.02


def _notify(device, msg):
    """Tell the user something, whether or not there is a SweepMe! around.

    The ADC driver has no _notify of its own, and message_log raises on the
    missing temp logbook outside the application -- a self-test is exactly the
    kind of thing to run from a pysweepme script, so neither may be fatal.
    """
    for emit in (getattr(device, "message_info", None),
                 getattr(device, "message_log", None)):
        if emit is None:
            continue
        try:
            emit(msg)
            return
        except Exception:  # noqa: BLE001, PERF203 - fall through to stdout
            continue
    print(msg)


def _tell(device, msg):
    """A dialog if there is a SweepMe! around, the log otherwise."""
    try:
        device.message_box(msg)
    except Exception:  # noqa: BLE001 - no UI, or a headless pysweepme script
        _notify(device, msg)


def _timestamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _refuse_if_busy(device, needs_dac=False):
    """Return a reason to refuse, or '' when it is safe to proceed."""
    if getattr(device, "handle", None) is None:
        return ("there is no open connection. Select the device in the sequencer and "
                "run one point first, then click again. If this keeps happening, this "
                "SweepMe! version does not give actions the run's connection: tick the "
                "tier under 'End-of-run self-tests' and start a one-point run instead")

    if not getattr(device, "dev_type", None):
        return ("the device model is not known yet, so the internal channels cannot "
                "be chosen. Run one point first")

    # is_run_stopped() returns pysweepme's _is_run_stopped flag, which means "the
    # user asked for the current run to stop" -- NOT "a run is active". Outside a
    # run it is False, so only True is meaningful.
    if hasattr(device, "is_run_stopped"):
        try:
            if device.is_run_stopped():
                return ("a run is being stopped right now. Let it finish, then click "
                        "again -- this test rewrites the AIN configuration")
        except Exception:  # noqa: BLE001 - not always available outside a run
            pass

    if needs_dac:
        # Refusing to drive a DAC that the user has also asked to read is the one
        # configuration where the loopback would fight the measurement.
        analog = getattr(device, "analog_in", []) or []
        if "DAC0" in analog or "DAC1" in analog:
            return ("DAC0 or DAC1 is listed in 'Analog read pins'. This tier drives "
                    "them, so remove them from the read list first")

    return ""


def _ljm(device):
    """The LJM module the driver is actually using, at call time.

    Asked of the driver rather than looked up here, so a fake injected into the
    base class reaches this module too -- which is how the suite drives it
    without a device.
    """
    return device._ljm()


def _read(device, names):
    """Read a list of registers, as floats."""
    return [float(v) for v in _ljm(device).eReadNames(device.handle, len(names), names)]


def _write(device, pairs):
    """Write (name, value) pairs."""
    names = [n for n, _ in pairs]
    values = [float(v) for _, v in pairs]
    _ljm(device).eWriteNames(device.handle, len(names), names, values)


def _read_one(device, name):
    return float(_ljm(device).eReadName(device.handle, name))


def _write_one(device, name, value):
    _ljm(device).eWriteName(device.handle, name, float(value))


def _mean_std(values):
    """Mean and sample standard deviation, without importing numpy for two numbers."""
    n = len(values)
    if n == 0:
        return float("nan"), float("nan")
    mean = sum(values) / n
    if n < 2:
        return mean, 0.0
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return mean, var ** 0.5


# The AIN settings this test changes, per channel. These are real user
# configuration -- unlike the counter driver's DIO_EF scratch registers, they
# persist and a following measurement would inherit them.
AIN_SETTINGS = ("_RANGE", "_RESOLUTION_INDEX", "_SETTLING_US")


def _channels_to_save(device):
    """Every AIN channel this test might touch."""
    wanted = list(getattr(device, "analog_in", []) or [])
    for extra in (GND_CHANNEL, TEMP_CHANNEL, "AIN0", "AIN1"):
        if extra not in wanted:
            wanted.append(extra)
    return [c for c in wanted if c.startswith("AIN")]


def _save_ain(device, channels):
    """Read back every AIN setting the test will change."""
    saved = {}
    for channel in channels:
        for suffix in AIN_SETTINGS:
            name = channel + suffix
            try:
                saved[name] = _read_one(device, name)
            except Exception:  # noqa: BLE001 - unreadable means do not restore
                pass
    return saved


def _restore_ain(device, saved):
    """Put every saved setting back. Returns the names that would not go."""
    failed = []
    for name, value in sorted(saved.items()):
        try:
            _write_one(device, name, value)
        except Exception:  # noqa: BLE001
            failed.append(name)
    return failed


# ==========================================================================
#  TIER 1 -- no cabling change, and nothing is driven
# ==========================================================================

def run_tier1(device):
    """Everything checkable against the device's own internal references."""
    report = Report(device, "self-test tier 1")
    channels = _channels_to_save(device)
    saved = _save_ain(device, channels)

    try:
        _tier1_device(device, report)
        _tier1_internal_references(device, report)
        _tier1_config_registers(device, report)
        _tier1_noise(device, report)
        _tier1_configured_channels(device, report)
        _tier1_digital(device, report)
        _tier1_coverage(device, report)
    finally:
        failed = _restore_ain(device, saved)
        report.section("restore")
        report.check(not failed,
                     "every AIN range, resolution and settling value restored "
                     "(unrestorable: %s)" % (failed or "none"))
        report.note("No DAC was written and no pin direction was changed: tier 1 "
                    "drives nothing.")

    return report, report.write(_timestamp())


def _tier1_device(device, report):
    """Identity, and whether the internal references exist on this model."""
    report.section("device and firmware")
    infos = getattr(device, "infos", None) or {}
    rows = [(k, str(infos.get(k, "(not read)"))) for k in
            ("dev_type", "SN", "CNXN", "address", "HARDWARE_VERSION",
             "FIRMWARE_VERSION", "BOOTLOADER_VERSION")]
    report.table(rows, ("register", "value"))

    model = str(infos.get("dev_type") or device.dev_type or "")
    report.check(model.find("T7") >= 0 or model.find("T4") >= 0,
                 "device reports as a T4 or T7 (got %r)" % model)

    if "T7" not in model:
        report.note("This is not a T7, so AIN14 (internal temperature) and AIN15 "
                    "(internally grounded) are not available and the known-answer "
                    "sections below are skipped. On a T4 tier 1 can only check that "
                    "the configuration registers read back.")


def _is_t7(device):
    infos = getattr(device, "infos", None) or {}
    model = str(infos.get("dev_type") or getattr(device, "dev_type", "") or "")
    return "T7" in model


def _tier1_internal_references(device, report):
    """The two channels that need no terminal, which is what makes tier 1 real."""
    report.section("internal references (AIN15 = GND, AIN14 = die temperature)")
    if not _is_t7(device):
        report.note("skipped: T7 only")
        return

    # Put the grounded channel on a known configuration first, so the reading is
    # attributable. The widest range is the least sensitive, which is the
    # conservative choice for an offset check.
    _write(device, [(GND_CHANNEL + "_RANGE", 10.0),
                    (GND_CHANNEL + "_RESOLUTION_INDEX", RESOLUTION_HIGH)])
    time.sleep(LADDER_SETTLE_S)
    grounded = _read_one(device, GND_CHANNEL)
    report.note("%s reads %+.6f V on the +/-10 V range at resolution index %d"
                % (GND_CHANNEL, grounded, RESOLUTION_HIGH))
    report.check(abs(grounded) < GND_TOLERANCE_V,
                 "the internally grounded channel is within %.0f mV of zero "
                 "(%+.1f mV)" % (GND_TOLERANCE_V * 1e3, grounded * 1e3))
    report.note("This is the ADC's offset, not its noise -- it is one reading. "
                "AIN15 is grounded inside the device, so no terminal or shorting "
                "wire is involved and nothing external can affect it.")

    try:
        die_k = _read_one(device, "TEMPERATURE_DEVICE_K")
    except Exception as exc:  # noqa: BLE001
        report.check(False, "TEMPERATURE_DEVICE_K was readable (%s)" % exc)
        return
    report.note("die temperature %.2f K (%.1f C)" % (die_k, die_k - 273.15))
    report.check(TEMP_MIN_K < die_k < TEMP_MAX_K,
                 "die temperature is plausible (%.0f-%.0f K)" % (TEMP_MIN_K, TEMP_MAX_K))
    report.note("A plausibility band, not a calibration: the T7 runs 5-15 K above "
                "the room. A reading near 0 K or a wild value means the sensor path "
                "or the reference is wrong, which would also corrupt every AIN "
                "reading -- they share the reference.")


def _tier1_config_registers(device, report):
    """Range, resolution and settling: written, then read back.

    The read-back is the point. The device silently substitutes the nearest
    supported value rather than refusing, so a range that did not take is
    invisible unless it is read again -- and it scales every reading on that
    channel.
    """
    report.section("configuration registers read back what was written")
    channel = GND_CHANNEL if _is_t7(device) else (
        (getattr(device, "analog_in", []) or ["AIN0"])[0])
    report.note("using %s" % channel)

    rows, ok = [], True
    for wanted in T7_RANGES_V:
        try:
            _write_one(device, channel + "_RANGE", wanted)
            got = _read_one(device, channel + "_RANGE")
        except Exception as exc:  # noqa: BLE001
            rows.append(("range %g V" % wanted, "error: %s" % exc))
            ok = False
            continue
        agrees = abs(got - wanted) < 1e-9
        rows.append(("range %g V" % wanted,
                     "reads %g V%s" % (got, "" if agrees else "  <-- MISMATCH")))
        ok = ok and agrees
    report.table(rows, ("written", "read back"))
    report.check(ok, "every supported range reads back as written")

    rows, ok = [], True
    for wanted in (RESOLUTION_LOW, RESOLUTION_HIGH):
        try:
            _write_one(device, channel + "_RESOLUTION_INDEX", wanted)
            got = _read_one(device, channel + "_RESOLUTION_INDEX")
        except Exception as exc:  # noqa: BLE001
            rows.append(("resolution %d" % wanted, "error: %s" % exc))
            ok = False
            continue
        agrees = int(got) == wanted
        rows.append(("resolution %d" % wanted,
                     "reads %d%s" % (int(got), "" if agrees else "  <-- MISMATCH")))
        ok = ok and agrees
    report.table(rows, ("written", "read back"))
    report.check(ok, "both resolution indices read back as written")

    try:
        _write_one(device, channel + "_SETTLING_US", 0.0)
        auto = _read_one(device, channel + "_SETTLING_US")
        report.note("settling written as 0 (auto) reads back %g us" % auto)
        report.check(True, "settling time is writable")
    except Exception as exc:  # noqa: BLE001
        report.check(False, "settling time is writable (%s)" % exc)


def _tier1_noise(device, report):
    """Does the resolution index actually buy anything?

    This is the tier-1 test with real physical content, and it needs no source:
    AIN15 is grounded internally, so repeated reads of it measure the ADC's own
    noise. A higher resolution index takes longer and should be quieter. If it
    is not, the index is not reaching the hardware -- which would be invisible
    in any single reading.
    """
    report.section("resolution index against measured noise on the grounded channel")
    if not _is_t7(device):
        report.note("skipped: needs the internally grounded AIN15, which is T7 only")
        return

    _write_one(device, GND_CHANNEL + "_RANGE", 10.0)
    results = {}
    for index in (RESOLUTION_LOW, RESOLUTION_HIGH):
        _write_one(device, GND_CHANNEL + "_RESOLUTION_INDEX", index)
        time.sleep(LADDER_SETTLE_S)
        start = time.time()
        samples = [_read_one(device, GND_CHANNEL) for _ in range(NOISE_SAMPLES)]
        elapsed = time.time() - start
        mean, std = _mean_std(samples)
        results[index] = (mean, std, elapsed)

    report.table([("index %d" % i,
                   "mean %+.6f V, sd %.6f V (%.1f us/read)"
                   % (m, s, e / NOISE_SAMPLES * 1e6))
                  for i, (m, s, e) in sorted(results.items())],
                 ("resolution", "over %d reads" % NOISE_SAMPLES))

    low_std = results[RESOLUTION_LOW][1]
    high_std = results[RESOLUTION_HIGH][1]
    report.check(low_std > 0 or high_std > 0,
                 "the readings actually vary, so this measures something "
                 "(sd %.6f / %.6f V)" % (low_std, high_std))
    if low_std > 0 and high_std > 0:
        report.check(high_std <= low_std,
                     "resolution index %d is no noisier than index %d "
                     "(%.6f vs %.6f V)"
                     % (RESOLUTION_HIGH, RESOLUTION_LOW, high_std, low_std))
        report.note("Improvement factor %.2f. Worth reading rather than just "
                    "passing: if it is ~1.0 the index is being accepted but not "
                    "acted on." % (low_std / high_std if high_std else float("inf")))

    slow = results[RESOLUTION_HIGH][2] / NOISE_SAMPLES
    fast = results[RESOLUTION_LOW][2] / NOISE_SAMPLES
    # Slack, because the interval is host-timed and a USB round trip dominates a
    # fast read: on real hardware index 8 is ~10x index 1, so this only has to be
    # loose enough not to fire on scheduling jitter.
    report.check(slow >= fast * (1.0 - TIMING_SLACK),
                 "the higher index takes at least as long per read (%.1f vs "
                 "%.1f us)" % (slow * 1e6, fast * 1e6))
    report.note("The time is the independent evidence: a resolution index that "
                "changed nothing would also cost nothing. Allowing %.0f %% slack "
                "because the host times it and USB latency dominates a fast read."
                % (TIMING_SLACK * 100))


def _tier1_configured_channels(device, report):
    """Read what the user actually asked for, and say what it looks like."""
    report.section("the configured analog channels")
    analog = [c for c in (getattr(device, "analog_in", []) or [])]
    if not analog:
        report.note("no analog pins configured, nothing to read")
        return

    try:
        values = _read(device, analog)
    except Exception as exc:  # noqa: BLE001
        report.check(False, "the configured channels were readable (%s)" % exc)
        return

    ranges = []
    for channel in analog:
        try:
            ranges.append(_read_one(device, channel + "_RANGE"))
        except Exception:  # noqa: BLE001
            ranges.append(float("nan"))

    report.table([(c, "%+.6f V (range +/-%g V)" % (v, r))
                  for c, v, r in zip(analog, values, ranges)],
                 ("channel", "reading"))
    report.check(True, "all %d configured analog channels read" % len(analog))

    railed = [c for c, v, r in zip(analog, values, ranges)
              if r == r and r > 0 and abs(v) > 0.98 * r]
    if railed:
        report.note("At or beyond 98 %% of range: %s. A railed channel is not a "
                    "measurement -- either the range is too small or the input is "
                    "not what you think." % ", ".join(railed))

    if len(analog) > 1 and len(set("%.6f" % v for v in values)) == 1:
        report.note("Every configured channel reads identically to 1 uV. On real "
                    "inputs that is implausible -- suspect the channels are shorted "
                    "together, or all floating at the same potential.")


def _tier1_digital(device, report):
    """Report DIO state without changing any of it.

    Deliberately via DIO_DIRECTION and DIO_STATE rather than read_pin(), because
    reading a pin through the base class *switches it to input* -- and a pin
    currently driving something is exactly what must not be disturbed by a test.
    """
    report.section("digital pin states, read without changing them")
    digital = list(getattr(device, "digital_in", []) or [])
    try:
        states = device.read_DIO_states()
    except Exception as exc:  # noqa: BLE001
        report.check(False, "DIO_DIRECTION and DIO_STATE were readable (%s)" % exc)
        return

    report.check(bool(states), "the DIO state map was read (%d pins)" % len(states))
    if digital:
        report.table([(p, str(states.get(p, "(not on this model)"))) for p in digital],
                     ("configured pin", "state"))
        outputs = [p for p in digital if states.get(p) != "IN"]
        if outputs:
            report.note("Configured as a read pin but currently an OUTPUT: %s. The "
                        "driver switches these to input when it reads them, which "
                        "would stop whatever they are driving." % ", ".join(outputs))
    else:
        report.note("no digital pins configured")
    report.note("Read from the DIO_DIRECTION and DIO_STATE bitfields, so no pin "
                "direction was changed by looking.")


def _tier1_coverage(device, report):
    """Say plainly what tier 1 cannot reach."""
    report.section("what tier 1 does not cover")
    report.note("Everything above used the device's own internal references, so it "
                "needed no cabling and drove nothing. What it cannot establish:")
    report.note("  * that a reading corresponds to a voltage. A grounded channel "
                "proves the offset; only a known non-zero input proves the gain.")
    report.note("  * linearity, or that the range setting scales as it should.")
    report.note("  * anything about the extended functions' arithmetic, which needs "
                "a signal with the property being measured.")
    report.note("Tier 2 covers the first two with one jumper, DAC0 to AIN0.")


# ==========================================================================
#  TIER 2 -- one jumper DAC0 to AIN0, one optional DAC1 to AIN1
# ==========================================================================

JUMPER_1 = "DAC0 to AIN0"
JUMPER_2 = "DAC1 to AIN1"

# The probe voltage. Mid-scale, so it cannot be confused with a floating input
# sitting near either rail.
PROBE_V = 2.5

# How much of the step the input must follow for the cable to count as present.
# Loose on purpose: the probe's job is presence, and a quarter of the step is far
# above anything a floating input does by coincidence while still passing a
# badly-out-of-spec loop through to the ladder, which is what should diagnose it.
PROBE_RESPONSE_FRACTION = 0.25

# What the ladder walks. Kept inside the DAC's 0-5 V and clear of both ends,
# where its own linearity is worst.
LADDER_V = (0.0, 0.5, 1.0, 2.0, 3.0, 4.0, 4.5)


def run_tier2(device):
    """The analog chain against the device's own DAC. Needs one jumper."""
    report = Report(device, "self-test tier 2 loopback")
    channels = _channels_to_save(device)
    saved = _save_ain(device, channels)
    dac_saved = {}
    for dac in ("DAC0", "DAC1"):
        try:
            dac_saved[dac] = _read_one(device, dac)
        except Exception:  # noqa: BLE001 - a DAC that cannot be read is not restored
            pass

    try:
        report.section("cabling")
        report.note("Jumper %s. This tier DRIVES DAC0 (and DAC1 if the optional "
                    "second jumper is present), so disconnect anything else on "
                    "them first." % JUMPER_1)
        report.note("The DAC is the weaker half of this loop: 12-bit over 0-5 V "
                    "(%.2f mV per LSB) with percent-level absolute accuracy, where "
                    "the ADC resolves far finer. A gain error of a percent here is "
                    "the DAC's, not the ADC's." % (DAC_LSB_V * 1e3))

        if not _probe_jumper(device, report, "DAC0", "AIN0", JUMPER_1):
            report.aborted = True
            return report, report.write(_timestamp())

        _tier2_ladder(device, report, "DAC0", "AIN0")
        _tier2_range_agreement(device, report, "DAC0", "AIN0")

        if _probe_jumper(device, report, "DAC1", "AIN1", JUMPER_2, optional=True):
            _tier2_second_channel(device, report)

        _tier2_coverage(device, report)
    finally:
        failed = []
        for dac, value in sorted(dac_saved.items()):
            try:
                _write_one(device, dac, value)
            except Exception:  # noqa: BLE001
                failed.append(dac)
        failed += _restore_ain(device, saved)
        report.section("restore")
        report.check(not failed,
                     "both DACs and every AIN setting restored (unrestorable: %s)"
                     % (failed or "none"))
        report.note("The DACs were returned to the values they held on entry, not "
                    "to zero: zero is not a safe default if something was being "
                    "driven deliberately.")
        report.note("Remove the jumper before measuring.")

    return report, report.write(_timestamp())


def _probe_jumper(device, report, dac, ain, label, optional=False):
    """Probe for a jumper rather than asking. Two DAC settings, one difference.

    Comparing two settings rather than looking for "a plausible voltage" is what
    makes this reliable: a floating AIN input can sit anywhere, including at a
    value that looks like a correct reading. Only the *response* to a change
    proves the cable.
    """
    report.section("probing for the %s jumper (%s)"
                   % ("optional" if optional else "core", label))
    try:
        _write(device, [(ain + "_RANGE", 10.0), (ain + "_RESOLUTION_INDEX", RESOLUTION_HIGH)])
        _write_one(device, dac, DAC_MIN_V)
        time.sleep(DAC_SETTLE_S)
        low = _read_one(device, ain)
        _write_one(device, dac, PROBE_V)
        time.sleep(DAC_SETTLE_S)
        high = _read_one(device, ain)
    except Exception as exc:  # noqa: BLE001
        report.check(False, "the %s probe completed (%s)" % (label, exc))
        return False

    delta = high - low
    report.note("%s at %.1f V -> %s reads %+.4f V; at %.1f V -> %+.4f V; delta "
                "%+.4f V" % (dac, DAC_MIN_V, ain, low, PROBE_V, high, delta))

    # The probe asks one question only: **did the input respond at all?** It
    # deliberately does not ask whether it responded *accurately*.
    #
    # Getting this wrong is easy and costly. An earlier version required the
    # delta to be within 25 % of the step, which meant a jumper that was present
    # but sat behind a half-gain converter fault was reported as "no jumper" --
    # sending the user to check a cable that was fine while the actual fault went
    # unnamed. Presence and accuracy are separate questions, and the ladder
    # below is what answers the second one.
    if delta < PROBE_RESPONSE_FRACTION * PROBE_V:
        if optional:
            report.note("Not present, so the two-channel section is skipped. That is "
                        "fine -- it is optional. Add %s to include it." % label)
            return False
        report.check(False, "the %s jumper is present (%s moved %+.3f V for a %.1f V "
                            "step)" % (label, ain, delta, PROBE_V))
        report.note("STOPPED, and nothing else was changed. Connect %s and click the "
                    "action again. Both are screw terminals on the T7." % label)
        report.note("Note it is the *response* that was missing, not a plausible "
                    "reading: a floating input can sit at any voltage, including one "
                    "that looks correct, so only a change proves the cable.")
        _tell(device,
              "%s: the %s jumper is not connected, so nothing was changed.\n\n"
              "Join %s and click the action again.\n\n"
              "Stepping the DAC by %.1f V moved the input by only %+.3f V."
              % (device.shortname, label, label, PROBE_V, delta))
        return False

    report.check(True, "the %s jumper is present (%s moved %+.3f V for a %.1f V "
                       "step)" % (label, ain, delta, PROBE_V))
    if abs(delta - PROBE_V) > 0.1 * PROBE_V:
        report.note("The response is %.0f %% of the step rather than ~100 %%, so the "
                    "cable is there but the loop is inaccurate. The ladder below will "
                    "quantify it -- read that, not this." % (delta / PROBE_V * 100))
    return True


def _tier2_ladder(device, report, dac, ain):
    """A voltage ladder: gain, offset and worst residual against the DAC."""
    report.section("voltage ladder on %s -> %s" % (dac, ain))
    _write(device, [(ain + "_RANGE", 10.0),
                    (ain + "_RESOLUTION_INDEX", RESOLUTION_HIGH)])

    rows, points = [], []
    worst = 0.0
    ok = True
    for wanted in LADDER_V:
        _write_one(device, dac, wanted)
        time.sleep(DAC_SETTLE_S)
        got = _read_one(device, ain)
        error = got - wanted
        tolerance = LADDER_TOLERANCE_FRAC * wanted + LADDER_TOLERANCE_FLOOR_V
        within = abs(error) <= tolerance
        ok = ok and within
        worst = max(worst, abs(error))
        points.append((wanted, got))
        rows.append(("%.2f V" % wanted,
                     "read %+.4f V, error %+.1f mV (allow +/-%.0f mV)%s"
                     % (got, error * 1e3, tolerance * 1e3,
                        "" if within else "  <-- OUT")))
    report.table(rows, ("DAC set to", "AIN reads"))
    report.check(ok, "every ladder point is within the DAC's own accuracy "
                     "(worst error %.1f mV)" % (worst * 1e3))

    # A straight-line fit says more than the residuals alone: a gain error and an
    # offset error have different causes, and the ladder can separate them.
    n = len(points)
    sx = sum(x for x, _ in points)
    sy = sum(y for _, y in points)
    sxx = sum(x * x for x, _ in points)
    sxy = sum(x * y for x, y in points)
    denom = n * sxx - sx * sx
    if denom == 0:
        report.note("degenerate ladder, no fit possible")
        return
    gain = (n * sxy - sx * sy) / denom
    offset = (sy - gain * sx) / n
    report.note("straight-line fit: gain %.5f, offset %+.2f mV"
                % (gain, offset * 1e3))
    report.check(abs(gain - 1.0) < 0.05,
                 "gain is within 5 %% of unity (%.5f)" % gain)
    report.check(abs(offset) < 0.05,
                 "offset is within 50 mV of zero (%+.1f mV)" % (offset * 1e3))
    report.note("Both bounds are the DAC's, not the ADC's. A gain of 0.99 is a "
                "normal DAC; a gain of 0.5 or 2.0 would be a range or reference "
                "fault, which is what these are set to catch.")


def _tier2_range_agreement(device, report, dac, ain):
    """The same voltage read on two ranges must agree.

    This is the check that the range register does something. A range that is
    accepted but not applied gives readings that look sane on the widest range
    and are wrong by the range ratio on any other -- and nothing in a single
    reading reveals it.
    """
    report.section("the same voltage read on two ranges")
    target = 0.5
    _write_one(device, dac, target)
    time.sleep(DAC_SETTLE_S)

    rows, values = [], []
    for range_v in (10.0, 1.0):
        try:
            _write_one(device, ain + "_RANGE", range_v)
            time.sleep(LADDER_SETTLE_S)
            got = _read_one(device, ain)
        except Exception as exc:  # noqa: BLE001
            rows.append(("+/-%g V" % range_v, "error: %s" % exc))
            continue
        values.append(got)
        rows.append(("+/-%g V" % range_v, "reads %+.5f V" % got))
    report.table(rows, ("range", "%.2f V applied" % target))

    if len(values) == 2:
        spread = abs(values[0] - values[1])
        report.note("the two ranges differ by %.2f mV" % (spread * 1e3))
        report.check(spread < 0.02,
                     "both ranges agree on the same input to within 20 mV")
        report.note("They should agree: the range changes the ADC's span, not the "
                    "voltage. Disagreement by roughly the range ratio means the "
                    "setting is being accepted and ignored.")
    else:
        report.check(False, "both ranges were readable")


def _tier2_second_channel(device, report):
    """With the optional jumper, check the channels are independent."""
    report.section("two channels, with the optional %s jumper" % JUMPER_2)
    _write(device, [("AIN0_RANGE", 10.0), ("AIN1_RANGE", 10.0),
                    ("AIN0_RESOLUTION_INDEX", RESOLUTION_HIGH),
                    ("AIN1_RESOLUTION_INDEX", RESOLUTION_HIGH)])

    rows, ok = [], True
    # Opposite ends, then swapped: crosstalk or a mixed-up channel map shows up
    # as one channel following the other.
    for v0, v1 in ((0.5, 4.0), (4.0, 0.5)):
        _write(device, [("DAC0", v0), ("DAC1", v1)])
        time.sleep(DAC_SETTLE_S)
        got0, got1 = _read(device, ["AIN0", "AIN1"])
        near = (abs(got0 - v0) < 0.1 and abs(got1 - v1) < 0.1)
        ok = ok and near
        rows.append(("DAC0=%.1f DAC1=%.1f" % (v0, v1),
                     "AIN0 %+.4f, AIN1 %+.4f%s"
                     % (got0, got1, "" if near else "  <-- OUT")))
    report.table(rows, ("driven", "read"))
    report.check(ok, "each channel follows its own DAC, both ways round")
    report.note("Swapping the two values is what makes this a channel-mapping "
                "test rather than two independent readings: a crossed pair passes "
                "one direction and fails the other.")


def _tier2_coverage(device, report):
    """What even tier 2 cannot reach."""
    report.section("what tier 2 does not cover")
    report.note("  * absolute accuracy. Both halves of the loop are the same "
                "device and share a reference, so a reference error cancels here "
                "and would be invisible. That needs an external calibrator.")
    report.note("  * the narrow ranges below +/-1 V, which the 0-5 V DAC cannot "
                "reach without a divider.")
    report.note("  * negative voltages, for the same reason: the DAC is unipolar.")
    report.note("  * the extended functions' arithmetic. Feeding a DC level "
                "through an RMS or thermocouple function tests the plumbing, not "
                "the maths.")
