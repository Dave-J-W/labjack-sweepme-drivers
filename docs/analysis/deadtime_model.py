"""
Dead-time model for LabJack T7 high-speed counter + PMT photon counting.

Notation (Knoll 4th ed., Ch. 4.7):
  n = true incident rate [1/s]
  m = measured (recorded) rate [1/s]
  tau = dead time [s]
  T = gate (integration) time [s]

Type I  (non-paralyzable / non-extending):  m = n / (1 + n*tau)   ->  n = m / (1 - m*tau)
Type II (paralyzable / extending):          m = n * exp(-n*tau)   ->  n = -W0(-m*tau)/tau
"""
import numpy as np
from scipy.special import lambertw

# ----------------------------------------------------------------------
def m_type1(n, tau):
    return n / (1.0 + n * tau)

def m_type2(n, tau):
    return n * np.exp(-n * tau)

def n_type1(m, tau):
    return m / (1.0 - m * tau)

def n_type2(m, tau):
    """Principal-branch inversion. Valid only for m*tau <= 1/e."""
    x = -m * tau
    return np.real(-lambertw(x, 0)) / tau

def loss_type1(n, tau):
    return 1.0 - m_type1(n, tau) / n

def loss_type2(n, tau):
    return 1.0 - np.exp(-n * tau)

# n at which fractional loss equals L
def n_for_loss_t1(L, tau):
    return L / (tau * (1.0 - L))

def n_for_loss_t2(L, tau):
    return -np.log(1.0 - L) / tau

# ----------------------------------------------------------------------
print("=" * 78)
print("TABLE A.  Maximum TRUE rate n [cps] for a given uncorrected count loss")
print("=" * 78)
taus = [25e-9, 50e-9, 100e-9, 200e-9, 500e-9, 1e-6]
losses = [0.001, 0.01, 0.05, 0.10, 0.20]
hdr = f"{'tau [ns]':>9} " + " ".join(f"{'L='+str(int(L*1000)/10)+'%':>12}" for L in losses)
hdr += f" {'1/(e*tau)':>12}"
print(hdr)
for tau in taus:
    row = f"{tau*1e9:9.0f} "
    for L in losses:
        row += f"{n_for_loss_t1(L, tau):12.4g} "
    row += f"{1/(np.e*tau):12.4g}"
    print(row)
print("(type I values; type II differs by <5% for L<=0.2. Last column = max")
print(" OBSERVABLE rate for a paralyzable system, where m turns over.)")

# ----------------------------------------------------------------------
print()
print("=" * 78)
print("TABLE B.  Rate-dependent behaviour, tau = 100 ns, T = 0.1 s gate")
print("=" * 78)
tau = 100e-9
T = 0.1
print(f"{'n [cps]':>10} {'m_I [cps]':>11} {'loss_I':>8} {'m_II [cps]':>11} {'loss_II':>8}"
      f" {'C=1/(1-m t)':>12} {'N_raw':>9} {'1/sqrt(N)':>10} {'(n t)^2/2':>10}")
for n in [1e3, 3e3, 1e4, 3e4, 1e5, 2e5, 5e5, 1e6, 2e6, 3e6]:
    m1 = m_type1(n, tau); m2 = m_type2(n, tau)
    C = 1.0 / (1.0 - m1 * tau)
    N = m1 * T
    print(f"{n:10.3g} {m1:11.5g} {loss_type1(n,tau)*100:7.3f}% {m2:11.5g}"
          f" {loss_type2(n,tau)*100:7.3f}% {C:12.5f} {N:9.0f}"
          f" {100/np.sqrt(N):9.3f}% {((n*tau)**2/2)*100:9.3f}%")
print("C = deterministic correction multiplier applied to raw counts (type I).")
print("1/sqrt(N) = single-gate Poisson relative sigma. Correct error bar on the")
print("            corrected rate is exactly n_hat/sqrt(N_raw) (see derivation).")
print("(n*tau)^2/2 = relative error from choosing the WRONG dead-time model.")

# ----------------------------------------------------------------------
print()
print("=" * 78)
print("TABLE C.  Residual systematic error after correction: dn/n = (n*tau)*(dtau/tau)")
print("=" * 78)
print(f"{'loss L=n*tau/(1+n*tau)':>24} {'dtau/tau=2%':>12} {'5%':>10} {'10%':>10} {'20%':>10}")
for L in [0.001, 0.01, 0.02, 0.05, 0.10, 0.20, 0.30]:
    nt = L / (1 - L)          # n*tau
    row = f"{L*100:23.1f}% "
    for dt in [0.02, 0.05, 0.10, 0.20]:
        row += f"{nt*dt*100:11.3f}% "
    print(row)

# ----------------------------------------------------------------------
print()
print("=" * 78)
print("TABLE D.  Cross-over rate: uncorrected dead-time bias == single-gate Poisson noise")
print("          n* = (tau^2 * T)^(-1/3)")
print("=" * 78)
for T in [0.01, 0.1, 1.0]:
    row = f"T = {T:5.2f} s : "
    for tau in taus:
        nstar = (tau**2 * T) ** (-1.0 / 3.0)
        row += f"tau={tau*1e9:4.0f}ns -> {nstar:8.3g} cps   "
    print(row)
    print()

# ----------------------------------------------------------------------
print("=" * 78)
print("TABLE E.  Sub-Poisson variance (Fano factor) of the RAW counts, type I")
print("          F = Var(N)/E(N) = (1 - m*tau)^2 = 1/(1+n*tau)^2")
print("=" * 78)
tau = 100e-9
print(f"{'n [cps]':>10} {'m*tau':>9} {'Fano F':>9} {'sigma_N/sqrt(N)':>17}")
for n in [1e4, 1e5, 5e5, 1e6, 2e6]:
    m1 = m_type1(n, tau)
    F = (1 - m1 * tau) ** 2
    print(f"{n:10.3g} {m1*tau:9.4f} {F:9.4f} {np.sqrt(F):17.4f}")

# ----------------------------------------------------------------------
print()
print("=" * 78)
print("TABLE F.  Two-source (two-lamp) tau determination: propagated uncertainty")
print("  tau ~= (m1 + m2 - m12) / (2 * m1 * m2)      [type I, no background]")
print("=" * 78)
def tau_two_source(m1, m2, m12):
    return (m1 + m2 - m12) / (2.0 * m1 * m2)

rng = np.random.default_rng(0)
for n1 in [1e5, 3e5, 1e6]:
    tau_true = 100e-9
    n2 = n1
    m1t = m_type1(n1, tau_true); m2t = m_type1(n2, tau_true)
    m12t = m_type1(n1 + n2, tau_true)
    for Ttot in [1.0, 10.0, 100.0]:
        # Monte-Carlo with sub-Poisson variance F=(1-m tau)^2
        reps = 20000
        def draw(mt):
            F = (1 - mt * tau_true) ** 2
            mean = mt * Ttot
            return rng.normal(mean, np.sqrt(mean * F), reps) / Ttot
        est = tau_two_source(draw(m1t), draw(m2t), draw(m12t))
        print(f"  n1=n2={n1:8.3g} cps, T_each={Ttot:6.1f} s -> "
              f"tau = {np.mean(est)*1e9:7.2f} +/- {np.std(est)*1e9:6.2f} ns "
              f"({np.std(est)/np.mean(est)*100:5.1f}%)")
    print()
