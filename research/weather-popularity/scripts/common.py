import math, numpy as np, pandas as pd
WIN=100/110   # profit on a -110 win
BE=1/(1+WIN)  # 0.5238 break-even win rate
TEAM={'OAK':'LV','SD':'LAC','STL':'LA'}
def wilson(k,n,z=1.96):
    if n==0: return (None,None,None)
    p=k/n; d=1+z*z/n; c=(p+z*z/(2*n))/d; h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return (p,c-h,c+h)
def roi(wins,losses):
    n=wins+losses
    return None if n==0 else (wins*WIN-losses)/n
def roi_ci(wins,losses,z=1.96):
    """95% range for flat -110 ROI from the Wilson range on win rate."""
    n=wins+losses
    if n==0: return (None,None,None)
    p,lo,hi=wilson(wins,n,z)
    f=lambda q:(q*WIN-(1-q))
    return (f(p),f(lo),f(hi))
def rate_row(wins,losses,pushes=0):
    n=wins+losses
    p,lo,hi=wilson(wins,n)
    r,rl,rh=roi_ci(wins,losses)
    rd=lambda x:None if x is None else round(float(x),4)
    return dict(n=int(n),wins=int(wins),pushes=int(pushes),rate=rd(p),low=rd(lo),high=rd(hi),roi=rd(r),roiLow=rd(rl),roiHigh=rd(rh))
def boot_mean(x,reps=4000,seed=7):
    x=np.asarray(x,float); x=x[~np.isnan(x)]
    if len(x)==0: return dict(n=0,mean=None,low=None,high=None)
    rng=np.random.default_rng(seed)
    m=[x[rng.integers(0,len(x),len(x))].mean() for _ in range(reps)]
    return dict(n=int(len(x)),mean=round(float(x.mean()),3),low=round(float(np.percentile(m,2.5)),3),high=round(float(np.percentile(m,97.5)),3))
