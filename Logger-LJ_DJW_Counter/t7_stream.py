"""Hardware-clocked stream acquisition for the T7 high-speed counter.

Why this exists: reading the counter by command-response and timing the gate on
the host puts USB and OS scheduling jitter (~0.3-1 ms, with long tails) straight
into the rate. At a 0.1 s gate that is a 0.3-1 % error. Streaming instead makes
the device's crystal trigger every scan, so the gate is defined entirely by
*which two scans get subtracted* and host timing cannot enter the measurement.

The counter is cumulative and free-running, so nothing is ever reset and there
is no blind window. See docs/CLAUDE_CODE_BRIEF.md section 1 and
docs/T7_PMT_counting_spec.md section 1.3.

This module is deliberately split in two:

  * pure arithmetic -- reconstruction, wrapped differences, gate extraction.
    No LJM, no device, no I/O. Exhaustively testable, and where every bug that
    silently corrupts counts actually lives.
  * StreamCounter -- the thin part that talks to a device, with the LJM module
    injectable so it can be driven by a fake in tests.

It lives inside the driver folder rather than in Labjack_T_Series_BaseClass.py
on purpose. SweepMe! loads a driver folder as a self-contained unit, so a module
at the repository root would simply not be there once the folder is copied into
the Drivers directory -- and the base class is byte-identical to upstream and to
the sibling ADC driver, which is worth keeping true.
"""

import math

# --- device constants -------------------------------------------------------

CORE_CLOCK_HZ = 80e6      # T7 core clock
CORE_TIMER_HZ = 40e6      # CORE_TIMER counts at core/2
U32 = 2 ** 32             # both the counter and CORE_TIMER are 32-bit

HS_COUNTER_EF_INDEX = 7   # DIO_EF index for the high-speed counter

# This rig is wired to CIO0 (channel A) and CIO1 (channel B), used one at a
# time. DIO18/CIO2 is the conflict-free counter in general and earlier revisions
# of the design specified it, but it is not what is connected here -- see
# docs/README.md. Pins come from channels.py rather than being defaulted.
DEFAULT_COUNTER_DIO = 16

# Disabling all three DIO_EF clocks before enabling a counter is mandatory, not
# hygiene. T7 firmware enables Clock0 by factory default and Clock0 blocks BOTH
# CIO0 and CIO1, so without this neither channel counts -- with no error, just
# zeros. Communique 4 calls it the first bug anyone hits on this rig.
#
# It lives here rather than in channels.py because it is global acquisition
# setup, not per-channel data; keeping it here means neither module has to import
# the other, and no helper ends up registered in sys.modules under a bare name.
CLOCK_PREAMBLE = (
    ("DIO_EF_CLOCK0_ENABLE", 0),
    ("DIO_EF_CLOCK1_ENABLE", 0),
    ("DIO_EF_CLOCK2_ENABLE", 0),
)

# LJM substitutes this for a sample it could not deliver.
LJM_DUMMY_VALUE = -9999.0

# The first channel in the scan list is a guard, not data, and it is not
# optional. When the device scan buffer runs out of space the firmware marks the
# gap with 0xFFFF and LJM looks *at the first channel only* to find where the
# gap is. LabJack lists the registers that can never return 0xFFFF -- the
# analogue inputs and the ..._STATE registers -- and the registers that can:
# DIO#_EF_READ_A, CORE_TIMER and STREAM_DATA_CAPTURE_16 are all on the latter
# list, which is to say every channel this driver actually wants. A free-running
# 32-bit counter's low half passes through 0xFFFF once every 65536 counts, so
# leading with it is the pathological case rather than a corner one: LJM refuses
# the stream outright (error 1320, LJME_DIGITAL_AUTO_RECOVERY_ERROR_DETECTED),
# and the library config that suppresses the refusal does not remove the
# hazard -- it only stops LJM telling us that it may have inserted the dummy
# scans in the wrong place. Wrong-place dummy scans would move a gate boundary
# silently, which is the one failure this driver is built not to have.
#
# CIO_STATE costs one 16-bit sample per scan, never returns 0xFFFF, and is
# discarded on arrival. See https://support.labjack.com/docs/ljm-stream-configs
GUARD_CHANNEL = "CIO_STATE"


class StreamError(Exception):
    """Raised when the stream cannot be trusted, rather than returning bad data."""


class CounterEnableError(StreamError):
    """The counter did not come up enabled.

    Its own class because this is the failure mode the whole clock preamble
    exists to prevent, and it is silent otherwise: a clock conflict makes the
    enable write succeed and the counter sit at zero.
    """


# --- pure arithmetic --------------------------------------------------------

def reconstruct_u32(lsw, msw):
    """Rebuild a 32-bit register value from its streamed halves.

    A streamed 32-bit register yields only its low 16 bits; the high half is
    latched into STREAM_DATA_CAPTURE_16, which must sit immediately after it in
    the scan list.
    """
    return lsw + 65536.0 * msw


def wrapped_delta(first, last, modulus=U32):
    """last - first, correct across a single 32-bit rollover.

    The counter wraps every 4295 s at 1 Mcps and CORE_TIMER every 107.4 s, so on
    any realistic gate at least the timer will wrap during a run. Sampling far
    faster than the wrap period makes the modular difference unambiguous.
    """
    return (last - first) % modulus


def deinterleave(data, n_channels):
    """Split one flat eStreamRead buffer into per-channel lists.

    eStreamRead returns scans back to back, so scan i occupies
    data[i*n_channels : (i+1)*n_channels] in scan-list order.
    """
    if n_channels <= 0:
        msg = "n_channels must be positive"
        raise ValueError(msg)
    if len(data) % n_channels:
        msg = f"buffer of {len(data)} is not a whole number of {n_channels}-channel scans"
        raise StreamError(msg)
    return [list(data[ch::n_channels]) for ch in range(n_channels)]


def count_dummy_samples(data):
    """How many LJM -9999 sentinels are in a raw buffer.

    Their presence means the device buffer overflowed and samples were lost, so
    any gate spanning them is not a measurement.
    """
    return sum(1 for x in data if x == LJM_DUMMY_VALUE)


class Gate:
    """One integration window, carrying the raw quantities it was built from.

    Corrections have to stay reversible, so the raw count and the measured gate
    length are kept rather than just the rate.
    """

    __slots__ = ("index", "counts_raw", "dt_s", "rate_measured", "flags",
                 "dt_check_s", "counter_abs", "core_timer_abs")

    def __init__(self, index, counts_raw, dt_s, flags=()):
        self.index = index
        self.counts_raw = int(counts_raw)
        self.dt_s = float(dt_s)
        self.rate_measured = self.counts_raw / self.dt_s if self.dt_s > 0 else float("nan")
        self.flags = tuple(flags)
        # what CORE_TIMER thought the gate was. Diagnostic only -- never the
        # measurement. See gates_from_scans().
        self.dt_check_s = float("nan")
        # the absolute cumulative values at this gate's closing scan. Kept
        # because differences alone cannot tell a wrap from a gap: with these,
        # consecutive gates can be checked for contiguity offline, and the data
        # re-binned. Two extra columns for that is a good trade.
        self.counter_abs = float("nan")
        self.core_timer_abs = float("nan")

    def as_dict(self):
        return {
            "index": self.index,
            "counts_raw": self.counts_raw,
            "dt_s": self.dt_s,
            "dt_check_s": self.dt_check_s,
            "counter_abs": self.counter_abs,
            "core_timer_abs": self.core_timer_abs,
            "rate_measured": self.rate_measured,
            "flags": list(self.flags),
        }

    def __repr__(self):
        return (
            "Gate(index=%d, counts_raw=%d, dt_s=%.9g, rate_measured=%.6g, flags=%r)"
            % (self.index, self.counts_raw, self.dt_s, self.rate_measured, self.flags)
        )


def gates_from_scans(counter, timer, scans_per_gate, scan_rate_actual=None,
                     dt_tolerance=1e-4, first_index=0):
    """Turn per-scan cumulative arrays into completed gates.

    A gate needs the scan at each of its edges, so N+1 scans give N gates; the
    trailing partial gate is left for the caller to carry into the next read.

    **dt_s comes from the scan clock, and CORE_TIMER only checks it.** The
    ordering is deliberate and it is not the obvious one, so the reasoning is
    worth keeping:

      * scans_per_gate / scan_rate_actual is uniform by construction and
        accurate to the crystal's ~20 ppm -- 2 us on a 0.1 s gate, against a
        requirement of ~50 us. It cannot roll over, because it is not a
        difference of anything.
      * CORE_TIMER has 25 ns resolution, which sounds better, but it is a 32-bit
        counter that wraps every 107.4 s. In the *primary* path a missing
        modulo silently corrupts one gate every ~107 s. In the *check* path the
        same bug is a loud spurious TIMING_FAULT instead. Same bug, inverted
        consequence.

    So CORE_TIMER stays in the scan list -- it costs two samples per scan and it
    turns "the datasheet says the clock is good" into "the device agrees" -- but
    it is never divided by. A mismatch beyond dt_tolerance (fractional, 1e-4)
    flags TIMING_FAULT, which is what dropped scans look like.

    Pass scan_rate_actual from eStreamStart, never the requested rate: above
    152.588 Hz the device quantises the scan interval to a multiple of 100 ns.
    """
    if scans_per_gate <= 0:
        msg = "scans_per_gate must be positive"
        raise ValueError(msg)
    if len(counter) != len(timer):
        msg = f"counter and timer differ in length: {len(counter)} vs {len(timer)}"
        raise StreamError(msg)
    if not scan_rate_actual or scan_rate_actual <= 0:
        msg = ("scan_rate_actual is required and must be positive: the gate length "
               "is derived from it, not from CORE_TIMER")
        raise StreamError(msg)

    dt_s = scans_per_gate / scan_rate_actual

    gates = []
    n_complete = (len(counter) - 1) // scans_per_gate
    for j in range(n_complete):
        i0 = j * scans_per_gate
        i1 = i0 + scans_per_gate
        counts = wrapped_delta(counter[i0], counter[i1])

        # the check path: measured, and allowed to be wrong without taking the
        # data with it
        dt_check = wrapped_delta(timer[i0], timer[i1]) / CORE_TIMER_HZ
        flags = []
        if abs(dt_check - dt_s) > dt_tolerance * dt_s:
            flags.append("TIMING_FAULT")

        gate = Gate(first_index + j, counts, dt_s, flags)
        gate.dt_check_s = dt_check
        gate.counter_abs = counter[i1]
        gate.core_timer_abs = timer[i1]
        gates.append(gate)

    consumed = n_complete * scans_per_gate
    return gates, consumed


def scans_per_gate_for(gate_s, scan_rate_actual):
    """Scans in a gate, from the rate the device actually reports.

    Rounded, not truncated: at 1 kHz a 0.1 s gate is exactly 100, but a
    quantised rate like 999.9 Hz should still give 100 rather than 99.
    """
    if gate_s <= 0 or scan_rate_actual <= 0:
        msg = "gate_s and scan_rate_actual must be positive"
        raise ValueError(msg)
    n = int(round(gate_s * scan_rate_actual))
    return max(1, n)


# --- turning a counting time into gates -------------------------------------

# Gates beyond about a second are not supported: LJM's host-side buffering
# becomes the limit and it has not been characterised here. Communique 5
# section 3 prefers averaging many short gates anyway -- same statistics, and the
# variance across gates can then be compared against the Fano factor
# (1 - m*tau)^2. This is a hard cap, not a preference.
MAX_GATE_S = 1.0

# What plan_gates() aims for when the counting time leaves it a choice. Ten gates
# is where the variance diagnostic starts to mean anything at all -- the relative
# standard error of a variance from K samples is sqrt(2/(K-1)), still 47 % at
# K = 10 -- so aiming at twice that puts the default comfortably inside the
# useful range instead of exactly on its boundary.
DEFAULT_TARGET_GATES = 20

# The floor on the other side. scans_per_gate_for() rounds, so a gate of N scans
# has its length quantised to about 1/(2N); ten scans keeps that under 5 %, which
# is still an order of magnitude below the dead-time systematic this driver
# exists to correct.
MIN_SCANS_PER_GATE = 10


def plan_gates(counting_time_s, scan_rate_hz, max_gate_s=MAX_GATE_S,
               target_gates=DEFAULT_TARGET_GATES,
               min_scans_per_gate=MIN_SCANS_PER_GATE):
    """Split a total counting time into a gate length and a number of gates.

    This is the whole of the driver's simple-mode policy, kept here as
    arithmetic so that it can be checked without a device: one number in, the
    two the acquisition layer actually needs out. ``gate_s * n_gates`` equals
    ``counting_time_s`` exactly, so the counting time asked for is the counting
    time delivered -- the split changes only how it is diced.

    Three constraints, in decreasing order of how hard they are:

      * a gate may not exceed ``max_gate_s``. Hard: past it LJM's host-side
        buffering becomes the limit and it is not characterised here.
      * aim for ``target_gates``, so the variance diagnostic has something to
        work with. A preference.
      * keep at least ``min_scans_per_gate`` scans in a gate, so that the
        rounding in ``scans_per_gate_for()`` does not become the dominant error.
        Also a preference, and the first one given up -- a counting time shorter
        than one such gate simply becomes a single short gate rather than an
        error, because there is nothing wrong with a short measurement.

    Returns ``(gate_s, n_gates)``.
    """
    if counting_time_s <= 0:
        msg = "counting_time_s must be positive"
        raise ValueError(msg)
    if scan_rate_hz <= 0:
        msg = "scan_rate_hz must be positive"
        raise ValueError(msg)
    if max_gate_s <= 0 or target_gates < 1 or min_scans_per_gate < 1:
        msg = "max_gate_s, target_gates and min_scans_per_gate must be positive"
        raise ValueError(msg)

    # The epsilons are for the boundary cases, where a quotient that is exactly
    # an integer in decimal is a hair either side of it in binary: without them a
    # counting time that divides evenly can be split one gate further than it
    # needs (ceil) or one gate short of what it could use (floor). Harmless
    # either way, but it makes the plan reported in the log look arbitrary.
    n_min = int(math.ceil(counting_time_s / max_gate_s - 1e-9))
    n_max = int(math.floor(
        counting_time_s * scan_rate_hz / min_scans_per_gate + 1e-9))

    # n_min wins a conflict, because it is the only one of the three that is a
    # limit rather than a preference. A scan rate low enough for the two to
    # disagree (under 10 Hz) gives short-of-ten-scan gates and keeps the cap.
    n_gates = max(1, n_min, min(int(target_gates), n_max))
    return counting_time_s / n_gates, n_gates


# --- the part that talks to a device ----------------------------------------

def counter_scan_list(counter_dio=DEFAULT_COUNTER_DIO):
    """Scan list: the 0xFFFF guard, then counter + CORE_TIMER, both 32-bit.

    Two separate ordering constraints, both load-bearing rather than cosmetic:

      * GUARD_CHANNEL must come first, because LJM reads the first channel to
        locate an auto-recovery gap and every register below it can return
        0xFFFF. See the comment on GUARD_CHANNEL.
      * STREAM_DATA_CAPTURE_16 must directly follow each 32-bit register, which
        is how the device hands over the high half of the one it just latched.
    """
    return [
        GUARD_CHANNEL,
        "DIO%d_EF_READ_A" % counter_dio,
        "STREAM_DATA_CAPTURE_16",
        "CORE_TIMER",
        "STREAM_DATA_CAPTURE_16",
    ]


class StreamCounter:
    """Streamed counter acquisition against one open LJM handle.

    ljm is injected so tests can drive this with a fake. handle is opaque here;
    the caller owns opening and closing the device.
    """

    # guard, counter LSW, counter MSW, timer LSW, timer MSW -- see
    # counter_scan_list(). Channel 0 is the guard and is discarded.
    N_CHANNELS = 5

    def __init__(self, ljm, handle, counter_dio=DEFAULT_COUNTER_DIO,
                 scan_rate_hz=1000.0, gate_s=0.1, scans_per_read=None):
        self.ljm = ljm
        self.handle = handle
        self.counter_dio = counter_dio
        self.scan_rate_requested = float(scan_rate_hz)
        self.gate_s = float(gate_s)
        self.scans_per_read = scans_per_read

        self.scan_rate_actual = None
        self.scans_per_gate = None
        self._carry_counter = []
        self._carry_timer = []
        self._next_gate_index = 0
        self._running = False

    # -- configuration --

    def clock_preamble(self):
        """Disable all three DIO_EF clocks. Mandatory, every session.

        T7 firmware enables Clock0 by factory default and Clock0 blocks *both*
        CIO0 and CIO1, so without this neither counter counts -- and there is no
        error, just zeros. Per docs/CLAUDE_CODE_CHANNELS.md this is the first bug
        anyone hits on this rig.
        """
        for name, value in CLOCK_PREAMBLE:
            self.ljm.eWriteName(self.handle, name, value)

    def disable_counter(self, counter_dio):
        """Disable one counter's DIO_EF.

        Used when switching channels: leaving both enabled costs nothing
        electrically but invites the wrong tau being applied to the wrong
        column, which is the failure the per-channel table exists to prevent.
        """
        self.ljm.eWriteName(self.handle, "DIO%d_EF_ENABLE" % counter_dio, 0)

    def configure_counter(self, verify=True):
        """Run the clock preamble, then enable the high-speed counter.

        The disable/set-index/enable order is required: writing DIO#_EF_INDEX
        while the EF is enabled throws.

        verify reads DIO#_EF_ENABLE back and raises if it is 0. That read is the
        only way to catch a clock conflict, which otherwise lets the write
        succeed and leaves the counter dead.
        """
        self.clock_preamble()

        prefix = "DIO%d_EF" % self.counter_dio
        self.ljm.eWriteName(self.handle, prefix + "_ENABLE", 0)
        self.ljm.eWriteName(self.handle, prefix + "_INDEX", HS_COUNTER_EF_INDEX)
        self.ljm.eWriteName(self.handle, prefix + "_ENABLE", 1)

        if verify:
            self.verify_counter_enabled()

    def verify_counter_enabled(self):
        """Confirm the counter actually came up enabled."""
        state = self.ljm.eReadName(self.handle, "DIO%d_EF_ENABLE" % self.counter_dio)
        if not state:
            msg = (
                "DIO%d_EF_ENABLE read back as %r after being set to 1. A clock "
                "resource conflict fails exactly this way, silently. Check that "
                "Clock0 is disabled (its factory default is enabled, and it blocks "
                "both CIO0 and CIO1) and that no other DIO_EF is enabled."
                % (self.counter_dio, state)
            )
            raise CounterEnableError(msg)
        return True

    def configure_stream(self, buffer_size_bytes=32768, resolution_index=0):
        self.ljm.eWriteName(self.handle, "STREAM_CLOCK_SOURCE", 0)
        self.ljm.eWriteName(self.handle, "STREAM_RESOLUTION_INDEX", resolution_index)
        self.ljm.eWriteName(self.handle, "STREAM_BUFFER_SIZE_BYTES", buffer_size_bytes)

    # -- lifecycle --

    def start(self):
        """Start streaming and adopt the scan rate the device reports.

        Any carried scans are dropped first, and that is not tidiness. The
        modular difference is only valid if fewer than 2^32 true counts elapsed
        between the two samples -- 71 min at 1 Mcps, 12 h at 100 kcps. Inside a
        running stream at 1 kHz the margin is about four million fold, so the
        modulo is exact. Across a stop/start, or any gap of unknown length, it is
        a silent lie. So every stream session begins from a fresh baseline.
        """
        self._carry_counter = []
        self._carry_timer = []

        names = counter_scan_list(self.counter_dio)
        addresses = self.ljm.namesToAddresses(len(names), names)[0]

        scans_per_read = self.scans_per_read
        if scans_per_read is None:
            scans_per_read = max(1, int(round(self.gate_s * self.scan_rate_requested)))

        actual = self.ljm.eStreamStart(
            self.handle, scans_per_read, len(addresses), addresses,
            self.scan_rate_requested,
        )
        # LJM returns the achievable rate; on some versions it is only available
        # from the register, so fall back rather than trusting the request
        if not actual:
            actual = self.ljm.eReadName(self.handle, "STREAM_SCANRATE_HZ_ACTUAL")
        self.scan_rate_actual = float(actual)
        self.scans_per_gate = scans_per_gate_for(self.gate_s, self.scan_rate_actual)
        self._running = True
        return self.scan_rate_actual

    def stop(self):
        if self._running:
            self.ljm.eStreamStop(self.handle)
            self._running = False

    # -- reading --

    def set_gate(self, gate_s):
        """Change the gate length without restarting the stream.

        Only arithmetic: the scan rate is unchanged, so this just changes how
        many scans are differenced. Gates longer than one read simply accumulate
        across reads, and gates shorter than one read yield several per read.
        Used by the loopback self-test's gate-scaling ladder, where restarting
        the stream at every point would be both slower and less faithful to the
        production path.
        """
        if self.scan_rate_actual is None:
            msg = "gate length can only be changed once the stream has started"
            raise StreamError(msg)
        self.gate_s = float(gate_s)
        self.scans_per_gate = scans_per_gate_for(self.gate_s, self.scan_rate_actual)
        self.reset_gate_boundary()
        return self.scans_per_gate

    def reset_gate_boundary(self):
        """Drop carried scans so the next gate starts from the next scan read.

        For a swept measurement this is what keeps a gate inside one sweep point.
        The stream runs continuously, so whatever is carried over spans the
        settling after the last change; discarding it means the gate that follows
        lies wholly within the dwell.

        The cost is one extra read: a gate needs the scan at both of its edges,
        so having thrown away the carried closing scan that would have served as
        the next opening edge, one has to be re-established.

        That cost is per *reset*, not per gate -- successive read_gates() calls
        carry the closing scan forward, so consecutive gates are contiguous and
        free. Call this once per sweep point, not once per gate: K gates then
        cost K + 1 reads rather than 2K. With scans_per_read equal to one gate
        the priming read is one gate long, so the overhead is 1/K.
        """
        dropped = len(self._carry_counter)
        self._carry_counter = []
        self._carry_timer = []
        return dropped

    def read_gates(self):
        """Read one buffer and return whatever gates it completed.

        Scans left over at the end are carried into the next call, so gate
        boundaries never depend on how the reads happen to land.

        A gate needs the scan at both of its edges, so with scans_per_read equal
        to one gate's worth the first call returns nothing and every call after
        it returns one gate. That one-read priming latency is inherent to
        differencing, not a bug -- there is no gate until a second edge exists.
        """
        if not self._running:
            msg = "stream is not running"
            raise StreamError(msg)

        result = self.ljm.eStreamRead(self.handle)
        data = result[0]
        device_backlog, ljm_backlog = result[1], result[2]

        n_dummy = count_dummy_samples(data)
        channels = deinterleave(data, self.N_CHANNELS)

        # channels[0] is the guard channel; it exists so LJM can find an
        # auto-recovery gap and carries nothing we want.
        counter = [reconstruct_u32(lo, hi) for lo, hi in zip(channels[1], channels[2])]
        timer = [reconstruct_u32(lo, hi) for lo, hi in zip(channels[3], channels[4])]

        self._carry_counter.extend(counter)
        self._carry_timer.extend(timer)

        gates, consumed = gates_from_scans(
            self._carry_counter, self._carry_timer, self.scans_per_gate,
            scan_rate_actual=self.scan_rate_actual,
            first_index=self._next_gate_index,
        )

        if consumed:
            # keep the closing scan: it is the opening edge of the next gate
            self._carry_counter = self._carry_counter[consumed:]
            self._carry_timer = self._carry_timer[consumed:]
            self._next_gate_index += len(gates)

        extra = []
        if n_dummy:
            extra.append("LJM_DUMMY_SEEN")
        if device_backlog:
            extra.append("DEVICE_BACKLOG")
        if extra:
            for gate in gates:
                gate.flags = tuple(list(gate.flags) + extra)

        return gates, {
            "device_backlog": device_backlog,
            "ljm_backlog": ljm_backlog,
            "dummy_samples": n_dummy,
            "scans_read": len(counter),
        }

    def __enter__(self):
        self.configure_counter()
        self.configure_stream()
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False
