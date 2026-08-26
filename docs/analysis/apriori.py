import numpy as np

# ---------------------------------------------------------------
# The exact sensitivity identity, type I:  n = m/(1-m*tau)
#   dn/dtau = m^2/(1-m*tau)^2 = n^2   ->   (dn/n) = n * dtau
# i.e. the residual RELATIVE error after correction depends only on the
# ABSOLUTE uncertainty of tau, not on tau itself.
# ---------------------------------------------------------------
print("Check identity numerically (tau=150ns, dtau=+40ns):")
for n in [1e5, 5e5, 1e6]:
    tau, dtau = 150e-9, 40e-9
    m = n/(1+n*tau)
    n_hat = m/(1-m*tau)                 # perfect tau
    n_bad = m/(1-m*(tau+dtau))          # wrong tau
    print(f"  n={n:8.2g}: exact dn/n = {(n_bad-n_hat)/n_hat*100:7.4f}%   "
          f"predicted n*dtau = {n*dtau*100:7.4f}%")

# ---------------------------------------------------------------
# A-priori tau budget from T7 specs + standard digital-input physics
# ---------------------------------------------------------------
def rc_recover(R, C, Vdrive=3.3, Vil=0.9, Vih=2.1):
    """time for RC-filtered edge to cross thresholds"""
    t = R*C
    t_rise = t*np.log(Vdrive/(Vdrive-Vih))   # 0 -> Vih
    t_fall = t*np.log(Vdrive/Vil)            # Vdrive -> Vil
    return t*1e9, t_rise*1e9, t_fall*1e9

print("\nCIO front-end RC (R = 180 ohm series, T7 EIO/CIO/MIO):")
for label, C in [("short jumper, ~30 pF", 30e-12),
                 ("1 ft ribbon, ~50 pF", 50e-12),
                 ("3 ft RG-174, ~120 pF", 120e-12),
                 ("6 ft RG-174, ~210 pF", 210e-12)]:
    t, tr, tf = rc_recover(180, C)
    print(f"  {label:24s}  RC={t:5.1f} ns   rise to 2.1V={tr:5.1f} ns   "
          f"fall to 0.9V={tf:5.1f} ns   f_3dB={1/(2*np.pi*180*C)/1e6:5.1f} MHz")
print("  (FIO lines: R=550 ohm -> multiply all times by 3.1. Another reason to use CIO2.)")

# ---------------------------------------------------------------
print("\nA-priori dead-time budget, W = shaped pulse width")
print("component                          min    nom    max   [ns]")
comps = [
    ("shaped pulse width W (you set it)", None, None, None),
    ("counter re-arm (2-4 clk @80MHz)",    25,   37,    50),
    ("front-end RC recovery (1 ft)",       10,   16,    25),
    ("discriminator pair resolution",      10,   20,    35),
]
for name, lo, no, hi in comps:
    if lo is None:
        print(f"  {name:34s}   W      W      W")
    else:
        print(f"  {name:34s} {lo:5.0f}  {no:5.0f}  {hi:5.0f}")
lo_s = sum(c[1] for c in comps[1:]); no_s = sum(c[2] for c in comps[1:]); hi_s = sum(c[3] for c in comps[1:])
print(f"  {'--- sum of unknown terms':34s} {lo_s:5.0f}  {no_s:5.0f}  {hi_s:5.0f}")
print(f"  => dtau (half-width of unknown part) = +/- {(hi_s-lo_s)/2:.0f} ns")

dtau = (hi_s-lo_s)/2 * 1e-9
print("\nMax TRUE rate for a given post-correction systematic, n <= target/dtau:")
print(f"  (dtau = {dtau*1e9:.0f} ns, independent of W)")
for tgt in [0.001, 0.002, 0.005, 0.01, 0.02, 0.05]:
    print(f"    target {tgt*100:5.2f}%  ->  n <= {tgt/dtau:10.4g} cps")

# ---------------------------------------------------------------
print("\nRecommended W and resulting dynamic range (ceiling from L<=0.20):")
for W in [50, 100, 200, 400]:
    tau_nom = (W + no_s)*1e-9
    n_L20 = 0.20/(0.80*tau_nom)          # n where loss = 20%
    n_L10 = 0.10/(0.90*tau_nom)
    print(f"  W={W:4d} ns -> tau_nom={tau_nom*1e9:6.0f} ns "
          f"[{(W+lo_s)}-{(W+hi_s)} ns], dtau/tau={dtau/tau_nom*100:4.1f}%, "
          f"L=10% at {n_L10:9.4g} cps, L=20% at {n_L20:9.4g} cps")

# ---------------------------------------------------------------
tau = (100+no_s)*1e-9
# derive the header from the values actually used below; it previously said
# dtau=25 ns while the table was computed with dtau=32.5 ns
print(f"\nCombined error budget, W=100 ns (tau_nom={tau*1e9:.0f} ns, "
      f"dtau={dtau*1e9:.1f} ns), T=0.1 s:")
print(f"{'n [cps]':>9} {'m [cps]':>10} {'loss':>7} {'C':>7} {'sys=n*dtau':>11} "
      f"{'model L^2/2':>12} {'stat 1/sqrtN':>13} {'total':>8}")
for n in [1e4, 3e4, 1e5, 2e5, 5e5, 1e6, 2e6]:
    m = n/(1+n*tau); L = n*tau/(1+n*tau); C = 1/(1-m*tau)
    sysm = n*dtau; mod = L**2/2; N = m*0.1; stat = 1/np.sqrt(N)
    tot = np.sqrt(sysm**2+mod**2+stat**2)
    print(f"{n:9.3g} {m:10.5g} {L*100:6.2f}% {C:7.4f} {sysm*100:10.3f}% "
          f"{mod*100:11.3f}% {stat*100:12.3f}% {tot*100:7.3f}%")
