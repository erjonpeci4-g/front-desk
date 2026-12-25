"""Windows moves programs without a window in front onto its slow, power-saving cores. Speech then takes about five times as long, so ask for full speed."""
import ctypes, sys


def full_speed(process=None):
    """For this program, or for one it started (a Popen). True when Windows agreed."""
    if sys.platform != 'win32':
        return False
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.SetProcessInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    state = (w.ULONG * 3)(1, 1, 0)  # version 1, the setting for execution speed, slowing down: never
    handle = kernel.GetCurrentProcess() if process is None else int(process._handle)
    return bool(kernel.SetProcessInformation(handle, 4, state, ctypes.sizeof(state)))  # 4 = ProcessPowerThrottling
