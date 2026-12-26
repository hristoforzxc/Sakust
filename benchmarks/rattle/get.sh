#!/usr/bin/env bash
# Run in a disposable checkout on Linux. Pin both the archive and the
# independently reproduced stage-5 compiler before executing any code.
set -euo pipefail
archive='rattle-3237c1496-x86_64-linux.tar.zst'
url="https://github.com/CS21B043/rattle-bench/releases/download/rattle-3237c1496/$archive"
curl --retry 4 --fail --location --silent --show-error "$url" -o "$archive"
echo "05c736b843a8db2713e532f3c047bb35ba4d3f7d05e24341dc5c36dc4b74af8d  $archive" | sha256sum -c -
# Extract only the compiler as bytes. Do not unpack the surrounding archive.
member=$(tar --zstd -tf "$archive" | grep -E '(^|/)rattle$')
tar --zstd -xOf "$archive" -- "$member" > rattle-bin
echo 'f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  rattle-bin' | sha256sum -c -
chmod 755 rattle-bin
