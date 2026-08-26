"""Per-channel dead-time and pin parameters, as this rig is actually wired.

The two PMT chains differ by a factor of 16 in dead time, ~60 in usable rate,
and by *model type*. They must not share one set of correction parameters, which
is the whole reason this table is data rather than constants scattered through
the driver.

Exactly one channel is active at a time. That is what makes the CIO0/CIO1 wiring
workable despite the clock conflicts: those only bite when you need two counters
and a clock at once.

Source: docs/CLAUDE_CODE_CHANNELS.md (Communique 4), which governs tau, model,
pins and limits over the earlier documents. See docs/README.md for what it
supersedes.
"""

import math

# The mandatory clock preamble -- disable Clock0/1/2 before enabling any counter,
# because Clock0's factory default is enabled and it blocks both CIO0 and CIO1 --
# lives in t7_stream.CLOCK_PREAMBLE. Communique 4 lists it beside this table, but
# it is global acquisition setup rather than per-channel data, and keeping the two
# modules mutually independent avoids a bare-name sibling import.

# --- channels ---------------------------------------------------------------

CHANNELS = {
    "A_H8259": {
        "label": "H8259 photon counting head",
        "counter_dio": 16,              # CIO0
        "loopback_clock": 2,            # CIO0 is blocked by Clock0 and Clock1
        "deadtime_model": "type1",
        "tau_nom_s": 67e-9,
        "tau_min_s": 55e-9,
        "tau_max_s": 80e-9,
        "max_rate_cps": 1.0e6,
        "warn_loss": 0.05,
        "max_loss": 0.20,
        # tau is the module's 30 ns pulse plus the T7's 25-50 ns re-arm. Series
        # dead times: the longer stage dominates and the shorter contributes
        # nothing, so the module's own 35 ns paralyzable pulse-pair resolution is
        # subsumed entirely -- which is why this channel is type I even though
        # the module alone would be type II.
        # As built: 560 ohm at the T7 end, reported working. The module is +2.0 V
        # into 50 ohm, i.e. 4.0 V open-circuit from a ~50 ohm source, so 560 ohm
        # puts 3.67 V at the pin -- 1.75x the ~2.1 V threshold. A 50 ohm
        # terminator would give exactly 2.0 V, just *under* threshold, which is
        # the configuration Communique 4 warns against. 560 ohm keeps most of the
        # amplitude while damping the line better than leaving it open.
        "termination_ohm": 560,
        "notes": (
            "tau dominated by the T7 re-arm, not the module. Module PPR 35 ns "
            "(paralyzable) is subsumed. Terminated with 560 ohm at the T7, giving "
            "3.67 V at the pin against a ~2.1 V threshold. Do NOT use 50 ohm: "
            "that gives exactly 2.0 V, below threshold."
        ),
    },
    "B_R7154_590A": {
        "label": "R7154 + ORTEC 590A TSCA",
        "counter_dio": 17,              # CIO1
        "loopback_clock": 1,            # CIO1 is blocked by Clock0 and Clock2
        "deadtime_model": "type2",
        "tau_nom_s": 1.1e-6,
        "tau_min_s": 0.8e-6,
        "tau_max_s": 2.2e-6,
        "max_rate_cps": 1.0e5,          # well below the 334 kcps turnover
        "warn_loss": 0.05,
        "max_loss": 0.20,
        "requires": {"590A_shaping_us": 0.5, "590A_mode": "integral"},
        "notes": (
            "tau is amplifier pile-up: paralyzable, and it turns over at "
            "1/(e*tau). The SCA's 500 ns output and the T7 contribute nothing. "
            "Scale tau with the shaping switch."
        ),
    },
}

DEFAULT_CHANNEL = "A_H8259"

# --- swappable front ends ---------------------------------------------------

# Channel B's electronics are expected to change: 590A now, an ORTEC 9302
# amplifier-discriminator later, a Stanford SR400 after that. Each has its own
# dead time, its own output level, and -- in the SR400's case -- its own counter,
# so a swap is not just a different tau.
#
# provenance is load-bearing. Only the 590A and H8259 numbers come from the
# documents; the other two are reasoned placeholders and are marked so. Resolving
# a provisional front end requires asking for it explicitly, and every gate
# measured through one is flagged, so data taken on an unconfirmed tau is
# self-identifying rather than quietly indistinguishable.

# T7 logic-high threshold is ~2.1 V typical on 3.3 V logic, 5 V tolerant.
T7_INPUT_HIGH_THRESHOLD_V = 2.1
T7_INPUT_TOLERANCE_V = 5.0

# The T7's own re-arm interval before it will register another edge. Unpublished;
# this is the estimate from Communique 2's budget and the loopback test exists to
# replace it with a measurement.
T7_REARM_MIN_S = 25e-9
T7_REARM_NOM_S = 37e-9
T7_REARM_MAX_S = 50e-9

FRONTENDS = {
    "ORTEC_590A": {
        "label": "ORTEC 590A amplifier + timing SCA",
        "provenance": "datasheet",
        # tau is the amplifier's pile-up window: peaking time ~= 2.2 x shaping.
        "own_tau_min_s": 0.8e-6,
        "own_tau_nom_s": 1.1e-6,
        "own_tau_max_s": 2.2e-6,
        "own_model": "type2",           # pile-up in an active filter extends
        "output_width_s": 500e-9,       # SCA output, NIM standard +5 V
        "output_kind": "nim_positive",
        "output_amplitude_v": 5.0,
        "counts_internally": False,
        "shaping_scalable": True,
        # well below the 334 kcps turnover at tau_nom
        "max_rate_cps": 1.0e5,
        "notes": (
            "Pile-up in the shaping amplifier sets tau, and it extends, so this "
            "front end is paralyzable and turns over. The 500 ns SCA output is "
            "subsumed: survivors are already >800 ns apart. +5 V clears the T7 "
            "threshold comfortably."
        ),
    },
    "ORTEC_9302": {
        "label": "ORTEC 9302 amplifier-discriminator",
        "provenance": "provisional",
        # A fast amp-discriminator, so its own pair resolution is nanoseconds and
        # the T7 will dominate -- which is the point of the swap. The bounds are
        # deliberately wide pending the datasheet.
        "own_tau_min_s": 5e-9,
        "own_tau_nom_s": 10e-9,
        "own_tau_max_s": 20e-9,
        "own_model": "type2",
        "output_width_s": 10e-9,
        "output_kind": "nim_fast_negative",
        "output_amplitude_v": -0.8,
        "counts_internally": False,
        "shaping_scalable": False,
        # no turnover once the T7 stage dominates, so the cap is set by loss and
        # accuracy rather than by ambiguity -- same regime as channel A
        "max_rate_cps": 1.0e6,
        "notes": (
            "PROVISIONAL -- confirm pulse-pair resolution and output width against "
            "the datasheet before trusting a corrected rate. Two structural "
            "problems regardless of the numbers: fast-negative NIM (-0.8 V into "
            "50 ohm) never crosses the T7's ~2.1 V high threshold, so a NIM->TTL "
            "converter is required; and a ~10 ns output is far below the T7's "
            "25-50 ns countable width, so a pulse stretcher is required too. A "
            "non-retriggerable 74HC221 one-shot at ~100 ns solves both the width "
            "and the model type at once."
        ),
    },
    "SRS_SR400": {
        "label": "Stanford Research SR400 gated photon counter",
        "provenance": "provisional",
        "own_tau_min_s": 5e-9,
        "own_tau_nom_s": 10e-9,
        "own_tau_max_s": 20e-9,
        "own_model": "type2",
        "output_width_s": None,         # depends on which output is used
        "output_kind": "unknown",
        "output_amplitude_v": None,
        "counts_internally": True,
        "shaping_scalable": False,
        "max_rate_cps": 1.0e6,
        "notes": (
            "PROVISIONAL, and a different architecture rather than a different "
            "tau. The SR400 is a complete two-channel gated counter with its own "
            "discriminators, gate and timebase, read over GPIB/RS-232. Feeding "
            "its output into the T7 counter puts the T7's 25-50 ns re-arm in "
            "series with a front end whose own resolution is nanoseconds, so the "
            "T7 becomes the limiting stage and the SR400's advantage is thrown "
            "away. If this instrument arrives, read its counter directly instead "
            "-- that is a separate driver, not a parameter change here. Confirm "
            "output level and width from the manual before wiring anything to a "
            "T7 input."
        ),
    },
}

DEFAULT_FRONTEND = {"A_H8259": None, "B_R7154_590A": "ORTEC_590A"}


def frontend_names():
    return sorted(FRONTENDS)


def get_frontend(name):
    try:
        spec = FRONTENDS[name]
    except KeyError:
        msg = "unknown front end %r; known: %s" % (name, frontend_names())
        raise ChannelError(msg) from None
    out = dict(spec)
    out["name"] = name
    return out


def t7_input_compatible(frontend):
    """Whether this front end's output can drive a T7 digital input directly.

    Returns (ok, reasons). Two independent ways to fail: an amplitude that never
    crosses the ~2.1 V threshold, and a pulse too narrow for the counter to
    register. Both produce width- or amplitude-dependent loss that no dead-time
    model describes, so they have to be caught in configuration rather than
    corrected for afterwards.
    """
    reasons = []
    amp = frontend.get("output_amplitude_v")
    if amp is None:
        reasons.append("output amplitude unknown -- confirm from the manual")
    else:
        if amp < T7_INPUT_HIGH_THRESHOLD_V:
            reasons.append(
                "output %+.1f V never crosses the T7's ~%.1f V high threshold; a "
                "NIM->TTL converter is required" % (amp, T7_INPUT_HIGH_THRESHOLD_V)
            )
        if amp > T7_INPUT_TOLERANCE_V:
            reasons.append("output %+.1f V exceeds the T7's %.1f V tolerance"
                           % (amp, T7_INPUT_TOLERANCE_V))

    width = frontend.get("output_width_s")
    if width is None:
        reasons.append("output width unknown -- confirm from the manual")
    elif width < T7_REARM_MAX_S:
        reasons.append(
            "output %.0f ns is below the T7's %.0f ns worst-case countable width; a "
            "pulse stretcher is required" % (width * 1e9, T7_REARM_MAX_S * 1e9)
        )
    return (not reasons), reasons


def compose_tau(own_tau_s, own_model, presented_width_s,
                rearm_s=(T7_REARM_MIN_S, T7_REARM_NOM_S, T7_REARM_MAX_S)):
    """Combine a front end's dead time with the T7 counting stage.

    Series dead times do not add: the longer stage dominates and the shorter
    contributes nothing. The T7 stage's own dead time is the presented pulse
    width *plus* its re-arm interval, because it cannot see a new edge until the
    current pulse has gone low and the re-arm has elapsed.

    So tau_total = max(front end's own tau, presented_width + rearm), taken
    bound by bound, and the model type follows whichever stage wins.

    This reproduces both documented channels, which is the check that it is the
    right rule:

      * H8259: own 35 ns vs 30 ns + [25, 50] -> the T7 stage wins, [55, 80] ns
        nominal 67, type I -- and the module's paralyzable 35 ns is subsumed.
      * 590A: own [800, 2200] ns vs 500 ns + [25, 50] -> the amplifier wins, so
        tau is unchanged and the T7 contributes exactly zero, type II.
    """
    lo_own, nom_own, hi_own = own_tau_s
    lo_re, nom_re, hi_re = rearm_s
    if presented_width_s is None:
        msg = "presented pulse width is unknown, so tau cannot be composed"
        raise ChannelError(msg)

    t7_lo = presented_width_s + lo_re
    t7_nom = presented_width_s + nom_re
    t7_hi = presented_width_s + hi_re

    # decide the dominant stage on the nominal, so the model type and the bounds
    # describe one physical picture rather than a mix of two
    t7_dominates = t7_nom >= nom_own
    return {
        "tau_min_s": max(lo_own, t7_lo),
        "tau_nom_s": max(nom_own, t7_nom),
        "tau_max_s": max(hi_own, t7_hi),
        # the T7's blanking is a fixed digital interval, so when it dominates the
        # composite is non-paralyzable whatever the front end does
        "deadtime_model": "type1" if t7_dominates else own_model,
        "dominant_stage": "t7_counter" if t7_dominates else "frontend",
    }

# Note the inversion, which is easy to get backwards: the counter on CIO0 is
# tested with Clock2, and CIO1 with Clock1, because each counter is blocked by
# the *other* 16-bit clock.
_COUNTER_TO_CHANNEL = {spec["counter_dio"]: name for name, spec in CHANNELS.items()}

# tau_B ~= 2.2 * shaping time: for a semi-Gaussian active filter the peaking
# time is about 2.2 shaping constants, and two events inside the peaking time
# pile up into one SCA output.
SHAPING_TO_PEAKING = 2.2
REFERENCE_SHAPING_US = 0.5
SELECTABLE_SHAPING_US = (0.5, 1.5, 3.0)


class ChannelError(Exception):
    """Raised for a channel configuration that cannot be trusted."""


def channel_names():
    return sorted(CHANNELS)


def get_channel(name):
    """Channel parameters by name, as a copy the caller may modify freely."""
    try:
        spec = CHANNELS[name]
    except KeyError:
        msg = "unknown channel %r; known: %s" % (name, channel_names())
        raise ChannelError(msg) from None
    out = dict(spec)
    if "requires" in out:
        out["requires"] = dict(out["requires"])
    out["name"] = name
    return out


def channel_for_counter(counter_dio):
    """Which channel is wired to a counter pin."""
    try:
        return _COUNTER_TO_CHANNEL[counter_dio]
    except KeyError:
        msg = ("DIO%r is not a counter pin used by this rig; wired pins are %s"
               % (counter_dio, sorted(_COUNTER_TO_CHANNEL)))
        raise ChannelError(msg) from None


def tau_for_shaping(shaping_us):
    """Channel B's tau bounds for a given 590A shaping setting.

    The bounds scale with the shaping because the whole dead time *is* the
    amplifier's peaking time. The wide nominal range reflects genuine ignorance
    about where in the pulse the SCA re-triggers and how the baseline restorer
    behaves, so it is scaled rather than recomputed.

    If the shaping switch is moved and tau is not moved with it, every corrected
    rate on this channel is wrong by that factor -- which is why the shaping is a
    required parameter and gets recorded per gate rather than assumed.
    """
    if shaping_us <= 0:
        msg = "shaping_us must be positive"
        raise ChannelError(msg)
    scale = shaping_us / REFERENCE_SHAPING_US
    base = CHANNELS["B_R7154_590A"]
    return {
        "tau_min_s": base["tau_min_s"] * scale,
        "tau_nom_s": base["tau_nom_s"] * scale,
        "tau_max_s": base["tau_max_s"] * scale,
        "peaking_s": SHAPING_TO_PEAKING * shaping_us * 1e-6,
        "shaping_us": shaping_us,
    }


def resolve(name, shaping_us=None, frontend=None, allow_provisional=False,
            presented_width_s=None, presented_amplitude_v=None):
    """Channel parameters with the front end and any settings applied.

    frontend selects channel B's electronics; it defaults to the 590A that is
    installed now. shaping_us is required when the front end has a shaping
    control and rejected when it does not, so a mis-set shaping cannot pass
    silently as a default.

    allow_provisional must be set to use a front end whose dead time has not been
    confirmed against its datasheet. Every spec resolved that way carries
    PROVISIONAL_TAU in config_flags, so the gates measured through it stay
    identifiable in the data.

    presented_width_s and presented_amplitude_v override what the T7 actually
    sees at its pin, rather than what the front end emits. Use them to describe
    interposed hardware -- a pulse stretcher, a NIM->TTL converter -- or a value
    read off a manual that this table does not yet have. They are separate
    because the two fixes are separate: a one-shot solves the width, a converter
    solves the level, and fitting one does not imply the other.
    """
    spec = get_channel(name)
    fe_name = frontend if frontend is not None else DEFAULT_FRONTEND.get(name)

    if fe_name is None:
        # channel A: the detector module is the front end, and Communique 4 gives
        # its composed tau directly
        if shaping_us is not None:
            msg = "channel %s has no shaping amplifier; shaping_us does not apply" % name
            raise ChannelError(msg)
        if presented_width_s is not None:
            msg = ("channel %s has no selectable front end; to model a pulse "
                   "stretcher use compose_tau() directly" % name)
            raise ChannelError(msg)
        spec["frontend"] = None
        spec["config_flags"] = ()
        _validate(spec)
        return spec

    fe = get_frontend(fe_name)
    provisional = fe["provenance"] != "datasheet"
    if provisional and not allow_provisional:
        msg = ("front end %s has provisional dead-time parameters that have not been "
               "confirmed against its datasheet. Pass allow_provisional=True to use "
               "it anyway; every gate will be flagged PROVISIONAL_TAU. %s"
               % (fe_name, fe["notes"]))
        raise ChannelError(msg)

    spec["frontend"] = fe_name
    spec["frontend_label"] = fe["label"]
    spec["tau_provenance"] = fe["provenance"]

    own = (fe["own_tau_min_s"], fe["own_tau_nom_s"], fe["own_tau_max_s"])
    width = presented_width_s if presented_width_s is not None else fe["output_width_s"]

    if fe["shaping_scalable"]:
        if shaping_us is None:
            msg = ("front end %s needs its shaping time: tau scales with it "
                   "(tau ~= %.1f x shaping), so it cannot be defaulted"
                   % (fe_name, SHAPING_TO_PEAKING))
            raise ChannelError(msg)
        if shaping_us not in SELECTABLE_SHAPING_US:
            msg = ("shaping %r us is not a selectable setting; the switch offers %s"
                   % (shaping_us, list(SELECTABLE_SHAPING_US)))
            raise ChannelError(msg)
        scaled = tau_for_shaping(shaping_us)
        spec.update(scaled)
        spec["shaping_us"] = shaping_us
        own = (scaled["tau_min_s"], scaled["tau_nom_s"], scaled["tau_max_s"])
    elif shaping_us is not None:
        msg = "front end %s has no shaping control; shaping_us does not apply" % fe_name
        raise ChannelError(msg)

    if width is None:
        msg = ("front end %s does not state the pulse width it presents to the "
               "counter, so tau cannot be composed. Supply presented_width_s from "
               "the manual, or from the stretcher you have fitted. %s"
               % (fe_name, fe["notes"]))
        raise ChannelError(msg)

    composed = compose_tau(own, fe["own_model"], width)
    spec.update(composed)
    spec["presented_width_s"] = width

    # the cap's justification is front-end specific: the 590A's 100 kcps was set
    # by its turnover, which a type I front end does not have at all
    if fe.get("max_rate_cps"):
        spec["max_rate_cps"] = fe["max_rate_cps"]

    amplitude = (presented_amplitude_v if presented_amplitude_v is not None
                 else fe["output_amplitude_v"])
    spec["presented_amplitude_v"] = amplitude
    ok, problems = t7_input_compatible(
        dict(fe, output_width_s=width, output_amplitude_v=amplitude))
    spec["t7_input_ok"] = ok
    spec["t7_input_problems"] = problems

    flags = []
    if provisional:
        flags.append("PROVISIONAL_TAU")
    if not ok:
        flags.append("FRONTEND_INCOMPATIBLE")
    if fe["counts_internally"]:
        flags.append("FRONTEND_HAS_OWN_COUNTER")
    spec["config_flags"] = tuple(flags)

    _validate(spec)
    return spec


def _validate(spec):
    lo, nom, hi = spec["tau_min_s"], spec["tau_nom_s"], spec["tau_max_s"]
    if not 0 < lo <= nom <= hi:
        msg = ("tau bounds out of order for %s: min=%r nom=%r max=%r"
               % (spec.get("name"), lo, nom, hi))
        raise ChannelError(msg)
    if spec["deadtime_model"] not in ("none", "type1", "type2"):
        msg = "unknown dead-time model %r" % (spec["deadtime_model"],)
        raise ChannelError(msg)


# --- derived limits ---------------------------------------------------------

def delta_tau(spec):
    """Half-width of the tau band. This is what sets the accuracy ceiling.

    Since dn/dtau = n^2 exactly for type I, the post-correction relative error is
    n*delta_tau -- it depends on the *absolute* uncertainty of tau, not on tau
    itself. So a larger shaped pulse costs nothing in accuracy after correction.
    """
    return 0.5 * (spec["tau_max_s"] - spec["tau_min_s"])


def rate_ceiling(spec, target_systematic):
    """True rate at which the post-correction systematic reaches the target.

    Type I only, via the n*delta_tau identity. For type II this is optimistic by
    1/(1 - n*tau) -- see docs/README.md; use the exact band from the correction
    layer when the number matters.
    """
    if not 0 < target_systematic < 1:
        msg = "target_systematic must be a fraction between 0 and 1"
        raise ChannelError(msg)
    d = delta_tau(spec)
    if d <= 0:
        return float("inf")
    return target_systematic / d


def turnover_rate(spec):
    """Measured rate at which a paralyzable system peaks, 1/(e*tau).

    Above this, m is double-valued: the driver would report the lower true rate
    while the light was in fact getting brighter. None for non-paralyzable
    channels, which are monotonic.
    """
    if spec["deadtime_model"] != "type2":
        return None
    return 1.0 / (math.e * spec["tau_nom_s"])


def worst_case_turnover(spec):
    """Turnover at tau_max -- the conservative guard threshold.

    Guarding on tau_nom would let rates through that are already ambiguous under
    a plausible tau, so the guard uses the worst case.
    """
    if spec["deadtime_model"] != "type2":
        return None
    return 1.0 / (math.e * spec["tau_max_s"])
