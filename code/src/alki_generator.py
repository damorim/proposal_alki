#!/usr/bin/env python3
"""Alki UB-free generation, v5: v3's range-attribute + liveness discipline EXTENDED with the
bug-triggering features the 144-bug reproduction benchmark showed v3 lacked, while staying provably
UB-free and terminating. Added over v3 (int-only):
  * typed scalars  : int/unsigned/char/short/long + unsigned forms (narrow-type promotion &
                     truncation is 72% of clang wrong-code triggers)
  * double arith   : FP ops folded into the checksum via comparisons only (no FP->int UB)
  * varied loops   : signed up, unsigned up, signed down induction (SCEV/IndVar/vectorizer patterns)
  * small struct   : by-value struct passed to a helper (SROA / layout bugs)
  * uint vectors   : __attribute__((vector_size(16))) unsigned elementwise ops (SLP/DAGCombiner/
                     vectorizer bugs -- the bulk of our new clang signals); unsigned => defined wrap
Every integer value carries a [lo,hi] range; operations reduce operands so there is no signed
overflow, no div-by-0, no shift-past-width, no OOB. A value assigned into a narrower typed variable
is tracked at that type's full range afterward (the stored value lands there), keeping guards sound.
All state folds into one unsigned FNV checksum. gen_ubfree(rng) -> C program (signature as v3)."""
import random, sys

INT_MAX = 2147483647; INT_MIN = -2147483648
CAP = 30000; REDMOD = CAP + 1; SINK = "sink"
# Narrow types promote to *signed* int in arithmetic, so their max value squared must fit in int.
# `unsigned char` (<=255) and signed char/short (<=32767) are safe; `unsigned short` (<=65535) is NOT
# -- a negative reduced value assigned to it wraps to ~65k, and v*v then overflows signed int -- so
# it is excluded. `unsigned` (full width) promotes to unsigned int (defined wrap), always safe.
ITYPES = {"int": (-CAP, CAP), "unsigned": (0, CAP), "char": (-128, 127),
          "unsigned char": (0, 255), "short": (-30000, 30000), "long": (-CAP, CAP)}

class Sc:
    def __init__(self, rng):
        self.rng = rng
        self.vars = {}      # name -> [lo,hi]
        self.vtype = {}     # name -> C type
        self.arrs = {}      # name -> (size, [lo,hi])
        self.dvars = []; self.vecs = []
        self.n = 0; self.idx = None; self.idxrange = (0, 0)
    def fresh(self, p):
        self.n += 1; return "%s%d" % (p, self.n)

def _reduce(code, lo, hi):
    # UNCONDITIONAL wrap: _reduce is only ever applied to compound _bin results, so emitting an
    # explicit % 30001 on each one forces every runtime value to <= CAP. Then no +/-/* of two
    # operands can overflow int (CAP*CAP < INT_MAX), making UB-freedom a construction guarantee
    # independent of range-tracking precision (a conditional reduce leaked when a stored value's
    # tracked range underestimated its runtime magnitude).
    return "((%s) %% %d)" % (code, REDMOD), -CAP, CAP

def leaf(sc, depth):
    rng = sc.rng; r = rng.random()
    if sc.idx is not None and r < 0.22:
        return sc.idx, sc.idxrange[0], sc.idxrange[1]
    if sc.vars and r < 0.6:
        v = rng.choice(list(sc.vars)); lo, hi = sc.vars[v]; return v, lo, hi
    if sc.arrs and r < 0.8:
        a = rng.choice(list(sc.arrs)); n, (lo, hi) = sc.arrs[a]
        ic, _, _ = gexpr(sc, depth + 2)
        return "%s[(unsigned)(%s) %% %d]" % (a, ic, n), lo, hi
    k = rng.randint(-CAP, CAP); return str(k), k, k

def _bin(op, ac, al, ah, bc, bl, bh):
    # every arithmetic result is _reduce()'d back into [-CAP,CAP], so no value ever exceeds CAP and
    # a later +/-/* of two <=CAP operands can never overflow int (CAP*CAP < INT_MAX). This closes a
    # latent range-tracking leak (the overflow branches used to return an un-reduced wide range).
    if op == "+":
        lo, hi = al + bl, ah + bh
        if lo >= INT_MIN and hi <= INT_MAX: return _reduce("(%s + %s)" % (ac, bc), lo, hi)
        ac, al, ah = _reduce(ac, al, ah); bc, bl, bh = _reduce(bc, bl, bh)
        return _reduce("(%s + %s)" % (ac, bc), al + bl, ah + bh)
    if op == "-":
        lo, hi = al - bh, ah - bl
        if lo >= INT_MIN and hi <= INT_MAX: return _reduce("(%s - %s)" % (ac, bc), lo, hi)
        ac, al, ah = _reduce(ac, al, ah); bc, bl, bh = _reduce(bc, bl, bh)
        return _reduce("(%s - %s)" % (ac, bc), al - bh, ah - bl)
    if op == "*":
        cs = [al*bl, al*bh, ah*bl, ah*bh]; lo, hi = min(cs), max(cs)
        if lo >= INT_MIN and hi <= INT_MAX: return _reduce("(%s * %s)" % (ac, bc), lo, hi)
        ac, al, ah = _reduce(ac, al, ah); bc, bl, bh = _reduce(bc, bl, bh)
        cs = [al*bl, al*bh, ah*bl, ah*bh]; return _reduce("(%s * %s)" % (ac, bc), min(cs), max(cs))
    if op == "/":
        d = "(((%s) & 0x3fff) + 1)" % bc
        return _reduce("(%s / %s)" % (ac, d), min(al, 0), max(ah, 0))
    if op == "%":
        d = "(((%s) & 0x3fff) + 1)" % bc
        return _reduce("(%s %% %s)" % (ac, d), (-16383 if al < 0 else 0), 16383)
    if op == "<<":
        return _reduce("(((%s) & 0xff) << ((%s) & 3))" % (ac, bc), 0, 2040)
    if op == ">>":
        # mask to 15 bits (not 31): a negative operand must not become a ~2^31 value that then
        # feeds a multiply. Result is then _reduce()'d like every other arithmetic op.
        return _reduce("(((%s) & 0x7fff) >> ((%s) & 7))" % (ac, bc), 0, 32767)
    return _reduce("(((%s) & 0x7fff) %s ((%s) & 0x7fff))" % (ac, op, bc), 0, 32767)

def gexpr(sc, depth=0):
    rng = sc.rng
    if depth >= 3 or rng.random() < 0.4:
        return leaf(sc, depth)
    ac, al, ah = gexpr(sc, depth + 1); bc, bl, bh = gexpr(sc, depth + 1)
    op = rng.choice(["+", "-", "*", "/", "/", "%", "%", "<<", ">>", "&", "|", "^", "?"])
    if op == "?":
        cc, cl, ch = gexpr(sc, depth + 1)
        rel = rng.choice(["<", ">", "<=", ">=", "==", "!="])
        return "((%s %s %s) ? (%s) : (%s))" % (ac, rel, bc, ac, cc), min(al, cl), max(ah, ch)
    return _bin(op, ac, al, ah, bc, bl, bh)

def _combine(sc, old_code, old_lo, old_hi):
    op = sc.rng.choice(["+", "-", "*"]); ec, el, eh = gexpr(sc)
    code, lo, hi = _bin(op, old_code, old_lo, old_hi, ec, el, eh)
    return _reduce(code, lo, hi)

def _assign_range(sc, v):
    """After assigning into typed var v, its stored value is in the type's range."""
    sc.vars[v] = list(ITYPES[sc.vtype[v]])

def gdexpr(sc, depth=0):
    rng = sc.rng
    if depth >= 2 or not sc.dvars or rng.random() < 0.5:
        if sc.dvars and rng.random() < 0.6:
            return rng.choice(sc.dvars)
        return "%d.%01d" % (rng.randint(-50, 50), rng.randint(0, 9))
    a = gdexpr(sc, depth + 1); b = gdexpr(sc, depth + 1)
    if rng.random() < 0.3:
        return "(%s > %s ? %s : %s)" % (a, b, a, b)        # max/select (fabs-select class)
    return "(%s %s %s)" % (a, rng.choice(["+", "-", "*"]), b)

def _join_range(r1, r2):
    return [min(r1[0], r2[0]), max(r1[1], r2[1])]

def gen_ubfree(rng):
    sc = Sc(rng); decls, body, typedefs, gdecls = [], [], [], []
    # file-scope globals: 62/63 bug reproducers keep state in globals (defeats SSA/escape/IPA ->
    # exposes memory/alias/range opt bugs). UB-free: same reduce discipline + init as locals.
    for _ in range(rng.randint(2, 5)):
        gty = rng.choice(["int", "unsigned", "long"]); gv = sc.fresh("g")
        glo, ghi = ITYPES[gty]; gk = rng.randint(glo, ghi)
        sc.vars[gv] = [gk, gk]; sc.vtype[gv] = gty; gdecls.append("static %s %s = %d;" % (gty, gv, gk))
    for _ in range(rng.randint(8, 16)):
        ty = rng.choice(list(ITYPES)); v = sc.fresh("v")
        tlo, thi = ITYPES[ty]; k = rng.randint(tlo, thi)
        sc.vars[v] = [k, k]; sc.vtype[v] = ty; decls.append("%s %s = %d;" % (ty, v, k))
    for _ in range(rng.randint(4, 8)):
        a = sc.fresh("ar"); n = rng.choice([8, 16, 32, 64])
        sc.arrs[a] = (n, [0, 0]); decls.append("int %s[%d] = {0};" % (a, n))
    if rng.random() < 0.7:
        for _ in range(rng.randint(2, 5)):
            d = sc.fresh("d"); sc.dvars.append(d)
            decls.append("double %s = %d.%01d;" % (d, rng.randint(-40, 40), rng.randint(0, 9)))
    if rng.random() < 0.7:
        lanes = rng.choice([4, 8, 16])
        el = {4: "unsigned", 8: "unsigned short", 16: "unsigned char"}[lanes]
        typedefs.append("typedef %s vec_t __attribute__((vector_size(16)));" % el)
        vn = sc.fresh("vec")
        decls.append("vec_t %s = {%s};" % (vn, ", ".join(str(rng.randint(0, 200)) for _ in range(lanes))))
        sc.vecs.append((vn, lanes))
    want_struct = rng.random() < 0.6
    if want_struct:
        typedefs.append("struct S { int a; short b; unsigned char c; long d; unsigned e:5; int f:4; };")
        decls.append("struct S st = {%d, %d, %d, %d, %du, %d};" % (rng.randint(-CAP, CAP),
                     rng.randint(-30000, 30000), rng.randint(0, 255), rng.randint(-CAP, CAP),
                     rng.randint(0, 31), rng.randint(-8, 7)))

    want_union = rng.random() < 0.6
    if want_union:                                     # defined type-punning (strict-aliasing/TBAA)
        typedefs.append("union U { unsigned u; float f; int i; };")
        decls.append("union U un; un.u = %uu;" % rng.randint(0, 2000000000))

    decls.append("unsigned fx = 0;")                   # shared folded accumulator for added features
    want_i128 = rng.random() < 0.6
    if want_i128:
        decls.append("unsigned __int128 wu = 0;")      # wide integer (double-word codegen)
    want_cplx = rng.random() < 0.6
    if want_cplx:
        decls.append("_Complex double cz = 0;")        # complex arithmetic (tree-complex)
    want_goto = rng.random() < 0.6                      # back-edge via goto (irreducible-ish CFG)
    want_str = rng.random() < 0.6                        # string builtins (optimize-strlen)
    if want_str:
        decls.append("char sb[32]; char sb2[32];")
    want_va = rng.random() < 0.5                         # varargs (ipa/stdarg lowering)
    want_ptr = rng.random() < 0.6                        # pointers / may-alias (strict-aliasing/pta/dse)
    want_rec = rng.random() < 0.6                        # recursion (-> tailcall)
    want_icf = rng.random() < 0.6                        # duplicate helper (-> ipa-icf)
    want_loop = rng.random() < 0.8                       # O3-attributed loop fn (-> vectorizer/if-conv/predcom/interchange)
    want_mem = rng.random() < 0.7                        # O3-attributed memory/alias fn (-> sccvn/structalias/alias/dse)
    want_rich = rng.random() < 0.8                       # O3 complex control+memory fn (-> loop-im/sccvn/structalias/cfgrtl/bb-reorder/tree-cfg)
    want_opt = rng.choice(["O1", "O2", "O3", "Os", "O2,unroll-loops", "O3"])  # per-fn optimize (-> options-save)
    want_nip = rng.random() < 0.7      # noipa value fn (40/63 reproducers use noipa/noinline: IPA isolation exposes opt bugs)
    want_bnd = rng.random() < 0.85     # boundary/large-constant arithmetic (25/63 specific-const); UB-free via unsigned wrap / {0,1} mul
    want_nloop = rng.random() < 0.7    # noipa nested loops over GLOBAL arrays w/ dependent updates (vectorizer/loop-dependence family; pr115869/pr105771)

    for _ in range(rng.randint(28, 45)):
        k = rng.random()
        if sc.vars and k < 0.40:
            v = rng.choice(list(sc.vars))
            if rng.random() < 0.55:
                code, lo, hi = _combine(sc, v, sc.vars[v][0], sc.vars[v][1])
            else:
                code, lo, hi = gexpr(sc)
            body.append("%s = %s;" % (v, code)); _assign_range(sc, v)
        elif sc.arrs and k < 0.62:
            a = rng.choice(list(sc.arrs)); n, rr = sc.arrs[a]; i = sc.fresh("i")
            sc.idx = i; sc.idxrange = (0, n - 1)
            elem = "%s[%s]" % (a, i); code, lo, hi = _combine(sc, elem, rr[0], rr[1])
            sc.idx = None; sc.arrs[a] = (n, _join_range(rr, [lo, hi]))
            style = rng.randint(0, 2)
            if style == 0:
                body.append("for (int %s = 0; %s < %d; %s++) %s[%s] = %s;" % (i, i, n, i, a, i, code))
            elif style == 1:
                body.append("for (unsigned %s = 0; %s < %du; %s += 1u) %s[%s] = %s;" % (i, i, n, i, a, i, code))
            else:
                body.append("for (int %s = %d; %s >= 0; %s--) %s[%s] = %s;" % (i, n - 1, i, i, a, i, code))
        elif sc.vecs and k < 0.74:
            vn, lanes = rng.choice(sc.vecs)
            op = rng.choice(["+", "-", "*", "&", "|", "^"]); c = rng.randint(1, 200)
            body.append("%s = (%s %s %d) + (%s >> 1);" % (vn, vn, op, c, vn))   # unsigned: defined wrap
        elif sc.dvars and k < 0.84:
            d = rng.choice(sc.dvars); body.append("%s = %s;" % (d, gdexpr(sc)))
        elif sc.vars and k < 0.90:
            v = rng.choice(list(sc.vars))
            cs = " ".join("case %d: fx += %du; break;" % (i, __import__("random").Random(0).randint(1,9)) for i in range(4))
            body.append("switch ((int)((%s) & 7)) { case 0: fx += 1u; break; case 1: fx += 4u; break; case 2: fx += 7u; break; default: fx += (unsigned)aux_g((int)((%s) & 1023)); }" % (v, v))
        elif sc.vars and k < 0.95:
            v = rng.choice(list(sc.vars)); w = sc.fresh("wi")
            body.append("{ int %s = (int)((%s) & 31); while (%s > 0) { fx += (unsigned)(%s * 3); %s--; } }" % (w, v, w, w, w))
        elif sc.vars:
            v = rng.choice(list(sc.vars)); cc, _, _ = gexpr(sc)
            code, lo, hi = _combine(sc, v, sc.vars[v][0], sc.vars[v][1])
            body.append("if ((%s) & 1) %s = %s;" % (cc, v, code)); _assign_range(sc, v)

    if want_struct and sc.vars:                        # exercise bitfields with range-safe writes
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        body.append("st.e = (unsigned)(%s) & 31u; st.f = (int)((%s) & 7) - 4;" % (v1, v2))
    if want_union and sc.vars:                          # write .u, read .i: defined type-pun
        v = rng.choice(list(sc.vars)); body.append("un.u = (unsigned)(%s);" % v)
    if want_i128 and sc.vars:                           # unsigned 128-bit: defined wrap, no overflow
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        body.append("wu = (unsigned __int128)(unsigned)(%s) * 2654435761u + (unsigned)(%s);" % (v1, v2))
        body.append("fx += (unsigned)wu + (unsigned)(wu >> 64);")
    if want_cplx and sc.vars:                           # bounded operands -> no inf/nan
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        body.append("cz = (double)(%s) + (double)(%s) * 1.0i; cz = cz * cz - cz;" % (v1, v2))
        body.append("fx += (__real__ cz > 0.0) + 2u*(__imag__ cz > 0.0) + 4u*(__real__ cz == __real__ cz);")
    if want_goto and sc.vars:                           # terminating back-edge (gi in [0,7])
        lbl = sc.fresh("L"); v = rng.choice(list(sc.vars))
        body.append("{ int gi = (int)((%s) & 7); %s: fx += 3u; if (--gi > 0) goto %s; }" % (v, lbl, lbl))
    if want_str and sc.vars:                             # in-bounds, null-terminated -> UB-free
        v = rng.choice(list(sc.vars))
        body.append("__builtin_memset(sb, 'A', 31); sb[31] = 0; sb[((unsigned)(%s)) & 15] = 0;" % v)
        body.append("__builtin_memcpy(sb2, sb, 32); fx += (unsigned)__builtin_strlen(sb) + (unsigned)sb2[0];")
    if want_va and sc.vars:                              # 3 int args match the format -> UB-free
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars)); v3 = rng.choice(list(sc.vars))
        body.append("fx += (unsigned)vsum_g(3, (int)(%s), (int)(%s), (int)(%s));" % (v1, v2, v3))
    if want_ptr and sc.arrs and sc.vars:                 # pointers into a valid array; may-alias store/load
        a = rng.choice(list(sc.arrs)); n = sc.arrs[a][0]
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        body.append("{ int *p = &%s[0]; int *q = &%s[((unsigned)(%s)) %% %d]; *p = (int)((%s) & 1023); "
                     "*q = *p + 1; fx += (unsigned)(*p + *q); }" % (a, a, v1, n, v2))
    if want_rec and sc.vars:                             # bounded recursion (-> tailcall)
        v = rng.choice(list(sc.vars)); body.append("fx += (unsigned)rec_g((int)((%s) & 63));" % v)
    if rng.random() < 0.6 and sc.vars:                   # clean vectorizable loop (-> tree-vectorizer)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        va = sc.fresh("vk"); vb = sc.fresh("vk"); vo = sc.fresh("vk")
        body.append("{ int %s[32], %s[32], %s[32]; for (int i=0;i<32;i++){ %s[i]=(int)((%s)&1023); %s[i]=(int)((%s)&1023); } "
                     "for (int i=0;i<32;i++) %s[i] = %s[i] + %s[i]*2; for (int i=0;i<32;i++) fx += (unsigned)%s[i]; }"
                     % (va, vb, vo, va, v1, vb, v2, vo, va, vb, vo))
    if rng.random() < 0.6 and sc.vars:                   # nested 2-D loops (-> loop-interchange/predcom/distribution)
        v1 = rng.choice(list(sc.vars)); mt = sc.fresh("mt")
        body.append("{ int %s[8][8]; for (int i=0;i<8;i++) for (int j=0;j<8;j++) %s[i][j]=(int)(((%s)+i*j)&1023); "
                     "for (int i=0;i<8;i++) for (int j=0;j<8;j++) fx += (unsigned)%s[i][j]; }" % (mt, mt, v1, mt))
    if rng.random() < 0.6 and sc.vars:                   # long double + math builtins (-> reg-stack/mode-switch/call-cdce)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars)); ld = sc.fresh("ld"); dm = sc.fresh("dm")
        body.append("{ long double %s = (long double)((%s)&255) + 0.5L; %s = __builtin_sqrtl(%s<0?-%s:%s) + __builtin_sinl(%s) + __builtin_cosl(%s); "
                     "fx += (unsigned)((%s > 0.0L) + 2u*(%s < 1e9L) + 4u*(%s == %s)); "
                     "double %s = (double)((%s)&255) + 0.25; %s = __builtin_sqrt(%s) + __builtin_log(%s*%s+1) + __builtin_exp(%s*0.01) + __builtin_pow(%s,2.0); "
                     "fx += (unsigned)((%s > 0.0) + 2u*(%s == %s)); }"
                     % (ld, v1, ld, ld, ld, ld, ld, ld, ld, ld, ld, ld, dm, v2, dm, dm, dm, dm, dm, dm, dm, dm, dm))
    if sc.vars and len(sc.vars) >= 2 and rng.random() < 0.8:   # multi-width arithmetic + conversions (-> insn-* tables)
        vv = list(sc.vars); a = rng.choice(vv); b = rng.choice(vv); c = rng.choice(vv); d = rng.choice(vv)
        body.append("{ char mc=(char)((%s)&127); short ms=(short)((%s)&0x7fff); long ml=(long)((%s)&0xffff); long long mll=(long long)((%s)&0xffff)*3; "
                     "mc=(char)(((int)mc+(int)ms)&127); ms=(short)(((int)ms*3+(int)ml)&0x7fff); mll=(mll+mc)&0xffffff; "
                     "fx += (unsigned)(unsigned char)mc + (unsigned)(unsigned short)ms + (unsigned)(mll & 0xffff); }" % (a, b, c, d))
    if sc.vars and rng.random() < 0.6:                        # if-convertible loop (-> tree-if-conv)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars)); t = sc.fresh("ic")
        body.append("{ int %s[32]; for (int i=0;i<32;i++) %s[i] = (((%s)+i)&1) ? (int)(((%s)+i)&1023) : (int)(((%s)-i)&1023); "
                     "for (int i=0;i<32;i++) fx += (unsigned)%s[i]; }" % (t, t, v1, v2, v1, t))
    if sc.vars and rng.random() < 0.6:                        # predictive commoning (-> tree-predcom)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars)); t = sc.fresh("pc")
        body.append("{ int %s[32]; %s[0]=(int)((%s)&1023); for (int i=1;i<32;i++) %s[i]=(int)((%s[i-1]+((%s)&15))&0x7fff); "
                     "for (int i=0;i<32;i++) fx += (unsigned)%s[i]; }" % (t, t, v1, t, t, v2, t))
    if sc.vars and rng.random() < 0.6:                        # column-major inner -> loop interchange
        v1 = rng.choice(list(sc.vars)); t = sc.fresh("ix")
        body.append("{ int %s[8][8]; for (int j=0;j<8;j++) for (int i=0;i<8;i++) %s[i][j]=(int)(((%s)+i+j)&1023); "
                     "for (int i=0;i<8;i++) for (int j=0;j<8;j++) fx += (unsigned)%s[i][j]; }" % (t, t, v1, t))
    if sc.vars and len(sc.vars) >= 2 and rng.random() < 0.6:   # loop-invariant motion (-> tree-ssa-loop-im)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars)); t = sc.fresh("li")
        body.append("{ int %s[32]; int inv=(int)(((%s)*(%s))&1023); for (int i=0;i<32;i++) %s[i]=(int)((inv+i)&0x7fff); "
                     "for (int i=0;i<32;i++) fx += (unsigned)%s[i]; }" % (t, v1, v2, t, t))
    if want_icf and sc.vars:                                  # call the duplicate helper (-> ipa-icf)
        v = rng.choice(list(sc.vars)); body.append("fx += (unsigned)aux2_g((int)((%s) & 1023));" % v)
    if want_loop and sc.vars:                                 # call the O3 loop fn (-> vectorizer/if-conv/predcom/interchange)
        v = rng.choice(list(sc.vars)); body.append("fx += (unsigned)loop_g((int)((%s) & 1023));" % v)
    if want_mem and sc.vars:                                  # call the O3 memory fn (-> sccvn/structalias/alias/dse)
        v = rng.choice(list(sc.vars)); body.append("fx += (unsigned)mem_g((int)((%s) & 1023));" % v)
    if want_rich and sc.vars:                                 # call the O3 complex control+memory fn
        v = rng.choice(list(sc.vars)); body.append("fx += (unsigned)rich_g((int)((%s) & 1023));" % v)
    if sc.vars and rng.random() < 0.85:                       # bit/byte builtins (-> insn-* popcnt/bsr/bsf/bswap)
        v = rng.choice(list(sc.vars)); w = rng.choice(list(sc.vars))
        body.append("{ unsigned bz = (unsigned)(%s) | 1u; unsigned ro = (bz << 7) | (bz >> 25); int ov=0, ov2=0; "
                     "(void)__builtin_add_overflow((int)(bz & 0xffff), 5, &ov); (void)__builtin_mul_overflow((int)(bz & 255), 7, &ov2); "
                     "fx += (unsigned)__builtin_popcount(bz) + (unsigned)__builtin_clz(bz) + (unsigned)__builtin_ctz(bz) + __builtin_bswap32(bz) "
                     "+ (unsigned)__builtin_ffs((int)bz) + (unsigned)__builtin_clrsb((int)bz) + ro + (unsigned)ov + (unsigned)ov2 "
                     "+ (unsigned)__builtin_parity((unsigned)(%s)); }" % (v, w))
    if sc.vars and rng.random() < 0.7:                        # atomics (-> atomic insns)
        v = rng.choice(list(sc.vars))
        body.append("{ int at = (int)((%s)&1023); __atomic_fetch_add(&at, 5, __ATOMIC_SEQ_CST); __atomic_fetch_xor(&at, 3, __ATOMIC_SEQ_CST); "
                     "fx += (unsigned)__atomic_load_n(&at, __ATOMIC_SEQ_CST); }" % v)
    if sc.vars and rng.random() < 0.6:                        # interleave long double (x87) + float (SSE) -> mode-switching
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        body.append("{ long double lx=(long double)((%s)&255)+1.0L; float fy=(float)((%s)&255)+1.0f; lx=lx*1.5L+2.0L; fy=fy*0.5f+1.0f; "
                     "lx+=(long double)fy; fy+=(float)(lx*0.001L); fx += (unsigned)((lx>0.0L)+2u*(fy>0.0f)+4u*(lx==lx)); }" % (v1, v2))

    if want_nip and sc.vars:                                 # noipa value fn result folded (IPA isolation -> opt bugs)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))
        body.append("fx += (unsigned)nip_g((int)(%s), (int)(%s));" % (v1, v2))
    if want_nloop and sc.vars and len(sc.vars) >= 3:         # noipa nested loops over global arrays (vectorizer/loop-dependence)
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars)); v3 = rng.choice(list(sc.vars))
        body.append("fx += nloop_g((int)(%s), (int)(%s), (int)(%s));" % (v1, v2, v3))
    if want_bnd and sc.vars:                                 # large/boundary UNSIGNED consts (defined wrap) -> fold-const/VRP/combine
        v = rng.choice(list(sc.vars))
        body.append("{ unsigned uq = (unsigned)(%s); uq = uq * 2654435761u + 0x9e3779b9u; uq = (uq << 13) | (uq >> 19); "
                     "uq ^= 0xffffffffu; uq -= 2147483648u; fx += uq; }" % v)
    if want_bnd and sc.vars and len(sc.vars) >= 2:           # INT_MAX * {0,1} boundary (SLSR/overflow-assumption class); UB-free
        v1 = rng.choice(list(sc.vars)); v2 = rng.choice(list(sc.vars))   # bx,by in {0,1} -> products in {0,INT_MAX}, diff in [-INT_MAX,INT_MAX]
        body.append("{ int bx = (int)((%s) & 1); int by = (int)((%s) & 1); int r = 2147483647 * bx - 2147483647 * by; "
                     "fx += (unsigned)(r >= 0) + 2u*(unsigned)(r < 0) + 4u*(unsigned)(r == 2147483647); }" % (v1, v2))
    if want_bnd and sc.vars:                                 # INT_MAX / INT_MIN boundary comparisons (VRP/range)
        v = rng.choice(list(sc.vars))
        body.append("{ int bv = (int)(%s); fx += (unsigned)(bv == 2147483647) + 2u*(unsigned)(bv == (-2147483647-1)) + 4u*(unsigned)(bv > 0); }" % v)

    chk = ["unsigned %s = 2166136261u;" % SINK]
    for v in sc.vars:
        chk.append("%s = %s * 16777619u + (unsigned)%s;" % (SINK, SINK, v))
    for a, (n, _) in sc.arrs.items():
        i = sc.fresh("c")
        chk.append("for (int %s = 0; %s < %d; %s++) %s = %s * 16777619u + (unsigned)%s[%s];"
                   % (i, i, n, i, SINK, SINK, a, i))
    for (vn, lanes) in sc.vecs:
        for L in range(lanes):
            chk.append("%s = %s * 16777619u + (unsigned)%s[%d];" % (SINK, SINK, vn, L))
    for d in sc.dvars:
        chk.append("%s = %s * 16777619u + (%s > 0.0) + 2u*(%s < -5.0) + 4u*(%s == %s);"
                   % (SINK, SINK, d, d, d, d))
    if want_struct:
        chk.append("%s = fold_s(%s, st);" % (SINK, SINK))
    if want_union:
        chk.append("%s = %s * 16777619u + un.i;" % (SINK, SINK))   # read as int: type-pun, always defined
    chk.append("%s = %s * 16777619u + fx;" % (SINK, SINK))         # fold the added-feature accumulator
    head = "#include <stdio.h>\n" + "".join(t + "\n" for t in typedefs) + "".join(g + "\n" for g in gdecls)
    if want_struct:
        head += ("unsigned fold_s(unsigned s, struct S p){\n"
                 "  return s*16777619u + (unsigned)p.a + (unsigned)p.b + p.c + (unsigned)p.d"
                 " + (unsigned)p.e + (unsigned)p.f;\n}\n")
    head += ("static int aux_g(int x){\n"
             "  int s = 0; int b = x & 15;\n"
             "  for (int i = 0; i < b; i++) {\n"
             "    if (i & 1) s += i * 3; else s -= (i ^ (x & 7));\n"
             "    switch (i & 3) { case 0: s += 1; break; case 1: s ^= 2; break; case 2: s -= 1; break; default: s += (i & 1); }\n"
             "    while (s > 100000) s -= 50000;\n"
             "  }\n"
             "  return s;\n}\n")
    if want_icf:                                           # byte-identical to aux_g -> ipa-icf merges them
        head += ("static int aux2_g(int x){\n"
                 "  int s = 0; int b = x & 15;\n"
                 "  for (int i = 0; i < b; i++) {\n"
                 "    if (i & 1) s += i * 3; else s -= (i ^ (x & 7));\n"
                 "    switch (i & 3) { case 0: s += 1; break; case 1: s ^= 2; break; case 2: s -= 1; break; default: s += (i & 1); }\n"
                 "    while (s > 100000) s -= 50000;\n"
                 "  }\n"
                 "  return s;\n}\n")
    if want_rec:
        head += ('__attribute__((optimize("%s"))) static int rec_g(int n){ if (n <= 0) return 0; return (n & 255) + rec_g(n - 1); }\n' % want_opt)
    if want_loop:
        # compiled at -O3 so the loop optimizers actually run (vectorize/if-conv/predcom/interchange/distribution).
        # all values bounded, all indices in range -> UB-free.
        head += ('__attribute__((optimize("O3"))) static int loop_g(int sd){\n'
                 "  int a[64], b[64], c[64], m[8][8]; int s = 0;\n"
                 "  for (int i=0;i<64;i++){ a[i]=(sd+i)&1023; b[i]=(sd*2-i)&1023; }\n"
                 "  for (int i=0;i<64;i++) c[i] = a[i]*b[i] + ((a[i]&1) ? a[i] : b[i]);\n"      # vectorizable + if-conv
                 "  for (int i=1;i<64;i++) a[i] = (a[i-1] + c[i]) & 32767;\n"                    # predictive commoning
                 "  for (int j=0;j<8;j++) for (int i=0;i<8;i++) m[i][j] = (sd + i*j) & 1023;\n"  # loop interchange
                 "  int big[16][16]; for (int i=0;i<16;i++) for (int j=0;j<16;j++) big[i][j]=(sd+i-j)&1023;\n"
                 "  for (int j=0;j<16;j++) for (int i=0;i<16;i++) s += big[i][j];\n"                    # column-major read -> interchange
                 "  for (int i=0;i<64;i++) s += a[i] + c[i];\n"
                 "  for (int i=0;i<8;i++) for (int j=0;j<8;j++) s += m[i][j];\n"
                 "  return s & 1073741823;\n}\n")
    if want_mem:
        # O3 memory fn: may-alias pointers, store/load chains, dead store -> sccvn/structalias/alias/dse.
        # all indices in [0,31], values bounded -> UB-free.
        head += ('__attribute__((optimize("O3"))) static int mem_g(int sd){\n'
                 "  int buf[32]; int *p = buf; int *q = buf + (sd & 15); int s = 0;\n"
                 "  for (int i=0;i<32;i++) buf[i] = (sd + i) & 1023;\n"
                 "  *p = 5; *q = *p + 1;\n"                                            # may-alias store/load
                 "  for (int i=0;i<31;i++) { buf[i] = (buf[i+1] + 2) & 1023; s += buf[i]; }\n"  # store/load chain
                 "  buf[0] = 1; buf[0] = 2;\n"                                          # dead store -> dse
                 "  return (s + buf[0] + *q) & 1073741823;\n}\n")
    if want_rich:
        # O3 complex control+memory: nested loops, multi-way branches, cross-array deps, long SSA chains
        # -> loop-im / sccvn / structalias / dom-opts / cfgrtl / bb-reorder / tree-cfg. All bounded -> UB-free.
        head += ('__attribute__((optimize("O3"))) static int rich_g(int sd){\n'
                 "  int x[32], y[32]; int s = 0, t = sd & 1023;\n"
                 "  for (int i=0;i<32;i++){ x[i]=(t+i)&1023; y[i]=(t*2-i)&1023; t=(t+x[i])&1023; }\n"
                 "  for (int i=0;i<32;i++){\n"
                 "    if (x[i] > y[i]) { s += x[i]; if (x[i] & 2) s -= y[i]; else s += 1; }\n"
                 "    else { s += y[i]; while (s > 100000) s -= 50000; }\n"
                 "    for (int j=0;j<4;j++) s = (s + x[(i+j)&31]) & 8388607;\n"
                 "  }\n"
                 "  int *pp = x; for (int i=0;i<16;i++){ pp[i] = (pp[i] + pp[i+16]) & 1023; s += pp[i]; }\n"
                 "  return s & 1073741823;\n}\n")
    if want_nip:                                           # noipa isolates this fn from IPA -> exposes mid/back-end opt bugs
        head += ('__attribute__((noipa)) static int nip_g(int x, int y){\n'
                 "  int t = (x & 1023) + (y & 1023); t = t * 3 - (x & 255);\n"
                 "  unsigned u = (unsigned)x * 2654435761u + 0x9e3779b9u; u ^= u >> 15; u += (unsigned)y;\n"
                 "  return (int)(((unsigned)t + u) & 0x3fffffffu);\n}\n")
    if want_nloop:                                         # noipa + nested loops over GLOBAL arrays w/ dependent updates
        # UB-free: all indices masked into range (&63 / &7), bounded trip counts (<=4, <=32), unsigned wrap defined,
        # static arrays zero-init then filled. Isolates the vectorizer/loop-dependence pass in a noipa fn over globals.
        head += ("static unsigned garr[64];\n"
                 "static unsigned garr2[8][64];\n"
                 '__attribute__((noipa)) static unsigned nloop_g(int m, int n, int d){\n'
                 "  for (int i=0;i<8;i++) for (int k=0;k<64;k++) garr2[i][k] = (unsigned)(k*7 + i*13 + 1);\n"
                 "  for (int k=0;k<64;k++) garr[k] = (unsigned)k;\n"
                 "  int mm=(m&3)+1, nn=(n&31)+1, dd=(d&7);\n"
                 "  for (int f=0; f<mm; f++)\n"
                 "    for (int i=0; i<nn; i++)\n"
                 "      for (int k=0; k+dd < nn; k++)\n"
                 "        garr[(k+dd)&63] = garr[(k+dd)&63]*3u + garr2[i&7][k&63] + (unsigned)f;\n"
                 "  unsigned s=0; for (int k=0;k<64;k++) s = s*31u + garr[k];\n"
                 "  return s;\n}\n")
    if want_va:
        head += ("static int vsum_g(int n, ...){\n"
                 "  __builtin_va_list ap; __builtin_va_start(ap, n); int s = 0;\n"
                 "  for (int i = 0; i < n; i++) s += __builtin_va_arg(ap, int);\n"
                 "  __builtin_va_end(ap); return s;\n}\n")
    chk.append('printf("%%u\\n", %s);' % SINK)
    return head + "int main(void){\n  " + "\n  ".join(decls + body + chk) + "\n  return 0;\n}\n"

def gen_gloop(rng):
    """GENERAL loop-carried-dependence stencil, designed from the PATTERN (loop-opt wrong-code triggers),
    NOT from any specific reproducer: randomized nest depth (2-3), per-loop induction direction, stencil
    offsets and coefficients, element operation, and an optional loop-invariant conditional (unswitching
    opportunity). This generalizes the two hand-written stencils to the whole loop-dependence family.
    UB-free by construction: unsigned element type (defined wrap); a 256-element array with base offset
    128 and |coeff|<=2 over <=3 loop vars each <8 keeps every index in [86,170], strictly inside the
    array -- bounded by the loop TRIP COUNTS (not masked), so the raw data-dependence the loop optimizers
    analyze is preserved. Folds the whole array into one printed sink."""
    SZ = 256; B0 = 128
    K = lambda a, b: rng.randint(a, b)
    nlev = rng.choice([2, 2, 3])
    vs = ["i", "j", "k"][:nlev]
    bnds = [K(2, 8) for _ in range(nlev)]
    loops = []
    for v, bn in zip(vs, bnds):
        if rng.random() < 0.5:
            loops.append("for (int %s=0; %s<%d; %s++)" % (v, v, bn, v))
        else:
            loops.append("for (int %s=%d; %s>=0; %s--)" % (v, bn - 1, v, v))
    def idx():
        terms = [str(B0)]
        for v in vs:
            c = K(-2, 2)
            if c:
                terms.append("%d*%s" % (c, v))
        return "(" + " + ".join(terms).replace("+ -", "- ") + ")"
    c1 = K(2, 5); opc = rng.choice(["+", "-"]); addv = rng.choice(vs)
    SELF = idx()                            # SAME index for the A write and the A read: a loop-carried
                                            # self-dependence (the essence of these stencils), with a random affine shape
    stmt = "A[%s] = A[%s]*%uu %s B[%s] + (unsigned)%s;" % (SELF, SELF, c1, opc, idx(), addv)
    if rng.random() < 0.6:                 # loop-invariant-ish conditional -> loop-unswitching opportunity
        cm = rng.choice([1, 3, 7])
        alt = "A[%s] = A[%s]*%uu + %uu;" % (SELF, SELF, K(2, 4), K(1, 9))
        stmt = "if (B[%s] & %uu) { %s } else { %s }" % (idx(), cm, stmt, alt)
    nest = " ".join(loops) + " {\n    " + stmt + "\n  }"
    return ("#include <stdio.h>\n"
            "static unsigned A[%d];\nstatic unsigned B[%d];\n" % (SZ, SZ) +
            "__attribute__((noipa)) static void foo(void){\n  " + nest + "\n}\n"
            "int main(void){\n"
            "  for (int x=0;x<%d;x++){ A[x]=(unsigned)(x*%d+1); B[x]=(unsigned)(x*%d+%d); }\n"
            % (SZ, K(1, 9), K(1, 9), K(1, 99)) +
            "  foo();\n"
            "  unsigned s=2166136261u; for (int x=0;x<%d;x++) s=s*31u+A[x];\n" % SZ +
            "  printf(\"%%u\\n\", s); return 0;\n}\n")

def gen_focused(rng):
    """Small, reproducer-shaped program isolating ONE bug-trigger family. Every family is UB-free by
    construction (unsigned defined-wrap, trip-count-bounded indices) and folds into one printed sink.
    No reproducer is copied: the gloop family is a GENERAL loop-dependence stencil (designed from the
    pattern, random parameters), not a memorized bug."""
    # one rich grammar of UB-free construct families; the loop-stencil families reproduce known
    # loop-optimization bug classes (constructive reach), gloop adds general loop diversity.
    fam = rng.choice(["nloop", "pstencil", "gloop", "fold", "slsr", "indvar", "dse"])
    if fam == "gloop":
        return gen_gloop(rng)
    K = lambda a, b: rng.randint(a, b)
    if fam == "nloop":                                   # stencil: nested loops over global array, offset self-dependent index
        # UB-free WITHOUT masking the index: with nf,ni,nj in [1,7] the loop vars i,j are in [0,6], so the
        # stencil index i-j+8 lies in [2,14] (strictly inside a[16]) and B[i][f] stays inside B[8][64].
        # Keeping the raw a[i-j+8] expression preserves the exact data-dependence pattern the vectorizer/
        # dependence passes analyze (the masked form changed it). Constants are random -> a general instance.
        return ("#include <stdio.h>\n"
                "static unsigned a[16];\nstatic unsigned B[8][64];\n"
                "__attribute__((noipa)) static void foo(int nf, int ni, int nj){\n"
                "  for (int f=0; f<nf; f++) for (int i=0; i<ni; i++) for (int j=0; j<nj; j++)\n"
                "    a[i-j+8] = a[i-j+8]*%uu + B[i][f];\n}\n"
                "int main(void){\n"
                "  for (int i=0;i<8;i++) for (int x=0;x<64;x++) B[i][x]=(unsigned)(x*%d+i*%d+1);\n"
                "  for (int x=0;x<16;x++) a[x]=(unsigned)x;\n"
                "  foo(%d,%d,%d);\n"
                "  unsigned s=2166136261u; for (int x=0;x<16;x++) s=s*31u+a[x];\n"
                "  printf(\"%%u\\n\", s); return 0;\n}\n"
                % (K(2, 5), K(1, 13), K(1, 13), K(1, 7), K(1, 7), K(1, 7)))
    if fam == "fold":                                    # chained unary-minus of unsigned comparisons (fold-const/VRP)
        n = K(2, 4); steps = []
        prev = "o"
        for i in range(n):
            op = rng.choice(["==", "!=", "<", ">", "<=", ">="])
            c = rng.choice(["0u", "1u", "%uu" % K(2, 4000000000), "0xffffffffu", "2147483648u"])
            steps.append("  unsigned t%d = -(unsigned)(%s %s %s);" % (i, prev, op, c)); prev = "t%d" % i
        return ("#include <stdio.h>\n"
                "__attribute__((noipa)) static unsigned foo(unsigned o){\n"
                + "\n".join(steps) + "\n  return %s;\n}\n" % prev +
                "int main(void){ printf(\"%%u\\n\", foo(%uu) + foo(%uu)); return 0; }\n" % (K(0, 4000000000), K(0, 10)))
    if fam == "slsr":                                    # INT_MAX*{0,1} strength-reduction/overflow-assumption
        return ("#include <stdio.h>\n"
                "static int a=%d, b=%d, c;\n"
                "__attribute__((noipa)) static int foo(void){\n"
                "  int ba = a & 1, bb = b & 1;\n"
                "  c = 2147483647 * bb - 2147483647 * ba;\n"
                "  return (b & 1) - 2147483647 * ba;\n}\n"
                "int main(void){ int r = foo(); printf(\"%%d %%d\\n\", c, r >= -2147483647); return 0; }\n"
                % (K(0, 1), K(0, 1)))
    if fam == "indvar":                                  # bounded loop induction with unsigned boundary accumulation (SCEV/IndVar)
        return ("#include <stdio.h>\n"
                "static int g;\n"
                "__attribute__((noipa)) static unsigned foo(int n){\n"
                "  unsigned d = %uu; int e = %d;\n"
                "  for (g=0; g < (n&7)+1; g++) { e = (e & 0x3fffffff) + 4; d = d * 2654435761u - (unsigned)(e & 255); }\n"
                "  return d;\n}\n"
                "int main(void){ printf(\"%%u %%d\\n\", foo(%d), g); return 0; }\n"
                % (K(0, 4000000000), K(0, 1000000), K(1, 20)))
    if fam == "pstencil":                                # pointer-struct stencil with offset self-dependence (pr105771 family)
        # UB-free: m<=7, n in [2,32], d in [0,7]; loop guard k+d<n<=32 keeps p[k+d] (and p[k], k<n-d) inside P[32].
        # unsigned .v arithmetic = defined wrap. Keeps the raw p[k+d]/p[k] offset-dependence the loop passes analyze.
        return ("#include <stdio.h>\n"
                "struct st { unsigned v; };\nstatic struct st P[32];\n"
                "__attribute__((noipa)) static void f(struct st *p, int m, int n, int d){\n"
                "  for (int i=0; i<m; i++) for (int k=0; k+d < n; k++)\n"
                "    p[k+d].v = p[k+d].v*%uu + p[k].v + (unsigned)i;\n}\n"
                "int main(void){\n"
                "  for (int j=0;j<32;j++) P[j].v = (unsigned)j + 1;\n"
                "  f(P, %d, %d, %d);\n"
                "  unsigned s=2166136261u; for (int j=0;j<32;j++) s=s*31u+P[j].v;\n"
                "  printf(\"%%u\\n\", s); return 0;\n}\n"
                % (K(2, 5), K(1, 7), K(2, 32), K(0, 7)))
    # dse: noipa stores into a global struct through a pointer; caller reads back (DSE/alias, no restrict UB)
    return ("#include <stdio.h>\n"
            "struct T { int v; int w; };\nstatic struct T gt[4];\n"
            "__attribute__((noipa)) static void f(struct T *p, int i){\n"
            "  p[i&3].v = %d; p[i&3].w = p[i&3].v + 1; p[i&3].v = %d;\n}\n"
            "int main(void){\n"
            "  for (int i=0;i<4;i++){ gt[i].v = i; gt[i].w = i*2; }\n"
            "  f(gt, %d);\n"
            "  unsigned s=2166136261u; for (int i=0;i<4;i++) s = s*31u + (unsigned)gt[i].v + (unsigned)gt[i].w;\n"
            "  printf(\"%%u\\n\", s); return 0;\n}\n"
            % (K(1, 1000), K(1, 1000), K(0, 3)))

def generate(rng):
    # ~45% focused (small, reproducer-shaped, isolates one trigger family), else the full feature generator.
    # Both are 100% valid / UB-free / live by construction; the mix lowers mean size and raises per-bug reachability.
    if rng.random() < 0.45:
        return gen_focused(rng)
    return gen_ubfree(rng)

if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    sys.stdout.write(generate(random.Random(seed)))
