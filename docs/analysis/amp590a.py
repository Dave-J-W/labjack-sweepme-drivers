import numpy as np
tau_s   = 0.5e-6           # 590A shaping time constant, fastest setting
peaking = 2.2*tau_s        # semi-Gaussian peaking time -> merging dead time
foot    = 6.0*tau_s        # shaped-pulse footprint (return to ~1% of peak)
tau_nom, tau_lo, tau_hi = 1.1e-6, 0.8e-6, 2.2e-6
dtau_rel = (tau_hi-tau_lo)/2/tau_nom

print(f"shaping tau_s = {tau_s*1e6:.2f} us -> peaking {peaking*1e6:.2f} us, "
      f"footprint {foot*1e6:.1f} us")
print(f"tau range {tau_lo*1e6:.1f}-{tau_hi*1e6:.1f} us, dtau/tau = {dtau_rel*100:.0f}%\n")

# --- pile-up GAIN term (not in any dead-time model) -------------------------
# PMT single-electron pulse-height spectrum: a fraction (1-eps) of real photons
# sits BELOW the LLD and is never counted.  Two such pulses inside the peaking
# time can SUM above threshold and produce an EXTRA count.  Pure-loss models
# have no such term.
eps = 0.70          # fraction of single-photon pulses above the LLD (assumed)
p_sum = 0.5         # fraction of sub-threshold-involving pairs that sum over
gain_coeff = (1-eps**2)*p_sum
print(f"assumed LLD efficiency eps = {eps:.2f}  ->  pairs involving at least one")
print(f"sub-threshold pulse = {(1-eps**2)*100:.0f}% of pairs; of those {p_sum*100:.0f}% sum")
print(f"above threshold  ->  gain coefficient = {gain_coeff:.3f} x (n*tau)\n")

print(f"{'n [cps]':>9} {'n*tau':>7} {'loss L':>8} {'duty':>7} "
      f"{'tau err':>9} {'pileup gain':>12} {'residual':>9}  regime")
for n in [1e3,3e3,1e4,3e4,1e5,2e5,3e5]:
    L      = 1-np.exp(-n*tau_nom)          # paralyzable loss
    duty   = n*foot                        # fraction of trace occupied by pulses
    e_tau  = L*dtau_rel                    # from Communique 1: dn/n = L*(dtau/tau)
    e_gain = gain_coeff*n*tau_nom          # opposite sign to the loss
    res    = np.hypot(e_tau, e_gain)
    if duty > 0.8:   reg = "BLR has no baseline - UNPREDICTABLE"
    elif duty > 0.3: reg = "BLR losing control"
    elif L > 0.02:   reg = "correctable in part only"
    else:            reg = "usable"
    print(f"{n:9.3g} {n*tau_nom:7.3f} {L*100:7.2f}% {duty*100:6.1f}% "
          f"{e_tau*100:8.2f}% {e_gain*100:11.2f}% {res*100:8.2f}%  {reg}")

print(f"\nDuty factor reaches 100% at n = {1/foot:.4g} cps -> BLR hard ceiling")
print(f"Paralyzable turnover 1/(e*tau): {1/(np.e*tau_nom):.4g} cps (tau_nom), "
      f"{1/(np.e*tau_hi):.4g} cps (tau_max)")
print(f"\nResidual/loss ratio (how much of the error correction actually removes):")
for n in [1e4,3e4,1e5]:
    L = 1-np.exp(-n*tau_nom)
    res = np.hypot(L*dtau_rel, gain_coeff*n*tau_nom)
    print(f"  n={n:8.3g}: raw loss {L*100:5.2f}%  ->  residual {res*100:5.2f}%  "
          f"({res/L*100:.0f}% of the error survives correction)")

# --- what an empirical response calibration would need ----------------------
print("\nSCA output width vs amplifier resolving power:")
print(f"  590A SCA output = 500 ns fixed. Amplifier can resolve two peaks ~{peaking*1e6:.1f} us")
print("  apart, but two SCA triggers <500 ns apart merge into one edge, so tau is")
print(f"  floored at 500 ns regardless of shaping -> tau >= 500 ns always.")
