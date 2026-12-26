#!/usr/bin/env bash
# Split the upstream bootstrap at the MIR and stage 1 boundaries for standard CI runners.
# Run inside a disposable clone of anthropics/rattle, under the rattle/ directory.
set -euo pipefail
[[ $(git rev-parse HEAD) = 3237c1496bb7566637d2bacf51c67d8c984d4e56 ]]
grep -qw avx2 /proc/cpuinfo
free -h
df -h .
source bootstrap/steps.sh
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
export CARGO_NET_RETRY=6
mkdir -p build/stage{1..5}
install_tools() {
  (cd ../antt && rustup target add x86_64-unknown-linux-musl && rustc --version)
}
# The reference compiler reuses finished modules in its WORK directory on restart.
# Stop the first job before assembly. The next one runs the original script in full.
case "$1" in
  translate)
    install_tools
    # The upstream notice collector makes a fresh scratch crate for each
    # dependency. Seed it from the very same lock file as the build: yanked
    # releases such as serde_core 1.0.229 can only be resolved from a lock.
    sed -i '/^  manifest=$(cargo metadata/i\  install -m 644 Cargo.lock "$work/fetch"' bootstrap/notices.sh
    grep -FB1 'manifest=$(cargo metadata' bootstrap/notices.sh | grep -Fq 'install -m 644 Cargo.lock'
    bootstrap/notices.sh
    test -s build/notices/README.md
    git restore -- bootstrap/notices.sh
    build_antt
    generate_sources
    bootstrap/mounts/generate.sh
    driver=reference/stage0/stage0.sh
    grep -Fqx '"$here/../../bootstrap/assemble.sh" made' "$driver"
    sed -i '/assemble[.]sh" made$/i exit 0' "$driver"
    grep -FB1 '"$here/../../bootstrap/assemble.sh" made' "$driver" | grep -qx 'exit 0'
    compile_with_antt build/stage1/bootstrap
    test -s build/stage1/bootstrap.work/src/Whole.antt
    tar --zstd -cf ../../mir.tar.zst build/cargo/release/antt build/notices \
        build/compiler build/stage1/bootstrap.work
    ;;
  assemble)
    tar --zstd -xf ../../mir.tar.zst
    bootstrap/mounts/generate.sh
    compile_with_antt build/stage1/bootstrap
    test -x build/stage1/bootstrap
    tar --zstd -cf ../../bootstrap.tar.zst build/notices build/stage1/bootstrap
    ;;
  self-host)
    install_tools
    tar --zstd -xf ../../bootstrap.tar.zst
    # Cargo's image build is offline. Recreate its dependencies in this job.
    build_antt
    generate_sources
    bootstrap/mounts/generate.sh
    compile_with_prover build/stage1/bootstrap build/stage2
    build_image
    link build/stage1/bootstrap build/stage2 rattle --image "$image"
    optimize build/stage2/rattle build/stage3
    link build/stage2/rattle build/stage3 rattle --image "$image"
    for stage in 4 5; do
      echo "Stage $stage"
      optimize build/stage$((stage - 1))/rattle build/stage$stage -O3 --profile compiler/cli/rattle/profile.txt
      link build/stage$((stage - 1))/rattle build/stage$stage rattle --image "$image"
    done
    diff --recursive --brief build/stage4 build/stage5
    install build/stage5/rattle build/rattle
    sha256sum build/rattle | tee build/SHA256SUMS
    echo "::notice title=Rattle stage 4 matches stage 5::$(cat build/SHA256SUMS)"
    git rev-parse HEAD > build/COMMIT
    tar --zstd -cf ../../compiler.tar.zst build/notices build/COMMIT build/SHA256SUMS build/rattle
    ;;
  *) exit 2 ;;
esac
