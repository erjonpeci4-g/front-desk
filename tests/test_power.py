import ctypes, sys

import pytest

from desk.power import full_speed


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows only')
def test_windows_is_told_never_to_slow_the_app_down():
    assert full_speed()
    kernel, state = ctypes.WinDLL('kernel32'), (ctypes.c_ulong * 3)(1, 0, 0)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.GetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    assert kernel.GetProcessInformation(kernel.GetCurrentProcess(), 4, state, 12)
    assert list(state) == [1, 1, 0]
