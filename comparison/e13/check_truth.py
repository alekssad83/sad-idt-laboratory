"""E13: decides separation for the base tables by the general definition, with extreme rays in fractions.
Usage: python check_truth.py BASE.tsv E13_TABLES.tsv"""
import csv,sys
from fractions import Fraction as F
from itertools import combinations
from collections import Counter,defaultdict
def rank(M):
    M=[list(map(F,r)) for r in M]; r=0
    for c in range(len(M[0]) if M else 0):
        p=next((i for i in range(r,len(M)) if M[i][c]),None)
        if p is None: continue
        M[r],M[p]=M[p],M[r]
        for i in range(len(M)):
            if i!=r and M[i][c]:
                q=M[i][c]/M[r][c]; M[i]=[a-q*b for a,b in zip(M[i],M[r])]
        r+=1
    return r
def null1(M,n):
    # direction of a one-dimensional null space
    M=[list(map(F,r)) for r in M]; piv=[]; r=0
    for c in range(n):
        p=next((i for i in range(r,len(M)) if M[i][c]),None)
        if p is None: continue
        M[r],M[p]=M[p],M[r]; M[r]=[a/M[r][c] for a in M[r]]
        for i in range(len(M)):
            if i!=r and M[i][c]: q=M[i][c]; M[i]=[a-q*b for a,b in zip(M[i],M[r])]
        piv.append(c); r+=1
    free=[c for c in range(n) if c not in piv]
    if len(free)!=1: return None
    v=[F(0)]*n; v[free[0]]=F(1)
    for i,c in enumerate(piv): v[c]=-M[i][free[0]]
    return v
def separated(eq,ge,n):
    """is there v != 0 with eq v = 0, ge v >= 0 and ge v not all 0? (design has full rank): test all extreme rays of the cone"""
    rows=[tuple(r) for r in dict.fromkeys(map(tuple,ge))]; eq=[list(r) for r in dict.fromkeys(map(tuple,eq))]
    need=n-1-rank(eq) if eq else n-1
    if need<0: return False
    for S in combinations(rows,need):
        v=null1(eq+[list(r) for r in S],n)
        if v is None: continue
        for s in (1,-1):
            m=[s*sum(a*b for a,b in zip(r,v)) for r in rows]
            if all(x>=0 for x in m) and any(m): return True
    return False
truth={}
for x in csv.DictReader(open(sys.argv[1]),delimiter='\t'):
    t=list(map(int,x['t'].split(','))); y=list(map(int,x['y'].split(','))); g=list(map(int,x['g'].split(','))) if x['kind']=='group' else None
    X=[[1,a]+([g[i]] if g else []) for i,a in enumerate(t)]; n=len(X[0]); assert rank(X)==n
    if x['kind']=='binomial': s=separated([],[r if k else [-c for c in r] for r,k in zip(X,y)],n)
    else: s=separated([r for r,k in zip(X,y) if k>0],[[-c for c in r] for r,k in zip(X,y) if k==0],n)
    truth[x['kind'],x['separated'],x['table']]=s
    assert s==(x['separated']=='TRUE'),x
print('truth confirmed by exact cone test for',len(truth),'base tables',Counter(truth.values()))
R=list(csv.DictReader(open(sys.argv[2]),delimiter='\t')); miss=defaultdict(int); fa=0; own=0
for r in R:
    s=truth[r['kind'],r['separated'],r['table']]; o=r['outcome']=='TRUE'; k=(float(r['tol']),float(r['origin']))
    if s and not o: miss[k]+=1
    if o and not s: fa+=1
    if float(r['origin'])==0: assert o==s; own+=1
O=sorted({k[1] for k in miss}|{0,2026,6e4})
for tol in (1e-4,1e-5,1e-6,1e-7,1e-8,1e-10): print(tol,[miss[tol,o] for o in O],sum(miss[tol,o] for o in O))
print('origins',O,'false alarms',fa,'| package itself agrees with the truth at origin 0:',own,'of',own)
print('silent at 1e-4:',sum(1 for r in R if r['separated']=='TRUE' and r['outcome']=='FALSE' and float(r['tol'])==1e-4 and float(r['size'])>=1e-7))
