#!/usr/bin/env bash
# Provide a compiler, the checkout of anthropics/rattle, a Rust-dialect
# source file, and a destination. Build the standard library in this process.
set -euo pipefail
compiler=$(realpath -e "$1")
upstream=$(realpath -e "$2")
source=$(realpath -e "$3")
output=$(realpath -m "$4")
[[ $(git -C "$upstream" rev-parse HEAD) = 3237c1496bb7566637d2bacf51c67d8c984d4e56 ]]
grep -qw avx2 /proc/cpuinfo
cd "$upstream/rattle"
"$compiler" build --unproved -O3 --crate-name history --output "$output" \
    --library-crates core,os,access,heap,global,alloc,std \
    core=library/core/src/lib.rt \
    os=library/os/src/lib.rt,core \
    access=library/access/src/lib.rt,core,os \
    heap=library/heap/src/lib.rt,core,access,os \
    global=library/global/src/lib.rt,core \
    alloc=library/alloc/src/lib.rt,core,global \
    std=library/std/src/lib.rt,core,access,alloc,global,heap,os \
    "history=$source,core,std"
sha256sum "$compiler" "$source" "$output"
