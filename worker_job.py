"""Windows Job Object creation and assignment; caller owns transferred handles."""

import ctypes
from ctypes import Structure, byref, c_int64, c_size_t, c_uint64, c_void_p, c_ulong


JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9


class JOBOBJECT_BASIC_LIMIT_INFORMATION(Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c_int64),
        ("PerJobUserTimeLimit", c_int64),
        ("LimitFlags", c_ulong),
        ("MinimumWorkingSetSize", c_size_t),
        ("MaximumWorkingSetSize", c_size_t),
        ("ActiveProcessLimit", c_ulong),
        ("Affinity", c_size_t),
        ("PriorityClass", c_ulong),
        ("SchedulingClass", c_ulong),
    ]


class IO_COUNTERS(Structure):
    _fields_ = [
        ("ReadOperationCount", c_uint64),
        ("WriteOperationCount", c_uint64),
        ("OtherOperationCount", c_uint64),
        ("ReadTransferCount", c_uint64),
        ("WriteTransferCount", c_uint64),
        ("OtherTransferCount", c_uint64),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", c_size_t),
        ("JobMemoryLimit", c_size_t),
        ("PeakProcessMemoryUsed", c_size_t),
        ("PeakJobMemoryUsed", c_size_t),
    ]


def create_worker_job(kernel32):
    """
    Create a Windows Job Object whose members are killed automatically when
    the supervisor's last job handle closes.

    This prevents a worker from becoming orphaned if the .scr/supervisor is
    terminated externally or crashes before it can explicitly stop the child.
    """
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        print(
            f"[supervisor] CreateJobObjectW failed error={kernel32.GetLastError()}",
            flush=True,
        )
        return None

    transferred = False
    try:
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            err = kernel32.GetLastError()
            print(
                f"[supervisor] SetInformationJobObject failed error={err}",
                flush=True,
            )
            return None

        print("[supervisor] worker Job Object created (KILL_ON_JOB_CLOSE)", flush=True)
        transferred = True
        return job
    finally:
        if not transferred:
            from process_cleanup import close_job, retain

            try:
                close_job(kernel32, job)
            except BaseException:
                retain(job)
                raise


def assign_worker_to_job(kernel32, job, proc):
    if not job:
        return False
    process_handle = c_void_p(int(proc._handle))
    ok = kernel32.AssignProcessToJobObject(job, process_handle)
    if not ok:
        print(
            f"[supervisor] AssignProcessToJobObject pid={proc.pid} "
            f"failed error={kernel32.GetLastError()}",
            flush=True,
        )
        return False
    print(
        f"[supervisor] worker pid={proc.pid} assigned to Job Object",
        flush=True,
    )
    return True
