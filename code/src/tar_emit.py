#!/usr/bin/env python3
"""
Bottom-up tar (USTAR) emission with emit-time COMPUTED FIELDS (synthesized
attributes).

Two header fields are functions of the other bytes and cannot be produced by a
context-free grammar alone:
  * file_size  -- the octal byte-length of the entry's content, and
  * checksum   -- the octal sum of all 512 header bytes.
Fandango/ISLa enforce these with external constraints/generators; we instead
compute them BY CONSTRUCTION at emission time.

All *other* bytes are drawn from the tar grammar's own terminal productions
(the base layer of the bottom-up component library): file-name chars, octal
digits, content characters, uname/gname chars. Those terminal values are laid
into a correct 512-byte USTAR header at the standard offsets, and `fix_tar`
then writes the two computed fields. We never call Python's `tarfile` nor the
system `tar`/`bsdtar` to BUILD archives -- only the grammar's bytes plus two
integer fields we compute ourselves. (`bsdtar` is used solely as the external
validity ORACLE, elsewhere.)

USTAR header offsets (within each 512-byte block):
  name[0:100] mode[100:108] uid[108:116] gid[116:124] size[124:136]
  mtime[136:148] chksum[148:156] typeflag[156] linkname[157:257]
  magic[257:263]="ustar\\0" version[263:265]="00" uname[265:297] gname[297:329]
  devmajor[329:337] devminor[337:345] prefix[345:500] pad[500:512]
"""
import json, os, random

BLOCK = 512

# --------------------------------------------------------------------------- #
# terminal pools drawn straight from the (normalized) tar grammar productions
# --------------------------------------------------------------------------- #
def _terminals(g, nt):
    """Single-character literal alternatives of a terminal nonterminal."""
    out = []
    for alt in g["rules"][nt]:
        if len(alt) == 1 and "lit" in alt[0] and len(alt[0]["lit"]) == 1:
            out.append(alt[0]["lit"])
    return out

def tar_pools(grammar_path):
    g = json.load(open(grammar_path))
    return {
        "octal":   _terminals(g, "octal_digit"),
        "fnfirst": _terminals(g, "file_name_first_char"),
        "fnchar":  _terminals(g, "file_name_char"),
        "unfirst": _terminals(g, "uname_first_char"),
        "unchar":  _terminals(g, "uname_char"),
        "char":    _terminals(g, "character"),
    }

# --------------------------------------------------------------------------- #
# the two COMPUTED fields (synthesized attributes)
# --------------------------------------------------------------------------- #
def size_field(clen):
    """12-byte size field, octal value == clen. Format matches tar.fan exactly:
    '00000000' + ('1'|'0') + 2 octal digits + SPACE, so the archive both passes
    bsdtar and parses under the reference grammar. Valid for clen in [8,64]."""
    return b"00000000" + ("%03o" % clen).encode() + b" "

def _checksum(block512):
    """chksum[148:156] = '%06o\\0 ' of the sum of all 512 unsigned bytes with the
    checksum field itself taken as 8 ASCII spaces."""
    h = bytearray(block512)
    h[148:156] = b" " * 8
    total = sum(h)
    return ("%06o" % total).encode() + b"\x00 "

# --------------------------------------------------------------------------- #
# header assembly from grammar terminal values
# --------------------------------------------------------------------------- #
def _octal6(rng, pool):
    return bytes(ord(rng.choice(pool)) for _ in range(6))

def build_header(pools, rng, name, content_len):
    """Lay grammar terminal values into a 512-byte USTAR header. size is written
    now (computed from content_len); checksum is filled by fix_tar after the full
    block is laid out."""
    h = bytearray(b"\x00" * BLOCK)
    h[0:0 + min(len(name), 100)] = name.encode("latin-1")[:100]      # name[0:100]
    h[100:106] = _octal6(rng, pools["octal"]); h[106] = 0x20; h[107] = 0x00  # mode
    h[108:114] = _octal6(rng, pools["octal"]); h[114] = 0x20; h[115] = 0x00  # uid
    h[116:122] = _octal6(rng, pools["octal"]); h[122] = 0x20; h[123] = 0x00  # gid
    h[124:136] = size_field(content_len)                              # size (computed)
    h[136:147] = bytes(ord(rng.choice(pools["octal"])) for _ in range(11)); h[147] = 0x20  # mtime
    h[148:156] = b" " * 8                                             # chksum placeholder
    h[156] = ord("0")                                                 # typeflag regular
    # linkname[157:257] left NUL
    h[257:263] = b"ustar\x00"; h[263:265] = b"00"                     # magic + version
    for off in (265, 297):                                           # uname / gname (<=32)
        ln = rng.randint(1, 8)
        nm = bytes([ord(rng.choice(pools["unfirst"]))]) + \
             bytes(ord(rng.choice(pools["unchar"])) for _ in range(ln - 1))
        h[off:off + len(nm)] = nm
    h[329:335] = _octal6(rng, pools["octal"]); h[335] = 0x20; h[336] = 0x00  # devmajor
    h[337:343] = _octal6(rng, pools["octal"]); h[343] = 0x20; h[344] = 0x00  # devminor
    # prefix[345:500], pad[500:512] left NUL
    return bytes(h)

def _gen_name(pools, rng):
    ln = rng.randint(1, 12)
    return pools["fnfirst"][rng.randrange(len(pools["fnfirst"]))] + "".join(
        pools["fnchar"][rng.randrange(len(pools["fnchar"]))] for _ in range(ln - 1))

def emit_archive(pools, rng, n_entries=None):
    """One archive: for each entry, grammar-derived header + grammar-derived
    content padded to a 512 multiple. Content length in [8,64] (matches the
    grammar's file_size range constraint). fix_tar finalizes size+checksum."""
    if n_entries is None:
        n_entries = rng.randint(1, 3)
    parts, names = [], set()
    for _ in range(n_entries):
        name = _gen_name(pools, rng)
        while name in names:
            name = _gen_name(pools, rng)
        names.add(name)
        clen = rng.randint(8, 64)
        content = bytes(ord(rng.choice(pools["char"])) for _ in range(clen))
        parts.append(build_header(pools, rng, name, clen))
        parts.append(content + b"\x00" * ((-clen) % BLOCK))
    return b"".join(parts)

# --------------------------------------------------------------------------- #
# fix_tar: compute the functional fields over the emitted bytes
# --------------------------------------------------------------------------- #
def _is_zero_block(b):
    return not any(b)

def fix_tar(raw):
    """bytes -> bytes. For each 512-byte header block in `raw`: set size[124:136]
    from the actual following content length and recompute chksum[148:156] over
    the finished block, keeping two all-zero blocks at the end.

    The stream is walked header-by-header using the size field (written by the
    emitter from OUR content bytes) to locate each entry's content blocks. Both
    computed fields are derived purely from our own emitted bytes -- no tarfile,
    no system tar."""
    out = bytearray()
    i, N = 0, len(raw)
    while i + BLOCK <= N:
        block = raw[i:i + BLOCK]
        if _is_zero_block(block):
            break                                    # start of the zero trailer
        h = bytearray(block)
        fld = bytes(h[124:136]).split(b"\x00")[0].strip()
        clen = int(fld, 8) if fld else 0             # actual following content length
        h[124:136] = size_field(clen)                # (re)write computed size
        h[148:156] = _checksum(h)                    # recompute checksum
        out += h
        i += BLOCK
        cblocks = (clen + BLOCK - 1) // BLOCK
        out += raw[i:i + cblocks * BLOCK]            # pass content through unchanged
        i += cblocks * BLOCK
    out += b"\x00" * (BLOCK * 2)                      # two zero blocks
    return bytes(out)

# --------------------------------------------------------------------------- #
def emit_tar_strings(grammar_path, n, seed=0):
    """Emit n valid-by-construction tar archives as latin-1 strings (all bytes
    are < 128, so str.encode('utf-8') by the oracle round-trips the bytes)."""
    pools = tar_pools(grammar_path)
    rng = random.Random(seed)
    return [fix_tar(emit_archive(pools, rng)).decode("latin-1") for _ in range(n)]
