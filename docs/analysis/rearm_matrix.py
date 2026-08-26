"""Exact Clock0/Clock2 register matrix for measuring the T7 counter's minimum
resolvable PERIOD as a function of pulse HIGH time -- i.e. tau_A, end to end.

PWM Out geometry: line HIGH at clock count 0, LOW at CONFIG_A, rolls at ROLL.
  tick      = DIVISOR/80e6          (DIVISOR=1 -> 12.5 ns, the finest available)
  high time = CONFIG_A * tick
  low  time = (ROLL - CONFIG_A) * tick
  f         = 80e6/(DIVISOR*ROLL)
  ONE rising edge per period, at any duty cycle.
Constraint: 1 <= CONFIG_A < ROLL.
"""
import numpy as np
TICK=12.5e-9; GATE=0.1

print("="*104)
print("TEST 6' MATRIX -- min resolvable period vs high time.  DIVISOR=1, gate=0.1 s")
print("  columns = CONFIG_A (high time). rows = ROLL (period). cell = expected counts per gate")
print("="*104)
cfgs=[2,3,4,8]                      # 25, 37.5, 50, 100 ns high  (module emits 30 ns)
rolls=[8000,800,80,40,32,24,20,16,12,10,9,8,7,6,5,4,3]
hdr=f"{'ROLL':>6} {'period':>9} {'f_pwm':>11} |"
for c in cfgs: hdr+=f"  A={c} ({c*TICK*1e9:.1f}ns high)"
print(hdr)
for R in rolls:
    per=R*TICK; f=1/per; exp=f*GATE
    line=f"{R:6d} {per*1e9:8.1f}n {f/1e6:10.3f}M |"
    for c in cfgs:
        if c>=R: line+=f"{'--':>19}"
        else:    line+=f"{exp:12.0f} (lo {(R-c)*TICK*1e9:5.1f}n)"[:19].rjust(19)
    print(line)

print("\nExpected counts depend ONLY on ROLL, not on CONFIG_A -> one rising edge per period.")
print("Pass criterion per point: |measured - expected| <= 1 count.")
print("  (source and gate share the 80 MHz crystal, so the count is deterministic to +/-1;")
print("   at ROLL=3 the gate holds 2666666.67 periods, hence the 1-count ambiguity.)")

print("\n" + "="*104)
print("RESOLUTION OF THE RESULT")
print("="*104)
print(f"  Period quantisation near the expected answer (tau_A ~ 67 ns):")
for R in [4,5,6,7,8]:
    print(f"    ROLL={R}: period {R*TICK*1e9:5.1f} ns")
print(f"  One tick = {TICK*1e9:.1f} ns, so tau_A is bracketed to one tick and")
print(f"  reported as the midpoint -> dtau = +/-{TICK/2*1e9:.2f} ns from quantisation alone.")
print("  Compare with the a-priori dtau = +/-12.5 ns.")
dt_old, dt_new = 12.5e-9, 6.25e-9
for tgt in [0.01]:
    print(f"\n  1% error ceiling:  a priori {tgt/dt_old:9.4g} cps"
          f"  ->  after loopback {tgt/dt_new:9.4g} cps")
print("  BUT the loopback source is the T7's own 550 ohm FIO driver vs the module's 50 ohm,")
print("  so min_period is an UPPER bound. Use it as tau_max and keep tau_min at the")
print("  a-priori floor (30+25 = 55 ns) unless a proper 50 ohm buffer is used on the jumper.")
print("  Realistic post-loopback: tau_A in [55, min_period] -> dtau = (min_period-55)/2.")
for mp in [62.5e-9, 75e-9, 87.5e-9]:
    d=(mp-55e-9)/2
    print(f"    if min_period = {mp*1e9:5.1f} ns -> tau_nom {(mp+55e-9)/2*1e9:5.1f} ns,"
          f" dtau +/-{d*1e9:4.1f} ns, 1% at {0.01/d/1e6:5.2f} Mcps")

print("\n" + "="*104)
print("RUNTIME")
print("="*104)
npts=sum(1 for R in rolls for c in cfgs if c<R)
per_pt = 0.005 + 2*GATE + GATE      # settle + 2 discarded gates + 1 measured
print(f"  {npts} valid points x {per_pt*1000:.0f} ms = {npts*per_pt:.1f} s total")
