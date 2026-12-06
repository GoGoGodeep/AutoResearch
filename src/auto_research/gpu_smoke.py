"""Real CUDA smoke test using the NVIDIA driver API (no CUDA toolkit needed).

Runs a PTX vector-add kernel on the GPU and verifies the result. This is a
hardware/driver test, not a model benchmark.
"""
from __future__ import annotations

import ctypes
import time
from typing import Any

PTX = b"""
.version 8.7
.target sm_120
.address_size 64

.visible .entry vector_add(
    .param .u64 pa,
    .param .u64 pb,
    .param .u64 pc,
    .param .u32 n
)
{
    .reg .b32 %r<8>;
    .reg .b64 %rd<10>;
    .reg .f32 %f<8>;
    .reg .pred %p<2>;
    ld.param.u64 %rd1, [pa];
    ld.param.u64 %rd2, [pb];
    ld.param.u64 %rd3, [pc];
    ld.param.u32 %r1, [n];
    mov.u32 %r2, %ctaid.x;
    mov.u32 %r3, %ntid.x;
    mov.u32 %r4, %tid.x;
    mad.lo.s32 %r5, %r2, %r3, %r4;
    setp.ge.u32 %p1, %r5, %r1;
    @%p1 bra $L_exit;
    mul.wide.s32 %rd4, %r5, 4;
    add.s64 %rd5, %rd1, %rd4;
    ld.global.f32 %f1, [%rd5];
    add.s64 %rd6, %rd2, %rd4;
    ld.global.f32 %f2, [%rd6];
    add.f32 %f3, %f1, %f2;
    add.s64 %rd7, %rd3, %rd4;
    st.global.f32 [%rd7], %f3;
$L_exit:
    ret;
}
"""


def _ok(res: Any) -> bool:
    err = res[0] if isinstance(res, tuple) else res
    return int(err) == 0


def run(n: int = 1024) -> dict[str, Any]:
    try:
        from cuda.bindings import driver
    except ImportError as exc:
        return {"ok": False, "status": "blocked", "error": f"cuda-python not installed: {exc}"}

    t0 = time.perf_counter()
    out: dict[str, Any] = {"status": "failed", "ok": False}
    try:
        r = driver.cuInit(0)
        if not _ok(r):
            return {"ok": False, "status": "failed", "error": f"cuInit: {r}"}
        err, dev = driver.cuDeviceGet(0)
        if not _ok(err):
            return {"ok": False, "status": "failed", "error": f"cuDeviceGet: {err}"}
        err, name = driver.cuDeviceGetName(128, dev)
        err, mem = driver.cuDeviceTotalMem(dev)
        err, ver = driver.cuDriverGetVersion()
        out.update(
            {
                "device": name.split(b"\x00")[0].decode(errors="replace"),
                "total_memory_mib": round(int(mem) / 1024 / 1024, 1),
                "driver_version": int(ver),
            }
        )
        err, ctx = driver.cuDevicePrimaryCtxRetain(dev)
        if not _ok(err):
            return {**out, "error": f"primary ctx: {err}"}
        if not _ok(driver.cuCtxSetCurrent(ctx)):
            return {**out, "error": "cuCtxSetCurrent failed"}
        err, module = driver.cuModuleLoadData(PTX)
        if not _ok(err):
            return {**out, "error": f"PTX load failed: {err}"}
        err, func = driver.cuModuleGetFunction(module, b"vector_add")
        if not _ok(err):
            return {**out, "error": f"kernel lookup failed: {err}"}

        size = n * 4
        host_a = (ctypes.c_float * n)(*[float(i) for i in range(n)])
        host_b = (ctypes.c_float * n)(*[float(2 * i) for i in range(n)])
        host_c = (ctypes.c_float * n)()
        err, d_a = driver.cuMemAlloc(size)
        err, d_b = driver.cuMemAlloc(size)
        err, d_c = driver.cuMemAlloc(size)
        try:
            driver.cuMemcpyHtoD(d_a, host_a, size)
            driver.cuMemcpyHtoD(d_b, host_b, size)
            a_val = ctypes.c_uint64(int(d_a))
            b_val = ctypes.c_uint64(int(d_b))
            c_val = ctypes.c_uint64(int(d_c))
            n_val = ctypes.c_uint32(n)
            args = (ctypes.c_void_p * 4)()
            args[0] = ctypes.cast(ctypes.byref(a_val), ctypes.c_void_p)
            args[1] = ctypes.cast(ctypes.byref(b_val), ctypes.c_void_p)
            args[2] = ctypes.cast(ctypes.byref(c_val), ctypes.c_void_p)
            args[3] = ctypes.cast(ctypes.byref(n_val), ctypes.c_void_p)
            blocks = (n + 255) // 256
            err = driver.cuLaunchKernel(func, blocks, 1, 1, 256, 1, 1, 0, 0, args, 0)
            if not _ok(err):
                return {**out, "error": f"launch failed: {err}"}
            if not _ok(driver.cuCtxSynchronize()):
                return {**out, "error": "synchronize failed"}
            if not _ok(driver.cuMemcpyDtoH(host_c, d_c, size)):
                return {**out, "error": "DtoH failed"}
            samples = [round(host_c[i], 3) for i in range(5)]
            ok = all(abs(host_c[i] - 3.0 * i) < 1e-6 for i in range(n))
            out.update(
                {
                    "ok": bool(ok),
                    "status": "pass" if ok else "failed",
                    "sample": samples,
                    "kernel": "vector_add f32",
                    "n": n,
                }
            )
        finally:
            for ptr in (d_a, d_b, d_c):
                try:
                    driver.cuMemFree(ptr)
                except Exception:
                    pass
            try:
                driver.cuModuleUnload(module)
            except Exception:
                pass
            try:
                driver.cuDevicePrimaryCtxRelease(dev)
            except Exception:
                pass
    except Exception as exc:  # driver failures are reported, never hidden
        out.update({"ok": False, "status": "failed", "error": f"{type(exc).__name__}: {exc}"})
    finally:
        out["duration_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return out


def oom_probe(reserve_mib: int = 256) -> dict[str, Any]:
    """Attempt to allocate twice the GPU memory to verify OOM handling.

    The allocation is requested then freed immediately in this subprocess. It is an
    explicit, supervised test (CLI/UI only), never part of normal research.
    """
    try:
        from cuda.bindings import driver
    except ImportError as exc:
        return {"ok": False, "status": "blocked", "error": str(exc)}
    try:
        driver.cuInit(0)
        err, dev = driver.cuDeviceGet(0)
        err, mem = driver.cuDeviceTotalMem(dev)
        err, ctx = driver.cuDevicePrimaryCtxRetain(dev)
        driver.cuCtxSetCurrent(ctx)
        # Driver allocation can overcommit just above VRAM; 2x reliably exceeds
        # the physical budget and must return CUDA_ERROR_OUT_OF_MEMORY.
        size = int(mem) * 2
        res = driver.cuMemAlloc(size)
        if isinstance(res, tuple):
            code = res[0]
            ptr = res[1] if len(res) > 1 else None
        else:
            code = res
            ptr = None
        oom = int(code) == 2
        freed = False
        if ptr is not None:
            try:
                driver.cuMemFree(ptr)
                freed = True
            except Exception:
                pass
        try:
            driver.cuDevicePrimaryCtxRelease(dev)
        except Exception:
            pass
        return {
            "ok": oom,
            "status": "pass" if oom else "failed",
            "result": str(code),
            "requested_mib": round(size / 1024 / 1024, 1),
            "device_mib": round(int(mem) / 1024 / 1024, 1),
            "freed": freed,
            "note": "CUDA_ERROR_OUT_OF_MEMORY is the expected, handled result",
        }
    except Exception as exc:
        return {"ok": False, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}