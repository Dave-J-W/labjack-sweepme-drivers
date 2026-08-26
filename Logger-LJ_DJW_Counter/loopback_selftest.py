"""PWM -> counter loopback self-test for the T7.

Jumper one T7 output to the counter input and the device becomes its own signal
generator. Source and gate then share the same 80 MHz crystal, so the expected
count in a gate is an exact integer and there are no statistics to fight -- any
shortfall is the acquisition chain losing edges, not noise.

Two things come out of it:

  * validation of the whole chain -- counter enable, stream, 32-bit
    reconstruction, rollover, gate length -- against known truth
  * measured min_high_ns and min_low_ns, which replace estimated terms in the
    dead-time budget. Per docs/CLAUDE_CODE_LOOPBACK_TEST.md this collapses
    tau_unknown from +/-32 ns to roughly +/-13 ns -- but see recommend_tau():
    that figure needs min_low to come out near the 25 ns synchroniser floor, and
    a loopback-inflated result widens the band straight back out.

Read the caveat in caveat_note() before believing any number from this. The
loopback drives an FIO output (~550 ohm) into a CIO input (~180 ohm), so the
edge sees ~730 ohm where a real 50 ohm line driver would see ~230 ohm. The
results are conservative *upper bounds*, not the dead time.

See docs/CLAUDE_CODE_LOOPBACK_TEST.md for the full procedure.
"""

import json

# Stated here rather than imported from t7_stream on purpose. A plain
# "import t7_stream" would register that module in sys.modules under its bare
# name, which is exactly the collision the driver-name-qualified base class load
# exists to avoid -- two LabJack drivers shipping different versions of a
# same-named helper would silently share whichever loaded first. This is a
# hardware fact, not shared state, so both modules simply state it, and
# tests/test_loopback_selftest.py asserts the two never drift apart.
CORE_CLOCK_HZ = 80e6      # T7 core clock

# --- pin and clock resources ------------------------------------------------

# PWM Out (DIO_EF index 0) is only available on these T7 pins
PWM_CAPABLE_T7 = frozenset({0, 2, 3, 4, 5})
# high-speed counter (DIO_EF index 7) is only on CIO0..CIO3
COUNTER_CAPABLE_T7 = frozenset({16, 17, 18, 19})

PWM_EF_INDEX = 0
TICK_DIVISORS = (1, 2, 4, 8, 16, 32, 64, 256)

# Clock0 uses the whole 32-bit timer; Clock1 and Clock2 are its two 16-bit
# halves, so Clock0 is mutually exclusive with the other two.
CLOCK0_MAX_ROLL = 2 ** 32 - 1
CLOCK12_MAX_ROLL = 65535


class LoopbackError(Exception):
    """Raised for a configuration that cannot work, before anything is written."""


def resolve_clock(counter_dio):
    """Which clock is left for PWM once this counter has taken its silicon.

    Each hardware counter shares resources with particular clocks, so the choice
    of counter pin dictates the clock rather than the other way round.
    """
    if counter_dio == 16:      # CIO0 blocks Clock0 and Clock1
        return 2
    if counter_dio == 17:      # CIO1 blocks Clock0 and Clock2
        return 1
    if counter_dio in (18, 19):
        return 0
    msg = "DIO%r is not a T7 high-speed counter pin" % (counter_dio,)
    raise LoopbackError(msg)


def validate(pwm_dio, counter_dio, use_stream=True, other_counters_enabled=()):
    """Check the pin pair can work, and return the clock to drive PWM from.

    other_counters_enabled: counter pins currently enabled elsewhere. The clock
    this test needs will block one of them, so any overlap is refused rather than
    silently killing a counter mid-measurement. This is why the self-test is an
    offline maintenance action and never runs concurrently with acquisition.

    Notes are returned rather than printed so the caller decides how to surface
    them.
    """
    if pwm_dio not in PWM_CAPABLE_T7:
        msg = ("DIO%d cannot do PWM Out on a T7; use one of %s"
               % (pwm_dio, sorted(PWM_CAPABLE_T7)))
        raise LoopbackError(msg)
    if counter_dio not in COUNTER_CAPABLE_T7:
        msg = ("DIO%d has no high-speed counter; use one of %s"
               % (counter_dio, sorted(COUNTER_CAPABLE_T7)))
        raise LoopbackError(msg)
    if counter_dio == pwm_dio:
        msg = "pwm_dio and counter_dio cannot be the same pin"
        raise LoopbackError(msg)
    if counter_dio == 19 and use_stream:
        msg = ("CIO3's counter is consumed by stream mode -- pick CIO2 (DIO18), or run "
               "this test in command-response mode with CORE_TIMER in the same packet")
        raise LoopbackError(msg)

    clock = resolve_clock(counter_dio)

    others = [p for p in other_counters_enabled if p != counter_dio]
    if others:
        msg = ("Clock%d is needed to drive this test and will block the counter on "
               "DIO%s. Disable every DIO_EF except DIO%d before running the self-test; "
               "it is an offline maintenance action, not a runtime feature."
               % (clock, others if len(others) > 1 else others[0], counter_dio))
        raise LoopbackError(msg)

    notes = []
    if clock != 0:
        # Informational, not a warning: 16 bits is ample here. Every ladder in
        # Communique 3 uses ROLL <= 8000, three orders below the limit.
        notes.append(
            "DIO%d forces Clock%d, which is 16-bit (ROLL <= %d) -- ample, every ladder "
            "uses ROLL <= 8000." % (counter_dio, clock, CLOCK12_MAX_ROLL)
        )
    return clock, notes


def max_roll_for_clock(clock):
    return CLOCK0_MAX_ROLL if clock == 0 else CLOCK12_MAX_ROLL


def caveat_note():
    """The sentence that has to travel with every result from this test."""
    return ("loopback source impedance ~730 ohm (FIO out into CIO in) vs ~230 ohm for a "
            "real 50 ohm driver; min_high/min_low are conservative upper bounds")


# --- PWM geometry -----------------------------------------------------------

def pwm_geometry(roll, config_a, divisor=1):
    """Frequency and high/low times for a PWM configuration.

    PWM Out drives the line high at clock count 0 and low at config_a, so there
    is exactly one rising edge per period whatever the duty cycle. That is what
    makes the width sweeps clean: the expected count never changes as the duty
    is varied.
    """
    if not 1 <= config_a < roll:
        msg = "need 1 <= config_a < roll, got config_a=%r roll=%r" % (config_a, roll)
        raise LoopbackError(msg)
    if divisor not in TICK_DIVISORS:
        msg = "divisor must be one of %s" % (TICK_DIVISORS,)
        raise LoopbackError(msg)
    tick_s = divisor / CORE_CLOCK_HZ
    return {
        "roll": roll,
        "config_a": config_a,
        "divisor": divisor,
        "tick_s": tick_s,
        "f_hz": CORE_CLOCK_HZ / (divisor * roll),
        "high_s": config_a * tick_s,
        "low_s": (roll - config_a) * tick_s,
    }


def expected_counts(roll, config_a, dt_s, divisor=1):
    """Edges expected in a gate: one per PWM period, from the same crystal."""
    return pwm_geometry(roll, config_a, divisor)["f_hz"] * dt_s


# --- test ladders -----------------------------------------------------------

def frequency_ladder(divisor=1, targets=None):
    """Ladder 1 / Test 4: 50 % duty across frequency, to find min_period."""
    if targets is None:
        targets = [1e4, 3e4, 1e5, 3e5, 1e6, 2e6, 3e6, 5e6, 8e6, 1e7, 1.6e7, 2e7, 4e7]
    rows = []
    for f in targets:
        roll = max(2, int(round(CORE_CLOCK_HZ / (divisor * f))))
        config_a = max(1, roll // 2)
        rows.append(pwm_geometry(roll, config_a, divisor))
    return rows


def high_time_ladder(roll=8000, divisor=1, config_values=None):
    """Ladder 2 / Test 5: shrink the high time at a fixed low period.

    The low time stays ~100 us throughout, so it cannot be the limiting factor
    and any loss is attributable to pulse width. Expected counts are identical
    at every point.
    """
    if config_values is None:
        config_values = [800, 400, 200, 100, 80, 64, 48, 32, 24, 16, 12, 8, 6, 4, 3, 2, 1]
    return [pwm_geometry(roll, cfg, divisor) for cfg in config_values]


def low_time_ladder(config_a=16, divisor=1, roll_values=None):
    """Ladder 3 / Test 6: shrink the gap at a fixed high time.

    This is the one that measures the counter's re-arm time, which is the term
    that actually enters tau.
    """
    if roll_values is None:
        roll_values = [8000, 800, 200, 100, 64, 48, 40, 36, 32, 28, 24, 22, 20, 18]
    return [pwm_geometry(roll, config_a, divisor) for roll in roll_values]


# --- device interaction -----------------------------------------------------

def set_pwm(ljm, handle, pwm_dio, clock, roll, config_a, divisor=1,
            clock_source_register="CLOCK_SOURCE"):
    """Tear down and rebuild the PWM for one sweep point.

    Deliberately not a glitch-free update. ROLL_VALUE takes up to a full PWM
    period to load, and writing a CONFIG_A larger than the not-yet-updated roll
    throws error 2565 EF_VALUE_GREATER_THAN_PERIOD. Rebuilding from disabled
    every time is slower and always correct.

    Also note DIO#_EF_INDEX may only be written while that EF is disabled.

    clock_source_register: the field was renamed from _OPTIONS to _CLOCK_SOURCE.
    Both names are accepted here because the documents disagree on which to use.
    """
    if clock_source_register not in ("CLOCK_SOURCE", "OPTIONS"):
        msg = "clock_source_register must be 'CLOCK_SOURCE' or 'OPTIONS'"
        raise LoopbackError(msg)
    geom = pwm_geometry(roll, config_a, divisor)   # validates before writing
    if roll > max_roll_for_clock(clock):
        msg = ("roll %d exceeds Clock%d's maximum of %d"
               % (roll, clock, max_roll_for_clock(clock)))
        raise LoopbackError(msg)

    ljm.eWriteName(handle, "DIO%d_EF_ENABLE" % pwm_dio, 0)
    ljm.eWriteName(handle, "DIO_EF_CLOCK%d_ENABLE" % clock, 0)
    ljm.eWriteName(handle, "DIO_EF_CLOCK%d_DIVISOR" % clock, divisor)
    ljm.eWriteName(handle, "DIO_EF_CLOCK%d_ROLL_VALUE" % clock, roll)
    ljm.eWriteName(handle, "DIO_EF_CLOCK%d_ENABLE" % clock, 1)
    ljm.eWriteName(handle, "DIO%d_EF_INDEX" % pwm_dio, PWM_EF_INDEX)
    ljm.eWriteName(handle, "DIO%d_EF_%s" % (pwm_dio, clock_source_register), clock)
    ljm.eWriteName(handle, "DIO%d_EF_CONFIG_A" % pwm_dio, config_a)
    ljm.eWriteName(handle, "DIO%d_EF_ENABLE" % pwm_dio, 1)
    return geom


def disable_conflicting_clocks(ljm, handle, clock):
    """Explicitly disable the clocks we are not using.

    Clock0 and Clock1/Clock2 are the same silicon, so a stale power-up default
    on the ones we are not driving is the commonest cause of a silent failure
    here. Write them off rather than assuming.
    """
    for other in (0, 1, 2):
        if other != clock:
            ljm.eWriteName(handle, "DIO_EF_CLOCK%d_ENABLE" % other, 0)


# --- result reduction -------------------------------------------------------

def ratio(measured, expected):
    """counts_measured / counts_expected, the only metric these ladders need."""
    if expected <= 0:
        msg = "expected counts must be positive"
        raise LoopbackError(msg)
    return measured / expected


def tolerance_counts(expected):
    """Allowed deviation: +/-1 count from gate/PWM phase, and nothing else."""
    return 1.0 / expected if expected > 0 else float("inf")


def passes(measured, expected, threshold=0.999):
    return ratio(measured, expected) >= threshold


def smallest_passing(rows, key, threshold=0.999):
    """The smallest value of key among rows whose ratio clears threshold.

    rows are dicts carrying key, 'measured' and 'expected'. Returns None when
    nothing passes, which is itself a result -- it means the chain never counted
    reliably at any point on the ladder.
    """
    good = [r for r in rows if r["expected"] > 0 and ratio(r["measured"], r["expected"]) >= threshold]
    if not good:
        return None
    return min(r[key] for r in good)


def detect_extra_edges(rows):
    """Find points counting *more* than the source produced.

    With an internal PWM source the only plausible cause is reflection or
    coupling on the jumper. It matters because double counting looks like
    negative dead time -- a super-linear response no correction model can
    represent -- so it has to be detected rather than fitted.
    """
    offenders = []
    for row in rows:
        expected = row["expected"]
        if expected <= 0:
            continue
        r = ratio(row["measured"], expected)
        if r > 1.0 + tolerance_counts(expected):
            offenders.append({**row, "ratio": r})
    return offenders


def recommend_tau(min_low_ns, shaped_width_ns,
                  discriminator_nom_ns=20.0, discriminator_min_ns=10.0,
                  discriminator_max_ns=35.0, synchronizer_floor_ns=25.0):
    """Map measured loopback numbers onto the driver's tau parameters.

    Per docs/CLAUDE_CODE_LOOPBACK_TEST.md section 5:

        tau_nom = W + min_low + 20 ns
        tau_min = W + 25 ns    + 10 ns     # synchroniser floor, best-case discriminator
        tau_max = W + min_low  + 35 ns

    tau_min deliberately keeps the synchroniser floor rather than the measured
    min_low, because the measurement is an upper bound inflated by the
    loopback's own source impedance -- using it as a lower bound too would
    understate the uncertainty.

    That asymmetry has a consequence worth stating plainly: the band width is
    (min_low + 35) - (25 + 10), so the advertised +/-13 ns only arrives if
    min_low measures at about the 25 ns floor. Since the loopback path is ~3x
    slower than production, a min_low of 50 ns is entirely plausible and gives
    +/-25 ns -- barely better than the +/-32 ns a-priori band. Above ~90 ns it is
    worse than not calibrating. If that happens, shorten the jumper and re-run,
    or run Test 8 (capacitor loading) to separate the synchroniser from the RC
    and get a real number instead of a bound.
    """
    if min_low_ns is None or min_low_ns <= 0:
        msg = "min_low_ns must be a positive measurement"
        raise LoopbackError(msg)
    if shaped_width_ns <= 0:
        msg = "shaped_width_ns must be positive"
        raise LoopbackError(msg)
    nom = shaped_width_ns + min_low_ns + discriminator_nom_ns
    lo = shaped_width_ns + synchronizer_floor_ns + discriminator_min_ns
    hi = shaped_width_ns + min_low_ns + discriminator_max_ns
    if not lo <= nom <= hi:
        # can happen if a measured min_low falls below the synchroniser floor,
        # which means the measurement is not to be trusted
        msg = ("inconsistent tau bounds: min=%.1f nom=%.1f max=%.1f ns -- a measured "
               "min_low of %.1f ns below the %.1f ns synchroniser floor is not physical"
               % (lo, nom, hi, min_low_ns, synchronizer_floor_ns))
        raise LoopbackError(msg)
    return {"tau_min_s": lo * 1e-9, "tau_nom_s": nom * 1e-9, "tau_max_s": hi * 1e-9}


def min_shaped_width(min_high_ns, margin=3.0):
    """Required production pulse width: 3x the measured minimum.

    At exactly min_high the pulse only just crosses threshold, so detection
    becomes amplitude-dependent and no dead-time model applies at all. The
    margin is what keeps the response in a regime a model can describe.
    """
    if min_high_ns is None or min_high_ns <= 0:
        msg = "min_high_ns must be a positive measurement"
        raise LoopbackError(msg)
    return margin * min_high_ns


# --- sidecar ----------------------------------------------------------------

SIDECAR_SCHEMA = "t7_loopback_selftest/1"


def build_sidecar(device, pins, cable, stream, tests, measured, recommendations,
                  timestamp_utc):
    """Assemble the JSON artifact. timestamp_utc is passed in, never generated
    here, so the result is reproducible and testable."""
    return {
        "schema": SIDECAR_SCHEMA,
        "timestamp_utc": timestamp_utc,
        "device": device,
        "pins": pins,
        "cable": cable,
        "stream": stream,
        "tests": tests,
        "measured": measured,
        "recommendations": {**recommendations, "note": caveat_note()},
    }


def write_sidecar(path, sidecar):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sidecar, fh, indent=2, sort_keys=True)
        fh.write("\n")


def read_sidecar(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def sidecar_is_applicable(sidecar, serial, pwm_dio, counter_dio, cable):
    """Whether a stored calibration may seed tau for the current setup.

    Refuses on any mismatch of device, pins, or cable. A tau measured on a short
    jumper and applied to a 6 ft coax installation is worse than no calibration
    at all, because it biases confidently in the wrong direction rather than
    merely being uncertain.

    Returns (ok, reasons).
    """
    reasons = []
    if sidecar.get("schema") != SIDECAR_SCHEMA:
        reasons.append("schema is %r, expected %r" % (sidecar.get("schema"), SIDECAR_SCHEMA))
    dev = sidecar.get("device") or {}
    if dev.get("serial") != serial:
        reasons.append("serial is %r, device is %r" % (dev.get("serial"), serial))
    pins = sidecar.get("pins") or {}
    if pins.get("pwm_dio") != pwm_dio:
        reasons.append("pwm_dio is %r, configured %r" % (pins.get("pwm_dio"), pwm_dio))
    if pins.get("counter_dio") != counter_dio:
        reasons.append("counter_dio is %r, configured %r" % (pins.get("counter_dio"), counter_dio))
    if sidecar.get("cable") != cable:
        reasons.append("cable is %r, configured %r" % (sidecar.get("cable"), cable))
    return (not reasons), reasons
