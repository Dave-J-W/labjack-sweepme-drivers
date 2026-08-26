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
        "notes": (
            "tau dominated by the T7 re-arm, not the module. Module PPR 35 ns "
            "(paralyzable) is subsumed. DO NOT 50-ohm-terminate at the T7: the "
            "module gives +2.0 V into 50 ohm against a ~2.1 V threshold, so a "
            "terminated pulse sits at or below threshold."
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


def resolve(name, shaping_us=None):
    """Channel parameters with any setting-dependent values applied.

    shaping_us is required for channel B and rejected for channel A, so a
    mis-set shaping cannot pass silently as a default.
    """
    spec = get_channel(name)
    needs_shaping = "590A_shaping_us" in (spec.get("requires") or {})

    if needs_shaping:
        if shaping_us is None:
            msg = ("channel %s needs the 590A shaping time: tau scales with it "
                   "(tau ~= 2.2 x shaping), so it cannot be defaulted" % name)
            raise ChannelError(msg)
        if shaping_us not in SELECTABLE_SHAPING_US:
            msg = ("590A shaping %r us is not a selectable setting; the switch offers %s"
                   % (shaping_us, list(SELECTABLE_SHAPING_US)))
            raise ChannelError(msg)
        spec.update(tau_for_shaping(shaping_us))
        spec["shaping_us"] = shaping_us
    elif shaping_us is not None:
        msg = "channel %s has no shaping amplifier; shaping_us does not apply" % name
        raise ChannelError(msg)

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
