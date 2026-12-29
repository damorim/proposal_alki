# RQ3 source-aware (source_file, line) overlap recompute (plan precommitment; reviewer concern #3)
Driver: cov_srcaware.py (instrumented gcc-11.4 ~/gccbuild_cov on fas09; N=2000 valid programs/tool, -O3).
Key = (source-file basename, line), NOT (object, line): lines from different source files cannot collide.

## Alki vs MetaMut (X=Alki contained in MetaMut)
| stage  | |Alki| | Alki in MetaMut | MetaMut in Alki | Jaccard |
|--------|--------|-----------------|------------------|---------|
| front  | 19958  | 93.9%           | 58.2%            | 56.1%   |
| middle | 112877 | 94.4%           | 76.4%            | 73.1%   |
| back   | 56604  | **97.6%**       | 76.4%            | 75.0%   |
| ALL    | 261247 | 96.1%           | 75.0%            | 72.8%   |

CONCLUSION: the directional near-containment HOLDS source-aware. Back-end Alki-in-MetaMut = 97.6%
(object-aware basis reported 97.1% in the draft -> CONFIRMED, slightly stronger). MetaMut keeps an
exclusive tail (Alki reaches 76.4% of MetaMut's back-end lines). Same asymmetry in middle/front.

## Alki vs YARPGen (X=Alki)
back: Alki-in-YARPGen 91.6%, YARPGen-in-Alki 93.3%, Jaccard 86.0% (more symmetric than vs MetaMut).

Note: N=2000 (vs the headline 3,000-program gcov -n runs) and stage boundaries are the driver's regex
partition, so absolute counts are not identical to Fig.4; the ROBUSTNESS conclusion (directional
near-containment survives a source-aware key) is the point.
