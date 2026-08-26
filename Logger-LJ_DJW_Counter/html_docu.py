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

    <p>Inputs:</p>
    <ul>
    <li><b>Channel</b> - selects the detector chain, and with it the counter pin, the dead
    time and the correction model. Exactly one channel counts at a time.
    <ul>
      <li><i>A_H8259</i>: Hamamatsu H8259 counting head on CIO0. tau ~ 67 ns,
      non-paralyzable, useful to ~800 kcps at 1 %.</li>
      <li><i>B_R7154_590A</i>: R7154 + ORTEC 590A on CIO1. tau ~ 1.1 us,
      <b>paralyzable</b>, useful to ~14 kcps at 1 %.</li>
    </ul></li>
    <li><b>Gate time in s</b> - integration time per point. Each measurement spans about
    twice this: one gate is discarded so that the measured gate lies wholly inside the
    settled dwell.</li>
    <li><b>Scan rate in Hz</b> - stream scan rate. 1000 Hz is 4 ksamples/s, 4 % of the
    T7's budget, and re-bins to any multiple of 1 ms afterwards. The rate the device
    actually achieves is read back and used.</li>
    <li><b>Dead-time model</b> - leave as configured to take the channel's own model.
    Set <i>none</i> to record uncorrected rates for diagnostics.</li>
    <li><b>Front end</b> - channel B's electronics. Leave as configured for the installed
    590A. The ORTEC 9302 and Stanford SR400 entries carry <b>provisional</b> dead times
    that have not been confirmed against their datasheets.</li>
    <li><b>590A shaping in us</b> - the shaping switch position. <b>This must match the
    hardware:</b> tau is about 2.2x the shaping time, so a wrong setting scales every
    corrected rate on channel B. Ignored for front ends without a shaping control.</li>
    <li><b>Allow provisional tau</b> - required to select a front end whose dead time is
    unconfirmed. Every gate is then flagged, so the data stays identifiable.</li>
    </ul>

    <p>Outputs, per gate:</p>
    <ul>
    <li><b>counts_raw</b>, <b>dt_s</b>, <b>rate_measured</b> - the measurement, uncorrected.
    dt_s is measured from CORE_TIMER, not assumed.</li>
    <li><b>tau_used_s</b>, <b>correction_factor</b>, <b>rate_corrected</b> - the correction
    and what it was made with.</li>
    <li><b>sigma_stat</b> - counting statistics, n/sqrt(N_raw). Dead time makes the raw
    counts sub-Poissonian in a way that cancels the correction's variance inflation, so
    the raw count is the right denominator.</li>
    <li><b>sigma_sys</b> - the dead-time uncertainty, from the exact tau bounds. This is a
    <b>scale error, fully correlated along a sweep</b>: report it separately and do not
    add it in quadrature when averaging gates, because it does not average down.</li>
    <li><b>flags</b> - bitfield. 1 loss&gt;5%, 2 loss&gt;20%, 4 tau inconsistent,
    8 ambiguous, 16 above rate cap, 32 provisional tau, 64 saturated, 128 timing fault,
    256 dropped samples, 512 device backlog, 1024 front end incompatible,
    2048 front end has its own counter.</li>
    </ul>

    <p>Two things bite in hardware, and neither is correctable in software:</p>
    <ul>
    <li><b>Do not 50-ohm-terminate channel A at the T7.</b> The H8259 delivers +2.0 V into
    50 ohm against a ~2.1 V threshold, so a terminated pulse sits at or below threshold.
    Left open, the far end sees ~4 V, within the T7's 5 V tolerance. See
    {dio_hyperlink}.</li>
    <li><b>Channel B turns over.</b> A paralyzable dead time makes the measured rate peak
    at 1/(e*tau) and then fall, so one measured rate maps to two true rates. The driver
    refuses to report a corrected rate past that point rather than reporting the lower
    one. If measured rate drops while the excitation rises, the channel is saturated.</li>
    </ul>
    <p>&nbsp;</p>
    """
