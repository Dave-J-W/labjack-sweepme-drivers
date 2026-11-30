""" HTML docu string for the Labjack T7 PMT photon counter."""

# URLS
ljm_url = (r"https://labjack.com/pages/support?doc=/software-driver"
           "/installer-downloads/ljm-software-installers-t4-t7-digit"
           "/#section-header-two-fhnxc")
counter_url = (r"https://support.labjack.com/docs"
               "/13-2-8-high-speed-counter-t-series-datasheet")
stream_url = r"https://support.labjack.com/docs/3-2-stream-mode-t-series-datasheet"
dio_url = r"https://support.labjack.com/docs/13-0-digital-i-o-t-series-datasheet"

ljm_hyperlink = f'<a href="{ljm_url}">LJM software</a>'
counter_hyperlink = f'<a href="{counter_url}">high-speed counter</a>'
stream_hyperlink = f'<a href="{stream_url}">stream mode</a>'
dio_hyperlink = f'<a href="{dio_url}">digital I/O thresholds</a>'

html_driver_descript = f"""
    <h3>Labjack T7 photon counter, hardware-gated</h3>
    <p>Counts PMT pulses on the T7's {counter_hyperlink} (DIO_EF index 7) and defines
    the gate by differencing the free-running counter across a fixed number of
    {stream_hyperlink} scans. The gate is therefore timed by the T7's crystal, not by the
    host: USB and OS scheduling jitter (0.3-1 ms, with long tails) cannot enter the
    measurement. The counter is never reset, so there is no blind window.</p>

    <p>A dead-time correction is applied per gate and its uncertainty is propagated. All
    raw quantities are recorded alongside the corrected ones, so the correction stays
    reversible.</p>

    <p><b>T7 only.</b> Requires the {ljm_hyperlink} and T7 firmware 1.0071 or newer for
    streamable CORE_TIMER; 1.0283 or newer recommended.</p>

    <p>Inputs. <b>Three fields take data;</b> everything under an <i>Advanced</i>
    heading is an override with a default that is correct for this rig as wired,
    and none of them has to be touched.</p>
    <ul>
    <li><b>Channel</b> - selects the detector chain, and with it the counter pin, the dead
    time and the correction model. Exactly one channel counts at a time.
    <ul>
      <li><i>A_H8259</i>: Hamamatsu H8259 counting head on CIO0. tau ~ 67 ns,
      non-paralyzable, useful to ~800 kcps at 1 %.</li>
      <li><i>B_R7154_590A</i>: R7154 + ORTEC 590A on CIO1. tau ~ 1.1 us,
      <b>paralyzable</b>. The dead-time correction is <b>withheld by default</b>
      on this channel: tau is known only to a factor of two, and the paralyzable
      inversion diverges near the turnover, so correcting is worse than reporting
      the raw rate (10 % error at 64 kcps corrected against 115 kcps
      uncorrected). The raw rate is reported, every gate is flagged
      TAU_BAND_PAST_BREAKEVEN, and the expected shortfall appears in the
      loss_expected column. Work below ~10 kcps, where it is under 1 %.</li>
    </ul></li>
    <li><b>Counting time in s</b> - total integration per reported point, and the
    only timing number needed. It is split into a gate length and a number of
    gates automatically: as many gates as it takes to keep each one under the 1 s
    cap, aiming at 20 so the variance diagnostic has something to work with, and
    at least ten scans per gate so the scan quantisation stays negligible. The
    product is exactly the counting time asked for, and the split is recorded in
    the data file. The default 1 s becomes twenty 50 ms gates.
    <br/>Wall clock is about <b>(1 + 1/K) x the counting time</b> for a K-gate
    plan - one priming read per point re-establishes the gate boundary after the
    settling is discarded, and it is paid once per point rather than once per
    gate. That is ~1.05 s for the 1 s default, and 2x only for a single gate.
    <b>initialize()</b> prints the plan and the figure.</li>
    <li><b>Simple mode</b> - on, the counting time governs and the three
    <i>Advanced - gate timing</i> fields are ignored entirely (so a stale value
    left in one of them cannot block a measurement). Off, the gate time and the
    number of gates are taken from those fields verbatim and the counting time is
    ignored.</li>
    </ul>

    <p><i>Advanced - gate timing.</i> Read only when <b>Simple mode</b> is off,
    except the scan rate, which governs in both.</p>
    <ul>
    <li><b>Gate time in s</b> - integration time per gate, capped at 1 s.</li>
    <li><b>Gates to average</b> - gates per reported point. Above 1 this adds
    <b>fano_measured</b> and <b>fano_predicted</b> columns. Dead time makes
    counting sub-Poissonian with Fano factor (1 - m*tau)^2, so agreement is
    reassuring and <i>excess</i> variance flags double counting, afterpulsing or
    a drifting source. The test is one-sided - a deficit means nothing - and it
    will not flag below 10 gates, because the relative error of a variance from K
    samples is sqrt(2/(K-1)), 71 % at K = 5. Do not average five gates and
    conclude the check passed.</li>
    <li><b>Scan rate in Hz</b> - stream scan rate. 1000 Hz is 4 ksamples/s, 4 % of the
    T7's budget, and re-bins to any multiple of 1 ms afterwards. The rate the device
    actually achieves is read back and used. In simple mode this is what bounds
    how finely the counting time can be diced.</li>
    </ul>

    <p><i>Advanced - signal path.</i> Describes channel B's electronics. The
    defaults are the 590A as installed.</p>
    <ul>
    <li><b>Front end</b> - channel B's electronics. Leave as configured for the installed
    590A. The 9302's figures come from its manual; the Stanford SR400 entry is still
    <b>provisional</b> and needs the opt-in below.</li>
    <li><b>Shaping time in us</b> - the shaping switch position, defaulting to the
    shortest. tau is about 2.2x the shaping time, so this is worth matching to the
    front panel - but with the correction withheld on channel B it moves only the
    advisory <b>tau_used_s</b>, <b>loss_expected</b> and <b>m_tau_max</b> columns,
    no reported rate. It regains teeth if <b>Dead-time model</b> is forced to
    <i>type2</i>, where it arms the ambiguity guard and the shortest setting is
    the most permissive. Ignored for front ends without a shaping control, so it
    is inert on channel A and on the 9302.</li>
    <li><b>Pulse width at the T7 in ns</b>, <b>Pulse amplitude at the T7 in V</b> -
    what the counter pin actually sees, when that is not what the front end
    emits: a pulse stretcher, a NIM-&gt;TTL converter, a figure read off a manual
    this driver's table does not have. Leave them as configured to take the front
    end's own. Two fields rather than one because the two fixes are separate - a
    one-shot solves the width, a converter solves the level, and fitting one does
    not imply the other. A raw ORTEC 9302 needs both and is refused until they
    are stated; with a 100 ns stretcher fitted, tau becomes 137 ns and type I by
    construction.</li>
    <li><b>Dead-time model</b> - leave as configured to take the channel's own
    model, which on channel B means the correction is withheld. Setting
    <i>type2</i> explicitly overrides that, and the gate stays flagged so the
    data records that it was corrected outside break-even.</li>
    <li><b>Allow provisional tau</b> - required to select a front end whose dead time is
    unconfirmed, which today means only the SR400. Every gate is then flagged, so the
    data stays identifiable.</li>
    </ul>

    <p>Action: <b>verify_deadtime_branch</b></p>
    <p>A paralyzable dead time makes the measured rate peak at 1/(e*tau) and then
    <i>fall</i>, so past the peak one measured rate maps to two true rates and the driver
    would report the lower one while the light got brighter. No amount of inspecting the
    count stream resolves that. This action measures, asks you to reduce the flux by a
    known factor, measures again, and reports which branch you are on: rate fell means the
    principal branch, rate rose means SATURATED, barely moved means too close to the
    turnover. Two gates and one attenuator move. It declines on a type I channel, which
    is monotonic and has no branch to resolve.</p>
    <ul>
    </ul>

    <p><i>Advanced - loopback self-test.</i> Inputs to the two loopback actions
    below; they have no effect on a measurement. The defaults are the ones to
    start with.</p>
    <ul>
    <li><b>Self-test PWM pin</b> - which output drives the test signal. FIO0 is on the
    screw terminals and is the easiest jumper to the DB15 counter pins. Only FIO0 and
    FIO2-FIO5 can do PWM Out on a T7. <b>This pin is driven as an output</b> by tiers 2
    and 3, so do not point it at anything that matters.</li>
    <li><b>Self-test cable</b> - short_jumper or production. Recorded in the result file
    so a dead time measured on a jumper can never be applied to a different
    installation.</li>
    <li><b>Self-test rollover in s</b> - duration of the tier-3 rollover test. Must
    exceed 107.4 s to cross the CORE_TIMER wrap at all; below that the report says the
    modular-difference path was not exercised rather than claiming a pass.</li>
    </ul>

    <p><b>Three self-test tiers, one action each.</b> They are split by what has to be
    cabled, cheapest first. Each writes a full report to the TEMP folder and reports a
    pass count; each refuses rather than raising, and restores the safe state - all three
    clocks disabled, no counter enabled - on the way out.</p>

    <p>One action per tier rather than one action and a scope dropdown, because an action
    takes no arguments and a message box cannot return an answer: <b>clicking the tier is
    the consent.</b> Tiers 2 and 3 drive an output pin and want the PMT off the counter
    terminal, which should not happen because a dropdown was left on last week's
    setting.</p>

    <p><b>To run a tier, tick it under <i>End-of-run self-tests</i></b>, make its
    cabling, and start a short sequence - one point is enough. Each ticked tier runs
    once after the run's last point, on the run's own connection, and ends with its
    pass-count message. Stop skips them. <b>Untick it afterwards</b>: the checkboxes
    are saved with the sequence, and tiers 2 and 3 drive the PWM pin. On SweepMe!
    1.5.7.9 an action button clicked outside a run may have no open connection and
    refuse; the buttons below are kept for versions where it does.</p>

    <p>Action: <b>run_self_test</b> - tier 1, seconds, <b>no cabling change</b></p>
    <p>The one to run first, and the only one that is safe to run on a rig you have not
    re-cabled: it <b>never touches an output pin</b>, because FIO0 may be driving
    apparatus. It can still do a real known-answer test, because the T7 carries its own
    reference - CORE_TIMER is a 40 MHz ramp arriving through the scan list, so the
    timebase, the 32-bit reconstruction and the gate arithmetic are all checkable with
    <b>no signal present at all</b>.</p>
    <p>Covers: firmware against the 1.0071 streaming minimum; whatever was already
    enabled on entry (Clock0 is enabled by T7 factory default and blocks <i>both</i>
    CIO0 and CIO1, which is the classic reason this rig counts zero with no error);
    the clock preamble's read-back; counter enable; requested against achieved scan
    rate; CORE_TIMER against the host clock; STREAM_DATA_CAPTURE_16 placement via the
    timer ramp; the scan clock and CORE_TIMER agreeing on the gate length to better
    than 1e-4; dropped samples over a sustained read; the quiescent count rate; and the
    counting-time plan recomputed against the rate the device actually achieved.</p>

    <p>Action: <b>run_self_test_loopback</b> - tier 2, ~5 s, <b>needs one jumper</b></p>
    <p>Jumper the selected PWM pin to the active channel's counter pin and the T7 becomes
    its own signal generator. Source and gate then share the same 80 MHz crystal, so the
    expected count is an exact integer and any discrepancy is the acquisition chain
    losing or duplicating edges rather than noise. Only a pulse train can prove the
    counter registers real edges, which is the one thing tier 1 cannot reach.</p>
    <p><b>It probes for the jumper rather than asking.</b> It measures with the PWM off,
    then on: the difference is the jumper. Comparing the two rather than looking for
    "any counts" is what lets it tell a PMT left on the terminal apart from the loopback
    - a detector produces plenty of counts, and a naive probe would report a cable that
    is not there. If the jumper is missing it names both pins and stops without changing
    anything else.</p>
    <p>The gate is pinned to 0.1 s for both loopback tiers, whatever the measurement is
    set to, so the expected counts are always the documented ones: 10 000 for the
    plumbing test. If plumbing returns about zero counts the pin is wrong or a clock is
    conflicting; about half or double means the 32-bit recombination is wrong; more than
    expected means ringing on the jumper, which is worth fixing because it mimics
    negative dead time. The tolerance is two-sided for that reason.</p>

    <p>Action: <b>run_self_test_loopback_full</b> - tier 3, ~9 min, <b>same jumper</b></p>
    <p>Tier 2 plus the two things that take time: a run past CORE_TIMER's 107.4 s wrap,
    so the modular difference is exercised for real rather than reasoned about; and the
    period, high-time and low-time ladders, which measure min_period, min_high and
    min_low. The last of those is the counter re-arm interval, and it is the term that
    actually enters tau.</p>
    <p>The report says whether the result is <b>worth adopting</b>, which is not obvious.
    The recommended tau band keeps the 25 ns synchroniser floor as its lower bound, so
    the band only narrows if min_low lands near that floor: about 25 ns gives +/-13 ns
    and is the real win, 50 ns gives +/-25 ns and barely beats the a-priori +/-32 ns, and
    past roughly 90 ns <b>calibrating is worse than not</b> and the report says so. The
    loopback drives an FIO output (~550 ohm) into a CIO input (~180 ohm), about 3x slower
    than a real 50 ohm driver, so a 50 ns min_low is plausible from the cable alone.
    Shorten the jumper and run again. Any min_high or min_low is a conservative
    <b>upper bound</b>, not the dead time.</p>
    <p>Both loopback tiers also write <i>loopback_selftest_&lt;channel&gt;.json</i> next
    to the driver, which is the machine-readable artifact; the cable field gates whether
    it may ever seed tau for a different installation.</p>
    <p><b>Offline maintenance only.</b> Tiers 2 and 3 need a DIO_EF clock, and that clock
    blocks one of the counters. All three tiers refuse without an open connection or
    while a measurement is configured. Disconnect the PMT from the counter terminal
    before the loopback tiers, and reconnect it afterwards.</p>

    <p>Outputs, per gate:</p>
    <ul>
    <li><b>counts_raw</b>, <b>dt_s</b>, <b>rate_measured</b> - the measurement, uncorrected.
    dt_s comes from the scan clock; CORE_TIMER independently checks it.</li>
    <li><b>tau_used_s</b>, <b>correction_factor</b>, <b>rate_corrected</b> - the correction
    and what it was made with.</li>
    <li><b>sigma_stat</b> - counting statistics, n/sqrt(N_raw). Dead time makes the raw
    counts sub-Poissonian in a way that cancels the correction's variance inflation, so
    the raw count is the right denominator.</li>
    <li><b>loss_expected</b> - the fraction by which the RAW measured rate is
    expected to be low. Advisory, reported whether or not the correction was
    applied, and unlike the correction it cannot blow up.</li>
    <li><b>counter_abs</b>, <b>core_timer_abs</b> - the absolute cumulative values
    at the gate's closing scan. Differences alone cannot tell a 32-bit wrap from a
    gap in the stream; these can, offline, and they allow re-binning.</li>
    <li><b>m_tau_max</b> - how close the gate sits to the paralyzable cliff; 1/e
    (0.368) is the turnover.</li>
    <li><b>sigma_sys</b> - the dead-time uncertainty, from the exact tau bounds. This is a
    <b>scale error, fully correlated along a sweep</b>: report it separately and do not
    add it in quadrature when averaging gates, because it does not average down.</li>
    <li><b>flags</b> - bitfield. 1 loss&gt;5%, 2 loss&gt;20%, 4 tau inconsistent,
    8 ambiguous, 16 above rate cap, 32 provisional tau, 64 saturated, 128 timing fault,
    256 dropped samples, 512 device backlog, 1024 front end incompatible,
    2048 front end has its own counter, 4096 near turnover, 8192 response not
    modelled, 16384 baseline restorer degraded, 65536 tau band past
    break-even.</li>
    </ul>

    <p>Two things bite in hardware, and neither is correctable in software:</p>
    <ul>
    <li><b>Channel A's termination: 560 ohm, not 50 ohm.</b> The H8259 delivers +2.0 V
    into 50 ohm, i.e. 4.0 V open-circuit from a ~50 ohm source. Through 560 ohm that is
    3.67 V at the pin, comfortably over the ~2.1 V threshold. A 50 ohm terminator would
    give exactly 2.0 V - just <i>under</i> threshold - and the resulting loss is
    amplitude-dependent, which no dead-time model describes. See {dio_hyperlink}.</li>
    <li><b>Channel B turns over.</b> A paralyzable dead time makes the measured rate peak
    at 1/(e*tau) and then fall, so one measured rate maps to two true rates. The driver
    refuses to report a corrected rate past that point rather than reporting the lower
    one. If measured rate drops while the excitation rises, the channel is saturated.</li>
    </ul>
    <p>&nbsp;</p>
    """
