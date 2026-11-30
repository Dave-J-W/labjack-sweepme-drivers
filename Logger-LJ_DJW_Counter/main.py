# This Device Class is published under the terms of the MIT License.
# Required Third Party Libraries, which are included in the Device Class
# package for convenience purposes, may have a different license. You can
# find those in the corresponding folders or contact the maintainer.
#
# MIT License
#
# Copyright (c) 2023 SweepMe! GmbH (sweep-me.net)
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

# SweepMe! device class
# Type: Logger
# Device: Labjack T-series

import os
import sys
import time

# adding the libs folder to path is needed so that the BaseClass can find the labjack ljm package
from pysweepme.FolderManager import addFolderToPATH
addFolderToPATH()

try:
    # pysweepme >= 1.6.1.1 exports this; SweepMe! 1.6.x and newer bundle it
    from pysweepme import load_source
except ImportError:
    # SweepMe! 1.5.6 ships a pysweepme with no load_source anywhere, and the
    # imp.load_source this driver originally used was removed from the stdlib in
    # Python 3.12. Depend on neither: importlib does the same job and has been
    # stdlib on every Python SweepMe! has shipped. Keep the sys.modules
    # registration, because the BaseClass is deliberately loaded under a
    # driver-name-qualified name.
    import importlib.machinery
    import importlib.util
    import types

    def load_source(modname: str, filename: str) -> types.ModuleType:
        """Load a .py file as a module registered in sys.modules under modname."""
        loader = importlib.machinery.SourceFileLoader(modname, filename)
        spec = importlib.util.spec_from_file_location(modname, filename, loader=loader)
        if spec is None:
            msg = f"Failed to import from {filename}"
            raise ImportError(msg)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module.__name__] = module
        loader.exec_module(module)
        return module

main_path = os.path.dirname(os.path.abspath(__file__))
driver_name = os.path.basename(main_path)

# We assign a module name that depends on the driver name to make sure each driver imports its own version
# of the Base class as this reduces friction when SweepMe! labjack drivers use different versions of the base class.
Labjack_T_Series_BaseClass = load_source(driver_name + ".BaseClass",
                                         main_path + os.sep + "Labjack_T_Series_BaseClass.py")
html_docu = load_source(driver_name + ".html_docu", main_path + os.sep + "html_docu.py")

# Acquisition, per-channel parameters and the dead-time correction. Loaded the
# same driver-qualified way as the base class so that two Labjack drivers
# installed side by side cannot collide in sys.modules.
t7_stream = load_source(driver_name + ".t7_stream", main_path + os.sep + "t7_stream.py")
channels = load_source(driver_name + ".channels", main_path + os.sep + "channels.py")
deadtime = load_source(driver_name + ".deadtime", main_path + os.sep + "deadtime.py")
loopback = load_source(driver_name + ".loopback_selftest",
                       main_path + os.sep + "loopback_selftest.py")

# The tiered hardware self-test. Loaded the same driver-qualified way, but
# separately guarded: it is a convenience for the bench, not part of measuring,
# so a syntax error or a missing file there must cost the user three buttons
# rather than the whole driver.
try:
    selftest = load_source(driver_name + ".selftest", main_path + os.sep + "selftest.py")
    selftest_error = ""
except Exception as _exc:  # noqa: BLE001 - the driver must load without it
    selftest = None
    selftest_error = str(_exc)

# Options that mean "whatever the channel table says", so the GUI does not have
# to duplicate the per-channel defaults.
FROM_CHANNEL = "as configured"

# Same idea for the two signal-path overrides, which are text fields rather than
# dropdowns because the value is a number the user reads off a manual or a
# one-shot's timing resistor, not a choice from a list.
FROM_FRONTEND = "as configured"

# The shaping switch positions, shortest first -- and the shortest is the
# default, deliberately.
#
# An earlier revision made this a parameter with no default that blocked
# acquisition until it was set, on the grounds that tau_B is about 2.2x the
# shaping time so a wrong value scales every corrected rate on channel B. That
# reasoning does not survive Communique 6: channel B's tau band is 127 % of
# nominal at *every* shaping setting, which is past the break-even in
# channels.correction_is_beneficial(), so the correction is withheld and the raw
# rate is reported. The shaping therefore scales no corrected rate at all -- only
# the advisory tau_used_s, loss_expected and m_tau_max columns. It regains teeth
# when the model is forced back to type2, where it arms the ambiguity guard, and
# there the shortest setting is the *loosest* guard -- which is why initialize()
# says out loud which value it is working with.
#
# Blocking acquisition on a parameter that only qualifies the diagnostics, on a
# rig whose channel B front end is expected to change, is the wrong trade.
SHAPING_OPTIONS = ["%.1f" % s for s in channels.SELECTABLE_SHAPING_US]

# The gate cap lives with the acquisition arithmetic that enforces it.
MAX_GATE_S = t7_stream.MAX_GATE_S

# Simple mode's default. One second per point is the usual photon-counting
# starting point, and plan_gates() turns it into 20 gates of 50 ms.
DEFAULT_COUNTING_TIME_S = 1.0

# Extra columns that only exist when several gates are averaged: with one gate
# there is no spread to measure, and two permanently-NaN columns would be noise.
FANO_COLUMNS = ("fano_measured", "fano_predicted")
FANO_UNITS = {"fano_measured": "", "fano_predicted": ""}

# Below this many gates the variance estimate is too noisy to conclude anything:
# its relative standard error is sqrt(2/(K-1)), which is 71 % at K = 5. The
# diagnostic still reports, but it will not flag, and it says so.
FANO_MIN_USEFUL_GATES = 10

# PWM Out is only available on these T7 pins. FIO0 is on the screw terminals, so
# it is the easiest jumper to the DB15 counter pins.
PWM_PIN_OPTIONS = ["FIO0", "FIO2", "FIO3", "FIO4", "FIO5"]

# The scope used to be a dropdown here, with its runtime in the label. It is now
# one action per tier instead. An action takes no arguments and message_box
# cannot return an answer, so clicking the tier is the only way the user can
# consent to it -- and tiers 2 and 3 drive an output pin and want the PMT off the
# counter terminal, which should not happen because a dropdown was left on a
# setting from last week. The runtimes live in the action names' documentation.
CABLE_OPTIONS = ["short_jumper", "production"]

# Spellings of "leave it alone" accepted in the two signal-path text fields.
# Blank counts, because clearing a field is the obvious way to say nothing.
FROM_FRONTEND_SPELLINGS = ("", FROM_FRONTEND, "as frontend", "auto", "default", "-")


# Streamable timer registers and STREAM_DATA_CAPTURE_16 were added in T7 firmware
# 1.0071, so the whole gating scheme depends on it. The command-response driver
# this replaces never streamed, so this requirement was never exercised before --
# worth checking rather than discovering as mysteriously wrong counts.
FIRMWARE_MIN_STREAM_TIMERS = 1.0071
FIRMWARE_RECOMMENDED = 1.0283


def _optional_float(value, field):
    """A text field that may say "as configured" instead of a number.

    Anything unparseable raises rather than being read as "as configured": a
    typo in a field that silently means "ignore me" would change the composed
    tau, and nothing in the data would show for it.
    """
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in FROM_FRONTEND_SPELLINGS:
        return None
    try:
        return float(text)
    except ValueError:
        msg = (f"{field}: expected a number or {FROM_FRONTEND!r}, got {text!r}. "
               "Clear the field to take the value from the front end.")
        raise ValueError(msg) from None


class Device(Labjack_T_Series_BaseClass.LabjackBaseClass):
    """ the Class that will be used by the logger module to control the instrument.
        Only semantic functions are called by SweepMe!"""

    description = html_docu.html_driver_descript

    # Buttons SweepMe! renders for this driver, cheapest first.
    #
    # One self-test action per tier, split by what has to be cabled: tier 1 needs
    # nothing and touches no output, tiers 2 and 3 need a jumper and drive FIO0.
    # Clicking the tier is the consent -- an action takes no arguments, so there
    # is no other way to obtain it, and a dropdown left on last week's setting is
    # not consent to drive a pin.
    #
    # All of them are offline maintenance: tiers 2 and 3 need a DIO_EF clock,
    # which blocks one of the counters, and they refuse while a measurement is
    # configured.
    #
    # The same three tiers are also GUI checkboxes, run in deinitialize() at the
    # end of a run (END_OF_RUN_TESTS). That is the primary route: on SweepMe!
    # 1.5.7.9 an action clicked outside a run had no open port in the SR400
    # driver, and the buttons are kept for versions that do hand one over.
    actions = [
        "run_self_test",
        "run_self_test_loopback",
        "run_self_test_loopback_full",
        "verify_deadtime_branch",
    ]

    def __init__(self):
        super().__init__()

        self.shortname = "LJ Counter"  # short name will be shown in the sequencer
        self.variables = list(deadtime.Correction.COLUMNS)
        self.units = [deadtime.Correction.UNITS[c] for c in self.variables]
        # flags is a bitfield, so it is saved but not plotted
        self.plottype = [c != "flags" for c in self.variables]
        self.savetype = [True] * len(self.variables)

        self.parameters = {}
        self.output_highs = []
        self.output_lows = []

        self.stream = None
        self.channel_spec = None
        self.results = []
        self.simple_mode = True
        self.counting_time_s = DEFAULT_COUNTING_TIME_S
        self.gates_to_average = 1
        self.presented_width_s = None
        self.presented_amplitude_v = None
        self.last_correction = None
        self.last_fano = None

    def set_GUIparameter(self):
        """Three fields at the top; everything else is an override below them.

        SweepMe! renders these in insertion order and has no collapsible
        sections, so "advanced" is expressed by ordering and by labelling: the
        three fields a measurement actually needs come first, and every field
        below the first Advanced heading has a default that is correct for this
        rig as wired. None of them has to be touched to take data.
        """
        GUIparameter = {
            "Acquisition": None,
            "Channel": list(channels.channel_names()),
            "Counting time in s": DEFAULT_COUNTING_TIME_S,
            "Simple mode": True,
            " ": None,
            # Unchecking "Simple mode" hands the gate and the averaging to the
            # first two of these instead of deriving them. They are read only in
            # that case, so a stale or nonsensical value left in either cannot
            # block a simple-mode measurement. The scan rate is read in both
            # modes -- in simple mode it bounds how finely plan_gates() may dice.
            "Advanced - gate timing": None,
            "Gate time in s": 0.1,
            "Gates to average": 1,
            "Scan rate in Hz": 1000.0,
            "  ": None,
            "Advanced - signal path": None,
            "Front end": [FROM_CHANNEL] + list(channels.frontend_names()),
            "Shaping time in us": SHAPING_OPTIONS,
            "Pulse width at the T7 in ns": FROM_FRONTEND,
            "Pulse amplitude at the T7 in V": FROM_FRONTEND,
            "Dead-time model": [FROM_CHANNEL, "none", "type1", "type2"],
            "Allow provisional tau": False,
            "   ": None,
            "Advanced - loopback self-test": None,
            "Self-test PWM pin": PWM_PIN_OPTIONS,
            "Self-test cable": CABLE_OPTIONS,
            "Self-test rollover in s": loopback.ROLLOVER_DEFAULT_S,
            "    ": None,
            "End-of-run self-tests - run once after the last point": None,
            **{label: False for label, _, _, _ in self.END_OF_RUN_TESTS},
        }
        return GUIparameter

    def get_GUIparameter(self, parameter):
        """ parse and store GUI options"""

        port_string: str = parameter["Port"]  # "TX:SN"
        try:
            serial_number = int(port_string.split(":SN")[-1])
        except ValueError:
            serial_number = None
        self.parameters["serial number"] = serial_number

        model = port_string.split(":SN")[0]
        if model and "T7" not in model:
            msg = ("This driver streams the T7 high-speed counter with CORE_TIMER; "
                   f"the selected device reports as {model!r}. Only T7 is supported.")
            raise ValueError(msg)

        self.channel_name = parameter["Channel"]

        # The scan rate governs in both modes: in simple mode it is what bounds
        # how finely the counting time can be diced.
        self.scan_rate_hz = float(parameter["Scan rate in Hz"])
        if self.scan_rate_hz <= 0:
            msg = "Scan rate must be positive"
            raise ValueError(msg)

        self.simple_mode = bool(parameter["Simple mode"])
        if self.simple_mode:
            self.counting_time_s = float(parameter["Counting time in s"])
            if self.counting_time_s <= 0:
                msg = "Counting time must be positive"
                raise ValueError(msg)
            if self.counting_time_s * self.scan_rate_hz < 1:
                msg = (f"A {self.counting_time_s} s counting time at "
                       f"{self.scan_rate_hz} Hz is less than one scan, so there is no "
                       "gate to take. Lengthen the counting time, or raise the scan "
                       "rate under Advanced - gate timing.")
                raise ValueError(msg)
            # Everything under Advanced - gate timing is derived, not read; a
            # value left there from an earlier manual run cannot block this.
            self.gate_s, self.gates_to_average = t7_stream.plan_gates(
                self.counting_time_s, self.scan_rate_hz)
        else:
            self.gate_s = float(parameter["Gate time in s"])
            self.gates_to_average = int(parameter["Gates to average"])
            if self.gates_to_average < 1:
                msg = "Gates to average must be at least 1"
                raise ValueError(msg)
            if self.gate_s <= 0:
                msg = "Gate time must be positive"
                raise ValueError(msg)
            if self.gate_s > MAX_GATE_S:
                msg = (f"Gate time {self.gate_s} s exceeds the {MAX_GATE_S} s limit. Long "
                       "gates put LJM's host-side buffering in the way, which is not "
                       "characterised here. For a long integration, average many short "
                       "gates instead -- the statistics are the same, and the spread "
                       "across gates can then be checked against the Fano factor.")
                raise ValueError(msg)
            if self.gate_s * self.scan_rate_hz < 1:
                msg = (f"A {self.gate_s} s gate at {self.scan_rate_hz} Hz is less than one "
                       "scan. Raise the scan rate or lengthen the gate.")
                raise ValueError(msg)
            self.counting_time_s = self.gate_s * self.gates_to_average

        frontend = parameter["Front end"]
        self.frontend = None if frontend == FROM_CHANNEL else frontend
        self.allow_provisional = bool(parameter["Allow provisional tau"])

        model_choice = parameter["Dead-time model"]
        self.model_override = None if model_choice == FROM_CHANNEL else model_choice

        # Shaping only applies to a front end that has a shaping control, and
        # channels.resolve() rejects it otherwise, so only pass it on when the
        # selected front end actually wants it. It always has a value now -- see
        # SHAPING_OPTIONS for why the shortest setting is a defensible default.
        self.shaping_us = float(parameter["Shaping time in us"])

        # What the T7 pin actually sees, when that is not what the front end
        # emits: a pulse stretcher, a NIM->TTL converter, a width read off a
        # manual this table does not have. Two fields rather than one because the
        # two fixes are separate -- a one-shot solves the width, a converter
        # solves the level, and fitting one does not imply the other.
        width_ns = _optional_float(parameter["Pulse width at the T7 in ns"],
                                   "Pulse width at the T7 in ns")
        self.presented_width_s = None if width_ns is None else width_ns * 1e-9
        self.presented_amplitude_v = _optional_float(
            parameter["Pulse amplitude at the T7 in V"],
            "Pulse amplitude at the T7 in V")
        if self.presented_width_s is not None and self.presented_width_s <= 0:
            msg = "Pulse width at the T7 must be positive"
            raise ValueError(msg)

        self.selftest_pwm_dio = int(parameter["Self-test PWM pin"].replace("FIO", ""))
        self.selftest_cable = parameter["Self-test cable"]
        self.selftest_rollover_s = float(parameter["Self-test rollover in s"])
        if self.selftest_rollover_s <= 0:
            msg = "Self-test rollover duration must be positive"
            raise ValueError(msg)
        self.end_of_run_tests = [
            entry for entry in self.END_OF_RUN_TESTS if bool(parameter.get(entry[0], False))
        ]

        # The spread across averaged gates is a free check on tau and the wiring,
        # so the two Fano columns appear only when there is a spread to measure.
        self.variables = list(deadtime.Correction.COLUMNS)
        if self.gates_to_average > 1:
            self.variables += list(FANO_COLUMNS)
        units = dict(deadtime.Correction.UNITS)
        units.update(FANO_UNITS)
        self.units = [units[v] for v in self.variables]
        self.plottype = [v != "flags" for v in self.variables]
        self.savetype = [True] * len(self.variables)

        self.channel_spec = self._resolve_channel()

        # Variable names are fixed, but record what they were measured with so a
        # data file is self-describing.
        self.parameters.update({
            "channel": self.channel_name,
            "counter_dio": self.channel_spec["counter_dio"],
            "frontend": self.channel_spec.get("frontend"),
            "deadtime_model": self.channel_spec["deadtime_model"],
            "tau_nom_s": self.channel_spec["tau_nom_s"],
            # Both the counting time and the split it was diced into: a file that
            # records only one of them cannot be re-binned or compared.
            "counting_time_s": self.counting_time_s,
            "gate_s": self.gate_s,
            "gates_averaged": self.gates_to_average,
            "simple_mode": self.simple_mode,
            "scan_rate_hz": self.scan_rate_hz,
            "shaping_us": self.channel_spec.get("shaping_us"),
        })

    def _resolve_channel(self):
        """Build the channel spec, letting channels.py do the validation."""
        name = self.channel_name
        fe_name = self.frontend or channels.DEFAULT_FRONTEND.get(name)
        wants_shaping = bool(
            fe_name and channels.get_frontend(fe_name)["shaping_scalable"]
        )

        # channels.resolve() rejects both overrides on a channel with no
        # selectable front end, so they are only passed where they mean something.
        overrides = {}
        if fe_name is not None:
            if self.presented_width_s is not None:
                overrides["presented_width_s"] = self.presented_width_s
            if self.presented_amplitude_v is not None:
                overrides["presented_amplitude_v"] = self.presented_amplitude_v

        spec = channels.resolve(
            name,
            shaping_us=self.shaping_us if wants_shaping else None,
            frontend=self.frontend,
            allow_provisional=self.allow_provisional,
            **overrides,
        )
        if self.model_override:
            spec["deadtime_model"] = self.model_override
        return spec

    # -- semantic functions --

    def initialize(self):
        """Refuse configurations that cannot produce trustworthy data."""
        spec = self.channel_spec

        self._check_firmware()
        self._report_timing_plan()
        self._report_shaping(spec)

        if spec.get("t7_input_ok") is False:
            problems = "; ".join(spec.get("t7_input_problems", []))
            msg = (f"Front end {spec.get('frontend')} cannot drive a T7 counter input "
                   f"as configured: {problems}. This is a wiring problem, not a "
                   "correctable one -- the loss it causes is amplitude- or "
                   "width-dependent and no dead-time model describes it. If the "
                   "hardware that fixes it is already fitted -- a pulse stretcher, a "
                   "NIM->TTL converter -- state what the T7 pin actually sees under "
                   "Advanced - signal path and this check will use that instead.")
            raise ValueError(msg)

        if "PROVISIONAL_TAU" in spec.get("config_flags", ()):
            # allowed, since the user opted in, but say so in the log rather than
            # letting it pass silently
            self._notify(
                f"{self.shortname}: front end {spec.get('frontend')} has provisional "
                "dead-time parameters. Every gate will carry PROVISIONAL_TAU. "
                "Confirm against the datasheet before trusting a corrected rate."
            )

    def _report_timing_plan(self):
        """Say what the counting time was turned into, once per branch.

        Simple mode derives the gate and the gate count, so they are not visible
        anywhere in the GUI. The wall-clock figure is included because it is not
        quite the counting time: one priming read per point re-establishes the
        opening edge that the boundary reset discarded, so a point costs K + 1
        gates of wall clock for K gates of counting. That is 5 % at the default
        twenty gates and 100 % at one, which is a large enough range to be worth
        printing rather than assuming.
        """
        if not self.simple_mode:
            return
        wall_s = self.counting_time_s * (1.0 + 1.0 / self.gates_to_average)
        note = ("%s: %.4g s counting time -> %d gate%s of %.4g s at %.0f Hz. "
                "Each point takes about %.4g s of wall clock: one extra gate per "
                "point primes the boundary after the settling is discarded."
                % (self.shortname, self.counting_time_s, self.gates_to_average,
                   "" if self.gates_to_average == 1 else "s", self.gate_s,
                   self.scan_rate_hz, wall_s))
        if self.gates_to_average == 1:
            note += (" One gate, so there is no spread to measure and no variance "
                     "diagnostic. Lengthen the counting time to get one.")
        elif self.gates_to_average < FANO_MIN_USEFUL_GATES:
            note += (" Under %d gates the variance diagnostic reports but cannot "
                     "conclude anything, so it will not flag."
                     % FANO_MIN_USEFUL_GATES)
        self._notify(note)

    def _report_shaping(self, spec):
        """Say which shaping the dead time was scaled by, when one applies.

        The GUI defaults to the shortest switch position rather than blocking on
        it, which is defensible only because of what the shaping does and does
        not reach:

          * with the correction withheld -- channel B as shipped -- it scales
            tau_used_s, loss_expected and m_tau_max, all advisory. No reported
            rate moves.
          * with the model forced to type2, it also sets the ambiguity guard,
            which is armed from tau_max. The shortest setting gives the largest
            turnover and hence the *loosest* guard, so understating the shaping
            there is the one case that can let a bad gate through.
        """
        shaping = spec.get("shaping_us")
        if shaping is None:
            return
        note = ("%s: front end %s dead time scaled to the %.1f us shaping setting "
                "(tau_nom %.2f us). Check it against the front-panel switch."
                % (self.shortname, spec.get("frontend"), shaping,
                   spec["tau_nom_s"] * 1e6))
        if spec.get("deadtime_model") == "type2":
            note += (" The ambiguity guard is armed from tau_max, so a shaping "
                     "shorter than the hardware's makes that guard too permissive.")
        else:
            note += (" No corrected rate depends on it here -- only "
                     "tau_used_s, loss_expected and m_tau_max.")
        self._notify(note)

    def configure(self):
        """Enable the counter and start streaming.

        The clock preamble runs first and the enable is read back, because a
        clock resource conflict fails at enable time and is otherwise silent --
        Clock0 is enabled by factory default and blocks both CIO0 and CIO1.
        """
        spec = self.channel_spec
        scans_per_gate = max(1, int(round(self.gate_s * self.scan_rate_hz)))

        self._set_counter_pin_to_input(spec["counter_dio"])

        self.stream = t7_stream.StreamCounter(
            ljm=Labjack_T_Series_BaseClass.ljm,
            handle=self.handle,
            counter_dio=spec["counter_dio"],
            scan_rate_hz=self.scan_rate_hz,
            gate_s=self.gate_s,
            scans_per_read=scans_per_gate,
        )
        self.stream.configure_counter()      # preamble + enable + verify
        self.stream.configure_stream()
        actual = self.stream.start()

        # the device quantises the scan interval, so adopt what it reports
        self.parameters["scan_rate_actual_hz"] = actual
        self.parameters["scans_per_gate"] = self.stream.scans_per_gate

    def unconfigure(self):
        if self.stream is not None:
            try:
                self.stream.stop()
            finally:
                # leave no counter enabled behind us: a stale DIO_EF would block
                # the other channel, and block the loopback self-test's clock
                try:
                    self.stream.disable_counter(self.channel_spec["counter_dio"])
                except Exception:  # noqa: BLE001 - teardown must not mask the real error
                    pass
                self.stream = None

    def deinitialize(self):
        """Run the end-of-run self-tests ticked in the GUI, on the run's open handle."""
        self._run_end_of_run_tests()

    def _measure_one_gate(self):
        """One gate, with the boundary reset first so it lies inside this dwell.

        Use this for a gate that has to start *after* something changed -- the
        first gate of a sweep point, or either side of the attenuator move in
        verify_deadtime_branch. It costs one priming read, because the reset
        throws away the carried scan that would have been the opening edge and a
        gate needs the scan at both of its edges.

        For consecutive gates within one point use _read_one_gate() instead: the
        closing scan of each gate is the opening scan of the next, so the priming
        read is paid once per point rather than once per gate.
        """
        if self.stream is None:
            msg = "measure() called before configure()"
            raise RuntimeError(msg)

        self.stream.reset_gate_boundary()
        return self._read_one_gate()

    def _read_one_gate(self):
        """Wait for the next complete gate and correct it, resetting nothing.

        The stream is continuous and read_gates() carries the closing scan
        forward, so successive calls return successive gates with no gap and no
        dead time between them.
        """
        if self.stream is None:
            msg = "measure() called before configure()"
            raise RuntimeError(msg)

        # eStreamRead blocks until a bufferful is available, so this paces itself;
        # the deadline is only here to fail loudly rather than hang if the device
        # stops delivering.
        deadline = time.time() + max(5.0, 10.0 * self.gate_s)
        gates, stats = [], {}
        while not gates:
            if time.time() > deadline:
                msg = (f"No complete gate after {max(5.0, 10.0 * self.gate_s):.1f} s at a "
                       f"{self.gate_s} s gate. The stream is not delivering scans.")
                raise RuntimeError(msg)
            new, stats = self.stream.read_gates()
            gates.extend(new)

        # If several accumulated, the freshest is the one inside this dwell; the
        # others are older and are counted rather than silently dropped.
        gate = gates[-1]
        extra_flags = list(gate.flags)
        if len(gates) > 1:
            extra_flags.append("DEVICE_BACKLOG")

        correction = deadtime.correct(
            gate.counts_raw, gate.dt_s, self.channel_spec, extra_flags=extra_flags,
            # absolute anchors, so a wrap or a gap stays diagnosable offline
            counter_abs=gate.counter_abs, core_timer_abs=gate.core_timer_abs,
        )
        self.last_correction = correction
        self.last_stats = stats
        return correction

    def measure(self):
        """Acquire the configured number of gates and report one row.

        With one gate this is a single measurement. With several, they are
        averaged -- which is how a long integration is built here, rather than by
        lengthening the gate past where LJM's host buffering has been
        characterised. The statistics are identical and the spread across gates
        becomes a free check on tau and the wiring.

        The gate boundary is reset **once per point, not once per gate.** The
        reset exists to discard whatever the stream buffered during the settling
        after the last sweep change, and one reset at the top of the point does
        that for every gate that follows: they all lie inside the dwell. Resetting
        between them would re-pay the priming read K times over, so a K-gate point
        costs K + 1 reads rather than 2K -- 21 reads instead of 40 at the default
        twenty gates. The gates are also then contiguous, with no gap where the
        source could drift, which is what the variance diagnostic wants.
        """
        if self.stream is None:
            msg = "measure() called before configure()"
            raise RuntimeError(msg)

        self.stream.reset_gate_boundary()
        gates = [self._read_one_gate() for _ in range(self.gates_to_average)]

        if self.gates_to_average == 1:
            correction, diag = gates[0], None
        else:
            correction, diag = deadtime.average_gates(gates, self.channel_spec)
            if diag["n_gates"] < FANO_MIN_USEFUL_GATES:
                # sqrt(2/(K-1)) is 71 % at K = 5: the number is reported, but it
                # cannot support a conclusion, so it must not raise a flag either
                diag = dict(diag, flags=())

        self.last_correction = correction
        self.last_fano = diag

        row = correction.as_row()
        # the flags column travels as the bitfield the brief specifies, not text
        row[-1] = float(deadtime.flags_to_bits(correction.flags))
        if self.gates_to_average > 1:
            row += [diag["fano_measured"], diag["fano_predicted"]]
        self.results = row

    def call(self):
        """
        """
        return list(self.results)

    # -- driver actions --

    def verify_deadtime_branch(self):
        """Positively determine which side of the paralyzable turnover you are on.

        A paralyzable dead time makes the measured rate rise, peak at 1/(e*tau),
        then *fall*. Past the peak one measured rate maps to two true rates, and
        the driver would report the lower one while the light got brighter. No
        amount of staring at the count stream resolves that: on the principal
        branch dm/dn > 0 and past the turnover dm/dn < 0, so the only thing that
        settles it is a known perturbation.

        This is the positive test. Run it at setup and at the brightest point of
        a planned sweep. It is manual because it needs something actuated that the
        driver does not own -- an attenuator, a slit, the HV, a shutter.

        Two gates and one attenuator move:

            1. it measures m
            2. you reduce the flux by a known factor and confirm
            3. it measures m again and reports which branch you are on

        Inference from the count stream alone was considered and rejected --
        see docs/CLAUDE_CODE_MONOTONICITY.md. A decrease-versus-previous-gate
        test fires on noise about half the time for a stationary source, and on
        the falling edge of every emission peak.
        """
        if self.stream is None:
            msg = ("Configure a measurement first: this action reuses the running "
                   "stream so both gates are taken under identical settings.")
            raise RuntimeError(msg)

        spec = self.channel_spec
        if spec["deadtime_model"] != "type2":
            return (f"Channel {spec['name']} is {spec['deadtime_model']}, which is "
                    "monotonic and bounded by 1/tau -- it has no turnover, so there is "
                    "no branch to verify. Nothing done.")

        first = self._measure_one_gate()
        prompted = self._prompt(
            "Dead-time branch check, step 1 of 2.\n\n"
            f"Measured rate now: {first.rate_measured:.0f} cps "
            f"(m*tau_max = {first.m_tau_max:.3f}; the turnover is at "
            f"{deadtime.INV_E:.3f}).\n\n"
            "Now REDUCE the flux by a known factor -- attenuator, slit, HV or "
            "shutter -- then continue.\n\n"
            "If the measured rate goes UP when you reduce the flux, this channel is "
            "past the turnover and every corrected rate from it is wrong."
        )
        if not prompted:
            msg = ("This action needs the SweepMe! interface to pause while you move "
                   "the attenuator. From a script, take the two gates yourself and "
                   "call branch_verdict(first, second): measure(), read "
                   "last_correction, reduce the flux, measure() again.")
            raise RuntimeError(msg)

        second = self._measure_one_gate()
        return self.branch_verdict(first, second)

    def _prompt(self, msg):
        """Block until the user acknowledges. False if there is no interface.

        The pause *is* the mechanism here -- it is when the attenuator gets moved
        -- so unlike _notify() there is no useful fallback to stdout, and the
        caller has to be told it did not happen.
        """
        try:
            self.message_box(msg, blocking=True)
        except Exception:  # noqa: BLE001 - no UI, or a headless pysweepme script
            return False
        return True

    @staticmethod
    def branch_verdict(first, second, insensitive_fraction=0.02):
        """Read the branch off two gates taken either side of a flux reduction."""
        m1, m2 = first.rate_measured, second.rate_measured
        if m1 <= 0:
            return "No counts in the first gate; nothing to conclude."
        change = (m2 - m1) / m1

        if change > insensitive_fraction:
            return (f"SATURATED: rate rose {change * 100:+.1f} % when the flux was "
                    f"reduced ({m1:.0f} -> {m2:.0f} cps). This channel is past the "
                    "paralyzable turnover, so measured rate is double-valued and every "
                    "corrected rate is wrong. Attenuate until it falls with the flux.")
        if abs(change) <= insensitive_fraction:
            return (f"NEAR TURNOVER: rate barely moved ({change * 100:+.1f} %, "
                    f"{m1:.0f} -> {m2:.0f} cps) despite a real flux reduction. That is "
                    "the flat top of the response -- close enough to the turnover that "
                    "the correction is unreliable. Back off.")
        return (f"Principal branch confirmed: rate fell {-change * 100:.1f} % with the "
                f"flux ({m1:.0f} -> {m2:.0f} cps). Corrected rates are meaningful, "
                "subject to the reported sigma_sys.")

    # -- hardware self-test actions --

    def _ljm(self):
        """The LJM module the driver is actually using.

        Reached through the base class at call time, not captured at import, so
        the tests' fake injection (base.ljm = FakeLJM()) reaches selftest.py too.
        """
        return Labjack_T_Series_BaseClass.ljm

    def _t7_stream(self):
        return t7_stream

    def _loopback(self):
        return loopback

    def _main_module(self):
        return sys.modules[__name__]

    # The end-of-run self-tests, in the order they run: (GUI label, tier name,
    # selftest runner, needs the PWM pin). Tier 1 first: it needs no cabling, and
    # if the T7's own timebase is wrong nothing after it can be trusted.
    END_OF_RUN_TESTS = (
        ("Self-test tier 1 (no cabling)", "self-test tier 1", "run_tier1", False),
        ("Self-test tier 2 (PWM pin to counter pin jumper)", "self-test tier 2",
         "run_tier2", True),
        ("Self-test tier 3 (same jumper, ~9 min)", "self-test tier 3",
         "run_tier3", True),
    )

    def _run_end_of_run_tests(self):
        """Run the tiers ticked in the GUI, after the run's last point, on its handle.

        This is the durable route to the self-tests, adopted from the SR400
        driver. There, on SweepMe! 1.5.7.9 (measured 2026-11-10), an action
        clicked outside a run ran on a driver instance with no open port, so it
        could not reach the instrument. These actions would meet the same thing
        as a refusal for "no open connection" -- inferred, not yet seen on this
        driver. At the end of a run connect() has opened the handle and
        unconfigure() has stopped the stream and disabled the counter, which is
        exactly the state _refuse_if_busy() wants.

        Ticking a tier is the consent to it, as clicking its action was. A
        stopped run skips them: stop means stop. Each tier needs its own cabling,
        so a run that uses one is in practice a short sequence set up for that
        tier, not a data run with a test attached.
        """
        selected = getattr(self, "end_of_run_tests", [])
        if not selected or self.is_run_stopped():
            return
        for _label, tier, runner_name, needs_pwm_pin in selected:
            if self.is_run_stopped():
                return
            self._run_self_test(tier, runner_name, needs_pwm_pin)

    def _run_self_test(self, tier, runner_name, needs_pwm_pin):
        """Shared body for the self-test actions and end-of-run tests: refuse, run, report.

        Thin on purpose. Everything substantive lives in selftest.py, so that a
        syntax error or a missing file there costs the user three buttons rather
        than the whole driver.
        """
        try:
            if selftest is None:
                self.message_box(
                    f"{self.shortname}: the self-test module could not be loaded, so "
                    f"this action is unavailable ({selftest_error}). The driver itself "
                    f"is unaffected. Check that selftest.py is present next to main.py "
                    f"in the driver folder.")
                return

            refusal = selftest._refuse_if_busy(self, needs_pwm_pin=needs_pwm_pin)
            if refusal:
                self.message_box(f"{self.shortname} {tier}: {refusal}.")
                return

            report, path = getattr(selftest, runner_name)(self)

            summary = (f"{self.shortname} {tier}: "
                       f"{report.passed}/{report.checks} checks passed.")
            if report.aborted:
                summary += ("\n\nSTOPPED EARLY -- nothing below the failure point ran, "
                            "and nothing was left configured.")
            if report.failures:
                shown = report.failures[:5]
                summary += "\n\nFailed:\n" + "\n".join(f"  - {f}" for f in shown)
                if len(report.failures) > len(shown):
                    summary += f"\n  ... and {len(report.failures) - len(shown)} more."
            if path:
                summary += f"\n\nFull report:\n  {path}"
            elif report.write_error:
                summary += (f"\n\nThe report file could not be written "
                            f"({report.write_error}); the checks above are all there is.")
            self.message_box(summary)
        except Exception as exc:  # noqa: BLE001 - an action must never raise
            self.message_box(
                f"{self.shortname} {tier}: the self-test stopped with an error ({exc}). "
                f"The clocks and counters may be left enabled -- run one measurement "
                f"point, which reruns the clock preamble unconditionally, before "
                f"relying on the device.")

    def run_self_test(self):
        """Tier 1: no cabling change, and no output pin is touched. Seconds.

        Checks the T7 against its own 40 MHz reference: firmware, the clock
        preamble's read-back, counter enable, the achieved scan rate, CORE_TIMER
        against the host clock, the 32-bit reconstruction, the two clocks'
        agreement on the gate length, dropped samples, and the quiescent rate.
        See docs/TESTING.md.
        """
        self._run_self_test("self-test tier 1", "run_tier1", needs_pwm_pin=False)

    def run_self_test_loopback(self):
        """Tier 2: needs a jumper from the self-test PWM pin to the counter pin. ~5 s.

        Drives FIO0 as an output. Probes for the jumper first and stops without
        changing anything if it is absent. docs/TESTING.md has the pin table.
        """
        self._run_self_test("self-test tier 2", "run_tier2", needs_pwm_pin=True)

    def run_self_test_loopback_full(self):
        """Tier 3: the same jumper, plus the rollover and the width ladders. ~9 min.

        Crosses CORE_TIMER's 107.4 s wrap and measures min_period, min_high and
        min_low, the last of which is the counter re-arm that enters tau. Says
        whether the resulting band actually beats the a-priori one.
        """
        self._run_self_test("self-test tier 3", "run_tier3", needs_pwm_pin=True)

    def _set_counter_pin_to_input(self, counter_dio):
        """Force the counter pin to input before its EF is enabled.

        The command-response driver this replaces did exactly this, through the
        base class, and it worked on this hardware -- so it stays. A pin left as
        an output by some earlier driver would otherwise not see the detector.

        set_digital_IO() masks every other channel with DIO_INHIBIT, so this
        cannot disturb anything else on the device.
        """
        self.set_digital_IO(pins_names_inputs=["DIO%d" % counter_dio],
                            pin_names_high=[], pin_names_low=[])

    def _check_firmware(self):
        """Refuse a firmware too old to stream the timer registers.

        connect() already reads FIRMWARE_VERSION into self.infos, so this costs
        nothing. It matters because the gate depends on CORE_TIMER arriving
        through the scan list, which older firmware cannot do -- and the
        symptom would be wrong counts rather than an error.
        """
        infos = getattr(self, "infos", None) or {}
        version = infos.get("FIRMWARE_VERSION")
        if version is None:
            return None                     # nothing read; do not invent a verdict
        version = float(version)
        if version < FIRMWARE_MIN_STREAM_TIMERS:
            msg = (f"T7 firmware {version:.4f} cannot stream CORE_TIMER or "
                   f"STREAM_DATA_CAPTURE_16; {FIRMWARE_MIN_STREAM_TIMERS:.4f} is the "
                   "minimum and this driver's gate depends on both. Update the "
                   "firmware, or use a command-response driver.")
            raise ValueError(msg)
        if version < FIRMWARE_RECOMMENDED:
            self._notify(
                f"{self.shortname}: T7 firmware {version:.4f} can stream the timer "
                f"registers, but {FIRMWARE_RECOMMENDED:.4f} or newer is recommended."
            )
        return version

    def _notify(self, msg):
        """Tell the user something, whether or not there is a SweepMe! around.

        message_info and message_log write to the application's UI and logbook,
        which do not exist when the driver is driven from a pysweepme script --
        message_log raises FileNotFoundError on the missing temp logbook. The
        self-test is exactly the kind of thing to run from a script, so neither
        is allowed to be fatal.
        """
        for emit in (self.message_info, self.message_log):
            try:
                emit(msg)
                return
            except Exception:  # noqa: BLE001, PERF203 - fall through to stdout
                continue
        print(msg)

    def _counter_is_enabled(self, counter_dio):
        try:
            state = Labjack_T_Series_BaseClass.ljm.eReadName(
                self.handle, "DIO%d_EF_ENABLE" % counter_dio)
        except Exception:  # noqa: BLE001 - an unreadable register is not an enabled one
            return False
        return bool(state)

