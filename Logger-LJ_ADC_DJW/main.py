# This Device Class is published under the terms of the MIT License.
# Required Third Party Libraries, which are included in the Device Class
# package for convenience purposes, may have a different license. You can
# find those in the corresponding folders or contact the maintainer.
#
# MIT License
#
# Copyright (c) 2023 SweepMe! GmbH (sweep-me.net)
#Based on 2023-11-01 driver from SweepMe folks.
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

# The tiered hardware self-test. Loaded the same driver-qualified way, but
# separately guarded: it is a convenience for the bench, not part of measuring,
# so a syntax error or a missing file there must cost the user two buttons
# rather than the whole driver.
try:
    selftest = load_source(driver_name + ".selftest", main_path + os.sep + "selftest.py")
    selftest_error = ""
except Exception as _exc:  # noqa: BLE001 - the driver must load without it
    selftest = None
    selftest_error = str(_exc)

import numpy as np


class Device(Labjack_T_Series_BaseClass.LabjackBaseClass):
    """The class that will be used by the logger module to control the instrument.
        Only semantic functions are called by SweepMe!"""

    description = html_docu.html_driver_descript

    # Buttons SweepMe! renders for this driver, cheapest first.
    #
    # One self-test action per tier, split by what has to be cabled: tier 1 needs
    # nothing and drives nothing, tier 2 drives DAC0 and needs a jumper to AIN0.
    # Clicking the tier is the consent -- an action takes no arguments, so there
    # is no other way to obtain it.
    #
    # The same two tiers are also GUI checkboxes, run in deinitialize() at the
    # end of a run (END_OF_RUN_TESTS). That is the primary route: on SweepMe!
    # 1.5.7.9 an action clicked outside a run had no open port in the SR400
    # driver, and the buttons are kept for versions that do hand one over.
    actions = ["run_self_test", "run_self_test_loopback"]

    # The end-of-run self-tests, in the order they run: (GUI label, tier name,
    # selftest runner, drives a DAC). Tier 1 first: it needs no cabling and
    # drives nothing.
    END_OF_RUN_TESTS = (
        ("Self-test tier 1 (no cabling)", "self-test tier 1", "run_tier1", False),
        ("Self-test tier 2 (DAC0 to AIN0 jumper)", "self-test tier 2", "run_tier2", True),
    )

    def __init__(self):
        super().__init__()

        self.shortname = "Labjack Tx ADC"  # short name will be shown in the sequencer
        self.variables = []
        self.units = []
        self.plottype = []
        self.savetype = []
        self.parameters = {}
        self.output_highs = []
        self.output_lows = []
        self.results = np.array([])

    def set_GUIparameter(self):

        gui_parameter = {
            "Digital": None, #heading
            "Digital read pins": "EIO0, FIO4",
            "": None, #space
            "Analog": None, #heading
            "Analog read pins": "AIN1, AIN2",
            "Extended AIN mode": list(Labjack_T_Series_BaseClass.ljm_constants.ADC_EF_FUNCTIONS.keys()),
            "EF config string": "",
            " ": None,  # space
            "End-of-run self-tests - run once after the last point": None,  # heading
            **{label: False for label, _, _, _ in self.END_OF_RUN_TESTS},
        }

        # "Prevent overwrite of Output by read/analogue"
        return gui_parameter

    def get_GUIparameter(self, parameter):
        """ parse and store GUI options"""

        port_string = parameter["Port"]  # "TX:SN"
        try:
            serial_number = int(port_string.split(":SN")[-1])
        except ValueError:
            serial_number = None
        self.parameters["serial number"] = serial_number
        self.user_params = parameter  # stash
        self.parse_GUIparameter()

    def parse_GUIparameter(self):
        """parse params"""

        parameter = self.user_params
        t_series_model = parameter["Port"].split(":SN")[0]

        # pins
        pins_analog_in: str = parameter["Analog read pins"]
        pins_digital_in: str = parameter["Digital read pins"]
        self.analog_in = pins_analog_in.replace(" ", "").split(",")
        self.digital_in = pins_digital_in.replace(" ", "").split(",")
        if self.digital_in == [""]:
            self.digital_in = []
        if self.analog_in == [""]:
            self.analog_in = []

        # EF mode
        self.end_of_run_tests = [
            entry for entry in self.END_OF_RUN_TESTS if bool(parameter.get(entry[0], False))
        ]

        self.ef_mode: str = parameter["Extended AIN mode"]
        self.adc_ef_mode = Labjack_T_Series_BaseClass.ljm_constants.ADC_EF_FUNCTIONS[self.ef_mode]

        # validation
        if self.ef_mode.startswith("Thermocouple type") and not t_series_model.find("T7") >= 0:
            msg = "Thermocouple measurements are only available with T7 models"
            raise ValueError(msg)

        # apply EF settings to returns
        variables, units = self.adc_ef_mode.return_names, self.adc_ef_mode.units
        AIN_variables = [ch_name + " " + var for ch_name in self.analog_in for var in variables]
        self.variables = AIN_variables + self.digital_in
        AIN_units = [unit for unit in units for ch_name in self.analog_in]
        self.units = AIN_units + [""] * len(self.digital_in)

        # Parse EF CONFIG
        if self.adc_ef_mode.index != 0:
            ef_config_string: str = parameter["EF config string"]
            ef_config_list = ef_config_string.replace(" ", "").split(",")
            try:
                self.ef_config = dict([tuple(x.split(":")) for x in ef_config_list])
            except ValueError as exc:
                if str(exc).startswith("dictionary update sequence element #0") and len(
                        ef_config_list) == 1:
                    self.ef_config = {}
                else:
                    raise exc

            allowed = ["A", 'B', 'C', 'D', 'E', 'F', 'G']
            keys = list(self.ef_config.keys())
            
            if any(key not in allowed for key in keys):
                msg = f"EF config keys must be in {allowed}"
                raise ValueError(msg)
            values = [float(x) if x else None for x in self.ef_config.values()]
            self.ef_config = dict(zip(keys, values))
        else:
            self.ef_config = {}

        # temperature units
        if self.ef_mode.startswith("Therm") or self.ef_mode.startswith("RTD"):
            if "A" in self.ef_config:
                temp_units = {0.0: "K", 1.0: "°C", 2.0: "°F"}
                temp_unit = temp_units[self.ef_config["A"]]
                self.units = [unit if unit != "K" else temp_unit for unit in self.units]
            else:
                self.ef_config.update({"A": 0})

    def initialize(self):

        # check no conflicts between DIG and Analog (relevant for T4 flex pins)
        # (NB pins can have two names)
        digital_pin_names_to_numbers = Labjack_T_Series_BaseClass.ljm_constants.DIO_PINS[self.dev_type]
        pin_names = self.analog_in + self.digital_in
        pin_numbers = [
            digital_pin_names_to_numbers[pin] for pin in pin_names if pin in digital_pin_names_to_numbers
        ]
        non_unique = set([x for x in pin_numbers if pin_numbers.count(x) > 1])
        if non_unique:
            pin_names = [
                f"pin {k} (index {v})" for k, v in digital_pin_names_to_numbers.items()
                if v in non_unique
            ]
            msg = f"Following pins set to both digital and analog: {pin_names}"
            raise ValueError(msg)

    def configure(self):

        # for the T4 some pins are multi role. Need to be set to Analog
        if self.dev_type == "T4":
            flex_pin_names = Labjack_T_Series_BaseClass.ljm_constants.FLEX_PINS_T4
            flex_analog = [pin_name for pin_name in self.analog_in if pin_name in flex_pin_names]
            flex_digital = [pin_name for pin_name in self.digital_in if pin_name in flex_pin_names]
            if flex_analog:
                self.set_flex_pins_to_analog(flex_analog, set_digital=False)
            if flex_digital:
                self.set_flex_pins_to_analog(flex_digital, set_digital=True)

        self.set_digital_IO(pins_names_inputs=self.digital_in, pin_names_high=[], pin_names_low=[])

        if self.analog_in:
            self.set_adc_extended_function(self.analog_in, self.adc_ef_mode.index)

        # for standard functions skip advanced config
        if self.adc_ef_mode.index == 0:
            return

        config_commands, values = [], []
        for key, item in self.ef_config.items():
            if not item:
                continue
            for ch_name in self.analog_in:
                config_commands += [f"{ch_name}_EF_CONFIG_{key}"]
                values += [float(item)]
            self.write_names(commands=config_commands, values=values)

    def measure(self):

        if self.adc_ef_mode.index == 0:
            self.results = self.read_pins(pin_names=self.analog_in + self.digital_in,
                                          auto_switch_to_input=True)
        else:
            abc = self.adc_ef_mode.read_channels  # eg ["A","B"]
            retrieve_commands = [
                f"{ch_name}_EF_READ_{letter}" for ch_name in self.analog_in for letter in abc
            ]

            if retrieve_commands:
                analog_results = self.read_names(names_list=retrieve_commands)
            else:
                analog_results = np.array([])
            digital_results = self.read_pins(pin_names=self.digital_in, auto_switch_to_input=True)
            if any(digital_results):
                digital_results = np.array([int(x) for x in digital_results])
            self.results = np.hstack([analog_results, digital_results])

    def call(self) -> list:
        """
        """
        return list(self.results)

    def deinitialize(self):
        """Run the end-of-run self-tests ticked in the GUI, on the run's open handle."""
        self._run_end_of_run_tests()

    # -- hardware self-test actions --

    def _run_end_of_run_tests(self):
        """Run the tiers ticked in the GUI, after the run's last point, on its handle.

        This is the durable route to the self-tests, adopted from the SR400
        driver. There, on SweepMe! 1.5.7.9 (measured 2026-11-10), an action
        clicked outside a run ran on a driver instance with no open port, so it
        could not reach the instrument. These actions would meet the same thing
        as a refusal for "no open connection" -- inferred, not yet seen on this
        driver. At the end of a run connect() has opened the handle and set
        dev_type, which is what _refuse_if_busy() needs.

        Ticking a tier is the consent to it, as clicking its action was. A
        stopped run skips them: stop means stop. Both tiers save and restore
        every AIN setting they touch, so the run's own configuration is what the
        device is left with.
        """
        selected = getattr(self, "end_of_run_tests", [])
        if not selected or self.is_run_stopped():
            return
        for _label, tier, runner_name, needs_dac in selected:
            if self.is_run_stopped():
                return
            self._run_self_test(tier, runner_name, needs_dac)

    def _ljm(self):
        """The LJM module the driver is actually using.

        Reached through the base class at call time, not captured at import, so
        the suite's fake injection (base.ljm = FakeLJM()) reaches selftest.py too.
        """
        return Labjack_T_Series_BaseClass.ljm

    def _run_self_test(self, tier, runner_name, needs_dac):
        """Shared body for the self-test actions and end-of-run tests: refuse, run, report.

        Thin on purpose. Everything substantive lives in selftest.py, so that a
        syntax error or a missing file there costs the user two buttons rather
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

            refusal = selftest._refuse_if_busy(self, needs_dac=needs_dac)
            if refusal:
                self.message_box(f"{self.shortname} {tier}: {refusal}.")
                return

            report, path = getattr(selftest, runner_name)(self)

            summary = (f"{self.shortname} {tier}: "
                       f"{report.passed}/{report.checks} checks passed.")
            if report.aborted:
                summary += ("\n\nSTOPPED EARLY -- nothing below the failure point ran, "
                            "and every setting was restored.")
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
                f"AIN ranges and resolutions may be left as the test set them -- run "
                f"one measurement point, which rewrites them from the GUI, before "
                f"relying on the device.")

    def run_self_test(self):
        """Tier 1: no cabling change, and nothing is driven. Seconds.

        On a T7 this is a real known-answer test with nothing plugged in, because
        AIN15 is internally grounded and AIN14 is the die temperature sensor:
        offset, plausibility of the reference, and whether the resolution index
        actually buys noise. Also reads back every range and resolution register,
        reports the configured channels, and shows DIO states without changing
        any pin direction. See docs/TESTING.md.
        """
        self._run_self_test("self-test tier 1", "run_tier1", needs_dac=False)

    def run_self_test_loopback(self):
        """Tier 2: needs a jumper from DAC0 to AIN0. Seconds.

        **Drives DAC0** (and DAC1 if the optional second jumper is fitted), so
        disconnect anything else on them first. Probes for the jumper and stops
        without changing anything if it is absent. Gain, offset, linearity and
        range agreement -- bounded by the DAC's accuracy, not the ADC's.
        """
        self._run_self_test("self-test tier 2", "run_tier2", needs_dac=True)
