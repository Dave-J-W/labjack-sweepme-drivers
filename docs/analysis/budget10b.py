import numpy as np
from scipy.special import lambertw

def m_over_n(n,tau,g): return np.exp(-n*tau)+g*n*tau          # type II + gain
def m_t1(n,tau):       return 1.0/(1.0+n*tau)                 # type I
def inv2(m,tau):
    x=-m*tau
    return np.nan if x<=-1/np.e else float(np.real(-lambertw(x,0))/tau)
def inv1(m,tau):       return m/(1-m*tau) if m*tau<1 else np.nan

def err(n,c,tau_used,corrected=True):
    if c['kind']==1:
        m=n*m_t1(n,c['tau'])
        if not corrected: return m/n-1
        nh=inv1(m,tau_used)
    else:
        m=n*m_over_n(n,c['tau'],c['g'])
        if not corrected: return m/n-1
        nh=inv2(m,tau_used)
    return np.nan if not np.isfinite(nh) else nh/n-1

def first_crossing(target,c,tau_used,corrected=True,nmax=3e7):
    grid=np.logspace(2,np.log10(nmax),4000)
    for n in grid:
        e=err(n,c,tau_used,corrected)
        if not np.isfinite(e): return n, True      # hit ambiguity first
        if abs(e)>=target: return n, False
    return np.nan, False

CH={
 "A  H8259 -> T7":         dict(kind=1,tau=67e-9, lo=55e-9, hi=80e-9, g=0.0,  cap=1.0e6),
 "B  R7154 -> 590A":       dict(kind=2,tau=1.1e-6,lo=0.8e-6,hi=2.2e-6,g=0.15, cap=1.0e5),
 "C  R7154 -> 9302 (fut.)":dict(kind=1,tau=130e-9,lo=115e-9,hi=145e-9,g=0.0,  cap=7.0e5),
}
print("="*100)
print("TRUE RATE [cps] AT WHICH THE REPORTED VALUE IS WRONG BY 1% / 10%")
print("  'uncorrected' = report the raw measured rate")
print("  'corrected'   = apply the shipped dead-time model; worst edge of the tau band")
print("="*100)
hdr=f"{'chain':25s} {'tau':>9} {'dt/t':>6} | {'UNCORR 1%':>10} {'UNCORR 10%':>11} | {'CORR 1%':>10} {'CORR 10%':>11} | {'gain':>6}"
print(hdr); print("-"*100)
for name,c in CH.items():
    u1,_=first_crossing(0.01,c,c['tau'],False)
    u10,_=first_crossing(0.10,c,c['tau'],False)
    r1=[];r10=[];amb=False
    for tu in (c['lo'],c['hi']):
        a,f1=first_crossing(0.01,c,tu); b,f2=first_crossing(0.10,c,tu)
        r1.append(a); r10.append(b); amb|= (f1 or f2)
    g10 = (min(r10)/u10) if np.isfinite(u10) else np.nan
    tag = "  <-- ambiguity reached before 10% error" if amb else ""
    print(f"{name:25s} {c['tau']*1e9:8.0f}n {(c['hi']-c['lo'])/2/c['tau']*100:5.0f}% |"
          f" {u1:10.4g} {u10:11.4g} | {min(r1):10.4g} {min(r10):11.4g} | {g10:5.1f}x{tag}")
print("\n'gain' = how much extra true rate the correction buys you before you hit 10% error.")

print()
print("="*100)
print("CHANNEL B, side by side.  Report the raw rate, or correct it?")
print("  tau_true = 1.1 us, unmodelled pile-up gain g = 0.15")
print("="*100)
c=CH["B  R7154 -> 590A"]
print(f"{'true n':>8} {'measured':>10} {'duty':>6} || {'RAW  err':>9} || "
      f"{'CORR best':>10} {'CORR worst':>11} {'CORR range':>22}")
for n in [3e3,1e4,2e4,3e4,4e4,6e4,8e4,1e5,1.5e5,2e5]:
    m=n*m_over_n(n,c['tau'],c['g'])
    e_un=err(n,c,c['tau'],False)
    es=[err(n,c,tu) for tu in (c['lo'],c['tau'],c['hi'])]
    fin=[x for x in es if np.isfinite(x)]
    best=min(fin,key=abs); worst=max(fin,key=abs)
    rng=("AMBIGUOUS" if len(fin)<3 else f"{min(es)*100:+.1f}% .. {max(es)*100:+.1f}%")
    print(f"{n:8.3g} {m:10.5g} {n*3e-6*100:5.0f}% || {e_un*100:+8.1f}% || "
          f"{best*100:+9.1f}% {worst*100:+10.1f}% {rng:>22}")

print()
print("Where channel B's CORRECTED value is 10% wrong, per tau edge:")
for tu,lab in [(c['lo'],'tau_used = 0.8 us'),(c['tau'],'tau_used = 1.1 us (exact)'),
               (c['hi'],'tau_used = 2.2 us')]:
    r,amb=first_crossing(0.10,c,tu)
    note=" (ambiguity guard fires first)" if amb else ""
    print(f"   {lab:28s} n = {r:9.4g} cps   duty {r*3e-6*100:3.0f}%{note}")
print("\nSensitivity to the unknown pile-up gain coefficient g (worst tau edge):")
for g in [0.0,0.03,0.15,0.30]:
    cc=dict(c); cc['g']=g
    rs=[first_crossing(0.10,cc,tu)[0] for tu in (cc['lo'],cc['hi'])]
    print(f"   g = {g:4.2f}  ->  10% at n = {min(rs):9.4g} cps")

print()
print("="*100)
print("BREAK-EVEN: how well must tau be known before correcting BEATS not correcting?")
print("  (channel B, paralyzable; compare the true rate at which each reaches 10% error)")
print("="*100)
c=CH["B  R7154 -> 590A"]
u10,_=first_crossing(0.10,c,c['tau'],False)
print(f"  uncorrected reaches 10% at n = {u10:.4g} cps")
print(f"{'dtau/tau':>9} {'tau_used worst edge':>20} {'corrected 10% at':>18} {'verdict':>12}")
for rel in [0.05,0.10,0.15,0.20,0.25,0.30,0.40,0.64]:
    cc=dict(c); cc['lo']=c['tau']*(1-rel); cc['hi']=c['tau']*(1+rel)
    rs=[first_crossing(0.10,cc,tu)[0] for tu in (cc['lo'],cc['hi'])]
    r=min(rs)
    print(f"{rel*100:8.0f}% {cc['hi']*1e6:19.2f}u {r:18.4g} "
          f"{'correction helps' if r>u10 else 'correction HURTS':>12}")
