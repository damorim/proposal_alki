#!/bin/bash
set -e
cd ~
rm -rf ~/heldout && mkdir -p ~/heldout && cd ~/heldout
V=13.3.0
echo "[`date +%T`] downloading gcc-$V"
wget -q https://ftp.gnu.org/gnu/gcc/gcc-$V/gcc-$V.tar.xz
tar xf gcc-$V.tar.xz
cd gcc-$V
echo "[`date +%T`] download_prerequisites"
./contrib/download_prerequisites >prereq.log 2>&1
cd ~/heldout && mkdir -p build && cd build
echo "[`date +%T`] configure (coverage)"
~/heldout/gcc-$V/configure --enable-languages=c --disable-bootstrap --enable-coverage \
  --disable-multilib --disable-libsanitizer --disable-nls --without-isl >conf.log 2>&1
echo "[`date +%T`] building all-gcc -j200"
make -j200 all-gcc >make.log 2>&1
echo "[`date +%T`] BUILD DONE xgcc=$(ls ~/heldout/build/gcc/xgcc 2>&1) gcno=$(find ~/heldout/build -name '*.gcno'|wc -l)"
echo DONE > ~/heldout/BUILD_DONE
