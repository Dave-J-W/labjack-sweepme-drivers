"""Exact Clock0 register ladders for the T7 PWM->counter loopback self-test.
Clock0: 32-bit, tick = DIVISOR/80e6.  DIVISOR in {1,2,4,8,16,32,64,256}.
PWM Out (INDEX=0): line HIGH at clock count 0, LOW at count CONFIG_A.
  high_time = CONFIG_A * tick ; low_time = (ROLL - CONFIG_A) * tick
  f_pwm = 80e6 / (DIVISOR * ROLL)   ; one rising edge per period, any duty.
"""
CORE = 80e6

def ladder_freq(divisor=1, targets=None):
    tick = divisor / CORE
    rows = []
    for f in targets:
        roll = max(2, round(CORE / (divisor * f)))
        cfg = max(1, roll // 2)
        rows.append((roll, cfg, CORE/(divisor*roll), cfg*tick, (roll-cfg)*tick))
    return tick, rows

print("=== LADDER 1: frequency sweep, 50% duty, DIVISOR=1 (tick 12.5 ns) ===")
tick, rows = ladder_freq(1, [1e4,3e4,1e5,3e5,1e6,2e6,3e6,5e6,8e6,1e7,1.6e7,2e7,4e7])
print(f"{'ROLL':>9} {'CONFIG_A':>9} {'f_actual [Hz]':>14} {'high [ns]':>10} {'low [ns]':>10}"
      f" {'counts/0.1s':>12}")
for roll,cfg,f,hi,lo in rows:
    print(f"{roll:9d} {cfg:9d} {f:14.4g} {hi*1e9:10.1f} {lo*1e9:10.1f} {f*0.1:12.0f}")

print()
print("=== LADDER 2: high-time (min pulse width) sweep, f=10 kHz, ROLL=8000, DIVISOR=1 ===")
print(f"{'CONFIG_A':>9} {'high time':>12} {'low time':>11}   counts/0.1 s = 1000 exactly")
for cfg in [800,400,200,100,80,64,48,32,24,16,12,8,6,4,3,2,1]:
    print(f"{cfg:9d} {cfg*12.5:9.1f} ns {(8000-cfg)*12.5/1000:8.2f} us")

print()
print("=== LADDER 3: low-time (re-arm) sweep, CONFIG_A=16 (200 ns high), DIVISOR=1 ===")
print(f"{'ROLL':>9} {'low time':>11} {'f_actual':>12} {'counts/0.1s':>12}")
for roll in [8000,800,200,100,64,48,40,36,32,28,24,22,20,18]:
    lo = (roll-16)*12.5
    print(f"{roll:9d} {lo:8.1f} ns {CORE/roll:12.4g} {CORE/roll*0.1:12.0f}")

print()
print("=== Slow ladder for long gates (DIVISOR=256, tick 3.2 us) ===")
tick, rows = ladder_freq(256, [10, 100, 1000])
for roll,cfg,f,hi,lo in rows:
    print(f"  ROLL={roll:8d} CONFIG_A={cfg:8d} f={f:8.4g} Hz  high={hi*1e6:8.1f} us")

print()
print("=== Capacitor-loading separation test (LADDER 2 repeated per C) ===")
print("W_min(C) = t_sync + R_eff*C*ln(Vdrive/(Vdrive-Vih)) ; fit slope -> R_eff, intercept -> t_sync")
import numpy as np
k = np.log(3.3/(3.3-2.1))    # 1.012
for C in [0, 100e-12, 470e-12, 1e-9]:
    for R in [730, 230]:
        pass
print(f"  ln(Vdrive/(Vdrive-Vih)) = {k:.3f}")
for C in [0,100e-12,470e-12,1000e-12]:
    print(f"  C_added={C*1e12:7.0f} pF -> predicted RC term (R=730 ohm loopback) = "
          f"{730*(C+30e-12)*k*1e9:7.1f} ns ; (R=230 ohm real driver) = "
          f"{230*(C+30e-12)*k*1e9:7.1f} ns")
