import numpy as np

# ---------------- channel A chain decomposition ----------------------------
W_mod     = 30e-9                 # H8259 output pulse width (datasheet)
ppr_mod   = 35e-9                 # H8259 pulse-pair resolution (datasheet)
tau_mod_l = 42.1e-9               # tau from "count linearity 2.5e6 s^-1 @10% loss", paralyzable
rearm     = (25e-9, 37e-9, 50e-9) # T7 counter re-arm, a-priori estimate (min/nom/max)
tau  = tuple(W_mod + r for r in rearm)          # composite, T7-dominated, type I
dtau = (tau[2]-tau[0])/2

print("CHANNEL A  (H8259 -> CIO0) dead-time decomposition")
print(f"  H8259 pulse-pair resolution (datasheet)      {ppr_mod*1e9:5.0f} ns   paralyzable")
print(f"  H8259 tau from its own linearity spec        {tau_mod_l*1e9:5.1f} ns   (cross-check)")
print(f"  H8259 output pulse width                     {W_mod*1e9:5.0f} ns   enters composite")
print(f"  T7 counter re-arm  (min/nom/max)      {rearm[0]*1e9:4.0f}/{rearm[1]*1e9:.0f}/{rearm[2]*1e9:.0f} ns   UNKNOWN a priori")
print(f"  composite tau = W + re-arm            {tau[0]*1e9:4.0f}/{tau[1]*1e9:.0f}/{tau[2]*1e9:.0f} ns   type I")
print(f"  -> module's 35 ns is SUBSUMED (55 ns > 35 ns), T7 dominates")
print(f"  -> dtau = +/- {dtau*1e9:.1f} ns, ALL of it the T7's re-arm\n")

print("How much does the LabJack cost you, versus a perfect counter?")
for L in [0.001, 0.01, 0.10]:
    n_mod = -np.log(1-L)/tau_mod_l                  # module alone, paralyzable
    n_all = L/(tau[1]*(1-L))                        # composite, type I
    print(f"  loss = {L*100:4.1f}%:  module alone {n_mod:9.4g} cps   with T7 {n_all:9.4g} cps"
          f"   -> T7 costs {n_mod/n_all:4.2f}x")

# ---------------- the T7's error contribution ------------------------------
print("\nThe T7's contribution to POST-CORRECTION error is exactly n*dtau")
print("(the module's tau is subsumed, so its datasheet uncertainty does not propagate)")
for tgt in [0.001,0.002,0.005,0.01,0.02,0.05,0.10]:
    print(f"  {tgt*100:5.2f}% error  ->  n <= {tgt/dtau:10.4g} cps")

# ---------------- regime table --------------------------------------------
print("\n" + "="*88)
print("MAXIMUM COUNT RATE FOR CHANNEL A, BY REGIME   (tau = 67 ns, T = 0.1 s)")
print("="*88)
T=0.1
rows=[]
def L_of_n(n): return n*tau[1]/(1+n*tau[1])
def n_of_L(L): return L/(tau[1]*(1-L))
rows.append(("raw counts, 0.1% accuracy, no correction", n_of_L(0.001), "T7+module dead time"))
rows.append(("raw counts, 1% accuracy, no correction",   n_of_L(0.01),  "T7+module dead time"))
rows.append(("corrected, 0.1% accuracy",                 0.001/dtau,    "T7 re-arm unknown +/-12.5 ns"))
rows.append(("corrected, 1% accuracy",                   0.01/dtau,     "T7 re-arm unknown +/-12.5 ns"))
rows.append(("corrected, 1% after loopback (dtau=+/-3ns)",0.01/3e-9,    "H8259 linearity takes over"))
rows.append(("corrected, 10% accuracy",                  0.10/dtau,     "unreachable - see below"))
rows.append(("H8259 own spec: 10% count loss",            2.5e6,        "MODULE, not the T7"))
rows.append(("composite counter saturation m -> 1/tau",  1/tau[1],      "T7 hard asymptote"))
for name,n,lim in rows:
    print(f"  {name:42s} {n:10.4g} cps   {lim}")

print("\nStatistics for context (single 0.1 s gate):")
for n in [1e4,1e5,1e6]:
    m=n/(1+n*tau[1]); N=m*T
    print(f"  n={n:8.3g}: N={N:8.0f} counts, Poisson sigma = {100/np.sqrt(N):5.2f}%,"
          f"  dead-time bias {L_of_n(n)*100:5.2f}%, corrected residual {n*dtau*100:5.2f}%")

print("\nWhat the LabJack does NOT limit:")
print(f"  - CPU per edge: zero. Hardware counter, unlike the interrupt counter's 70k/20k edges/s.")
print(f"  - Stream load: 4 samples/scan at 1 kHz = 4 ksamples/s of a 100 ksamples/s budget.")
print(f"  - 32-bit wrap: {2**32/1e6/60:.0f} min at 1 Mcps, {2**32/14.9e6/60:.1f} min at saturation;")
print(f"    sampled every 1 ms, so the modulo is never ambiguous.")
print(f"  - Counts per gate: 100k at 1 Mcps, exact in float64.")
