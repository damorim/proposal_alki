# RQ3 held-out compiler generality (plan precommitment; rigor gate)
The real-C generator was coverage-tuned against gcc-11.4. Held-out target = a FRESH
--enable-coverage build of gcc-13.3.0 (never used for tuning), built on fas10 (~/heldout/build,
588 .gcno). Same source-aware driver (cov_srcaware.py), N=2000 valid/tool, -O3.

Because each compiler has its OWN line denominator, we compare WITHIN-compiler tool standing, not
absolute percentages (a dev-set artifact would show Alki's RELATIVE standing collapse on the unseen
compiler). Metric: total source-aware (source_file,line) covered.

| target            | alki    | metamut | yarpgen | alki/metamut | alki/yarpgen | back alki/yarpgen |
|-------------------|---------|---------|---------|--------------|--------------|-------------------|
| gcc-11.4 (dev)    | 261247  | 334521  | 246189  | 0.781        | 1.061        | 1.030             |
| gcc-13 (held-out) | 266114  | 344632  | 261900  | 0.772        | 1.016        | 1.019             |

CONCLUSION: ranking (MetaMut > Alki > YARPGen) and ratios are PRESERVED on the unseen gcc-13. Alki's
coverage standing is NOT a gcc-11.4 development-target artifact; it generalizes to a compiler version the
generator was never tuned against. Alki stays above the generative baseline YARPGen (incl. in the back
end) and below the curated-corpus mutator MetaMut on both compilers.
