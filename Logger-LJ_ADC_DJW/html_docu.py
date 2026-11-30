""" HTML docu string for labjack ADC"""

# URLS
ljm_url = (r"https://labjack.com/pages/support?doc=/software-driver"
           "/installer-downloads/ljm-software-installers-t4-t7-digit"
           "/#section-header-two-fhnxc")
pins_dio_url = (r"https://labjack.com/pages/support?doc=/datasheets/t-series-datasheet/130-"
                "digital-io-t-series-datasheet/")
hardware_url = (r"https://labjack.com/pages/support?doc=/datasheets"
                "/t-series-datasheet/40-hardware-overview-t-series-datasheet/")
url_ef = (r"https://labjack.com/pages/support?doc=/datasheets"
          "/t-series-datasheet/141-ain-extended-features-t-series-datasheet/")
errors_url = (
    r"https://labjack.com/pages/support/software/?doc=/software-driver/ljm-users-guide/error-codes/"
)

# HTML hyper links
ljm_hyperlink = f'<a href="{ljm_url}">LJM software</a>'
pin_names_hyperlink = f'<a href="{pins_dio_url}">docu table 13</a>'
hardware_hyperlink = f'<a href="{hardware_url}">pin functions</a'
error_hyperlink = f'<a href="{errors_url}">error codes</a>'

# HTML Driver text
html_driver_descript = f"""
    <h3>Driver to read Labjack T4/T7's AIN and DIO pin inputs</h3>
    <p>The driver supports basic DIO read, basic AIN read and AIN extended functions (EF).<br>
    Instrument connections are based on serial numbers (use find ports).<br>
    EF settings will apply to all pins in the read list. To measure 2 different EFs from the same
    Labjack device make a second logger instance in the sequencer with the same SN but different read names
    and functions.</p>
    <p>Requirements:</p>
    <ul>
    <li>Please install the {ljm_hyperlink} (before first run)</li>
    </ul>
    <p>Features/Inputs:</p>
    <ul>
    <li>Analog read pin names: pin names to read eg 'AIN0, AIN2'</li>
    <li>Digitial read pin names: pin names to read eg 'DIO12, FIO2'<br></li>
    <li>Extended AIN mode: applies an EF mode to all selected AIN read pins.
     Config via Kippling or config string.</li>
    <li>EF config string: a string to be parsed to a dictionary with EF config options.
     See <a href="{url_ef}">AIN EF modes</a>
       examples are within quotes. Please do not copy the quotes.
       EXAMPLE 1: 'A: 100, B:3, C: , D:, E:, F:, G:'
       EXAMPLE 2: 'A: 100, B:4' </li>
    <li>Note invalid EF parameters will lead to errors during measure's
     readnames(). See  {error_hyperlink}</li>
    <li>Thermocouple modes are only available for the Labjack T7 series.</li>
    <li>The EF config string applies to all selected analog pins.<br></li>
    <li>T4 flex pins can also be set to analog in</li>
    <li>Pin name and functions can be found at {pin_names_hyperlink} and {hardware_hyperlink}
    </ul>

    <p><b>Two hardware self-test tiers, one action each</b>, split by what has to
    be cabled. Each writes a full report to the TEMP folder and reports a pass
    count; each refuses rather than raising, and each restores every AIN range,
    resolution and settling value it touched. Those <i>are</i> user
    configuration - they persist in the device, so a measurement that followed
    would otherwise inherit whatever the test left behind.</p>

    <p>One action per tier rather than a dropdown, because an action takes no
    arguments and a message box cannot return an answer: <b>clicking the tier is
    the consent.</b> Tier 2 drives DAC0, which should not happen because a
    setting was left somewhere.</p>

    <p><b>To run a tier, tick it under <i>End-of-run self-tests</i></b>, make its
    cabling, and start a short sequence - one point is enough. Each ticked tier runs
    once after the run's last point, on the run's own connection, and ends with its
    pass-count message. Stop skips them. <b>Untick tier 2 afterwards</b>: the
    checkboxes are saved with the sequence, and tier 2 drives DAC0. On SweepMe!
    1.5.7.9 an action button clicked outside a run may have no open connection and
    refuse; the buttons are kept for versions where it does.</p>

    <p>Action: <b>run_self_test</b> - tier 1, seconds, <b>no cabling, drives
    nothing</b></p>
    <p>Run this first. It touches no DAC and changes no pin direction, so it is
    safe on a rig you have not re-cabled. On a <b>T7</b> it is still a real
    known-answer test, because the device carries its own references internally:
    <b>AIN15 is connected to GND</b> and <b>AIN14 is the die temperature
    sensor</b>, neither brought out to a terminal. So a grounded channel reading
    ~0 V and a plausible die temperature are both checkable with nothing plugged
    in.</p>
    <p>The section with real physical content is the <b>resolution index against
    measured noise</b>: repeated reads of the internally grounded channel measure
    the ADC's own noise, so a higher index should be measurably quieter <i>and</i>
    measurably slower. If it is neither, the index is being accepted but not
    acted on - which no single reading would ever reveal.</p>
    <p>Also: identity and firmware; every range and resolution register written
    then <b>read back</b> (the device substitutes the nearest supported value
    rather than refusing, so a range that did not take is invisible otherwise,
    and it scales every reading on that channel); the configured channels, with
    railed or suspiciously identical ones called out; and DIO states read from
    the DIO_DIRECTION and DIO_STATE bitfields rather than pin by pin, because
    reading a pin through the base class <i>switches it to input</i> and would
    stop whatever it was driving. On a T4 the internal-reference sections are
    skipped rather than failed.</p>

    <p>Action: <b>run_self_test_loopback</b> - tier 2, seconds, <b>needs a jumper
    DAC0 to AIN0</b></p>
    <p><b>This drives DAC0</b> (and DAC1 if the optional second jumper, DAC1 to
    AIN1, is fitted). Disconnect anything else on them first. It probes for the
    jumper rather than asking - stepping the DAC and watching the input follow -
    and stops without changing anything if the input does not respond. Stepping
    it is the point: a floating input can sit at any voltage, including one that
    looks like a correct reading, so only a <i>change</i> proves the cable.</p>
    <p>Covers a voltage ladder with a straight-line fit for gain and offset, and
    the same voltage read on two ranges - which is the check that the range
    register does anything, since a range accepted but not applied looks sane on
    the widest range and is wrong by the range ratio on any other. With the
    optional second jumper it also drives the two channels to opposite ends and
    swaps them, which catches a crossed pair where two independent readings
    would not.</p>
    <p><b>Read tier 2's numbers as the DAC's, not the ADC's.</b> The DAC is the
    weaker half of the loop: 12-bit over 0-5 V with percent-level absolute
    accuracy, where the ADC resolves far finer. A gain error of a percent is
    normal and is the DAC's; a gain of 0.5 or 2.0 would be a range or reference
    fault, which is what the bounds are set to catch. And because both halves are
    the same device sharing one reference, a reference error cancels here and is
    invisible - absolute accuracy needs an external calibrator.</p>
    <p>&nbsp;</p>
    """