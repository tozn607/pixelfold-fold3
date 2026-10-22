# zygote_next kernel capability compatibility shim

Android 17's native app zygote (`/system/bin/zygote_next`) drops the inherited
capability bounding set by iterating over every capability that Android 17 user
space knows about (`0..40`, including `CAP_PERFMON`, `CAP_BPF` and
`CAP_CHECKPOINT_RESTORE`) and calling libcap's `cap_get_bound()` /
`cap_drop_bound()` for each one.

Those helpers are thin wrappers around `prctl(PR_CAPBSET_READ)` /
`prctl(PR_CAPBSET_DROP)`. On kernels whose `CAP_LAST_CAP` is lower than 40
(Linux 5.4, used by the Fold3, stops at `CAP_AUDIT_READ` = 37) the kernel
answers `EINVAL` for the unavailable capability numbers. The Rust zygote treats
any error from those helpers as fatal, so every child it forked died with
SIGABRT before it could attach to the ActivityManager:

```
thread 'main' panicked at zygote/src/child_process.rs:86:
Failed to check capability bound: GetCapBoundFailure(EINVAL)
```

The AOSP C++ zygote has the same loop but simply stops iterating on the first
`EINVAL`, so this shim restores that behaviour for the native zygote:

- `PR_CAPBSET_READ` for `cap > CAP_LAST_CAP` (37) reports `0` ("not in the
  bounding set"), so no drop is attempted for a capability the kernel does not
  implement.
- `PR_CAPBSET_DROP` for `cap > 37` succeeds as a no-op.
- Every other `prctl()` call is forwarded unchanged to libc.

It is installed as `/system/lib64/libzygote_cap_compat.so` and preloaded by the
`zygote_next` service only (`setenv LD_PRELOAD ...` in `zygote_next.rc`). To
rebuild:

```
rustc --edition 2024 --target aarch64-linux-android --crate-type cdylib \
      -C panic=abort -C opt-level=2 \
      -C linker=rust-lld -C linker-flavor=ld.lld \
      -o libzygote_cap_compat.so libzygote_cap_compat.rs
```
