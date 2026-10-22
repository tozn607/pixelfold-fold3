#![no_std]

//! Kernel capability compatibility shim for Android 17's native app zygote
//! (`zygote_next`) running on kernels older than 5.9.
//!
//! Android 17 user space (the `cap` Rust crate, built on top of libcap) knows
//! about every capability up to `CAP_CHECKPOINT_RESTORE` (40). `zygote_next`
//! drops the inherited capability bounding set by iterating over the
//! complement of `SpawnParams.cap_bound` and calling, for each capability,
//! `cap_get_bound()` -> `prctl(PR_CAPBSET_READ, cap)` and then
//! `cap_drop_bound()` -> `prctl(PR_CAPBSET_DROP, cap)`.
//!
//! On kernels where `CAP_LAST_CAP` is smaller (37 on Linux 5.4, i.e.
//! `CAP_AUDIT_READ`), `prctl()` returns `EINVAL` for capability numbers above
//! the kernel maximum. The Rust zygote treats any error from those helpers as
//! fatal:
//!
//!   thread 'main' panicked at zygote/src/child_process.rs:86:
//!   Failed to check capability bound: GetCapBoundFailure(EINVAL)
//!
//! and every child it forks (all native services, e.g. Chromium's
//! `NativeOnlySandboxedProcessService`) dies with SIGABRT before it is able to
//! attach to the ActivityManager.
//!
//! The AOSP C++ zygote tolerates the same `EINVAL` (it simply stops iterating),
//! so this shim restores that behaviour: capabilities the running kernel does
//! not implement are reported as "not in the bounding set" (so no drop is
//! attempted) and a drop request for them succeeds as a no-op. Every other
//! prctl() call is forwarded to libc unchanged.

use core::ffi::{c_char, c_int, c_ulong, c_void};

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { exit_group(134) }
}

unsafe extern "C" {
    fn dlsym(handle: *mut c_void, symbol: *const c_char) -> *mut c_void;
}

const RTLD_NEXT: *mut c_void = usize::MAX as *mut c_void;

const PR_CAPBSET_READ: c_int = 23;
const PR_CAPBSET_DROP: c_int = 24;

/// Linux 5.4 stops at CAP_AUDIT_READ (37). Anything above is not implemented
/// by the kernel and must be treated as absent.
const CAP_LAST_CAP_LEGACY: c_ulong = 37;

type PrctlFn = unsafe extern "C" fn(c_int, c_ulong, c_ulong, c_ulong, c_ulong) -> c_int;

static mut REAL_PRCTL: Option<PrctlFn> = None;

unsafe fn real_prctl() -> Option<PrctlFn> {
    let cached = core::ptr::read(&raw const REAL_PRCTL);
    if cached.is_some() {
        return cached;
    }
    let sym = dlsym(RTLD_NEXT, c"prctl".as_ptr());
    if sym.is_null() {
        return None;
    }
    let f: PrctlFn = core::mem::transmute::<*mut c_void, PrctlFn>(sym);
    core::ptr::write(&raw mut REAL_PRCTL, Some(f));
    Some(f)
}

unsafe fn syscall1(nr: usize, a: usize) -> isize {
    let ret: isize;
    core::arch::asm!(
        "svc 0",
        in("x8") nr,
        inout("x0") a => ret,
        lateout("x1") _,
        lateout("x2") _,
        lateout("x3") _,
        lateout("x4") _,
        lateout("x5") _,
        lateout("x6") _,
        lateout("x7") _,
        lateout("x16") _,
        lateout("x17") _,
    );
    ret
}

unsafe fn exit_group(code: i32) -> ! {
    syscall1(94, code as usize);
    loop {}
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn prctl(
    option: c_int,
    arg2: c_ulong,
    arg3: c_ulong,
    arg4: c_ulong,
    arg5: c_ulong,
) -> c_int {
    if arg2 > CAP_LAST_CAP_LEGACY && (option == PR_CAPBSET_READ || option == PR_CAPBSET_DROP) {
        return 0;
    }
    match real_prctl() {
        Some(f) => f(option, arg2, arg3, arg4, arg5),
        None => -1,
    }
}

/// Referenced by the unwinding tables of the static libcore copy even with
/// panic=abort; provide it so the library has no unresolved symbols of its own.
#[unsafe(no_mangle)]
pub extern "C" fn rust_eh_personality() {}
