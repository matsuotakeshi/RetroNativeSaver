"""Exercise the extracted core class with real ctypes callbacks and a fake DLL."""

import ctypes
import gc
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


def exercise_core():
    import product_runtime

    with patch.object(
        product_runtime, "initialize_logging", return_value=(Path.cwd() / "logs", None, None)
    ):
        import native_saver as native

    import libretro_abi as abi
    import libretro_core as core
    import wgl_context
    import win32_runtime

    assert native.LibretroCore is core.LibretroCore
    assert native.ENV_NAMES is core.ENV_NAMES
    assert core.kernel32 is native.kernel32 is win32_runtime.kernel32
    assert core.WGLHardwareContext is native.WGLHardwareContext is wgl_context.WGLHardwareContext
    for name in ("EnvironmentCallback", "VideoRefreshCallback", "RetroHWRenderCallback"):
        assert getattr(core, name) is getattr(native, name) is getattr(abi, name)

    fake_dll = Mock()
    fake_dll._handle = 17
    fake_kernel = Mock()
    fake_kernel.FreeLibrary.return_value = 1
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        # Never load or unload a real DLL in this test.
        with patch.object(core.ctypes, "CDLL", return_value=fake_dll):
            owner = native.LibretroCore(root / "fake.dll", root / "system", root / "save")
        try:
            for setter, attr in (
                ("retro_set_environment", "_env"),
                ("retro_set_video_refresh", "_video"),
                ("retro_set_audio_sample", "_audio"),
                ("retro_set_audio_sample_batch", "_audio_batch"),
                ("retro_set_input_poll", "_poll"),
                ("retro_set_input_state", "_state"),
            ):
                assert getattr(fake_dll, setter).call_args.args[0] is getattr(owner, attr)
                getattr(fake_dll, setter).reset_mock()
            gc.collect()
            flag = ctypes.c_bool(False)
            assert owner._env(abi.RETRO_ENVIRONMENT_GET_CAN_DUPE, ctypes.byref(flag))
            assert flag.value
            assert owner._state(0, 1, 0, 0) == 0
            owner.core_option_overrides["example"] = b"second"
            variables = (abi.RetroVariable * 2)()
            variables[0] = abi.RetroVariable(b"example", b"Example; first|second")
            assert owner._env(abi.RETRO_ENVIRONMENT_SET_VARIABLES, ctypes.byref(variables))
            query = abi.RetroVariable(b"example", None)
            assert owner._env(abi.RETRO_ENVIRONMENT_GET_VARIABLE, ctypes.byref(query))
            gc.collect()
            assert query.value == b"second"
            perf = abi.RetroPerfCallback()
            assert owner._env(abi.RETRO_ENVIRONMENT_GET_PERF_INTERFACE, ctypes.byref(perf))
            log = abi.RetroLogCallback()
            assert owner._env(abi.RETRO_ENVIRONMENT_GET_LOG_INTERFACE, ctypes.byref(log))
            owner.render_backend = "opengl"
            hw = abi.RetroHWRenderCallback(context_type=abi.RETRO_HW_CONTEXT_OPENGL)
            assert owner._env(abi.RETRO_ENVIRONMENT_SET_HW_RENDER, ctypes.byref(hw))
            gc.collect()
            assert abi.RetroPerfGetTimeUsecCallback(perf.get_time_usec)() > 0
            abi.RetroLogPrintfCallback(log.log)(1, b"fixed arguments only")
            assert abi.RetroHWGetCurrentFramebufferCallback(hw.get_current_framebuffer)() == 0
            assert not abi.RetroHWGetProcAddressCallback(hw.get_proc_address)(b"test")
            assert owner.hw_context is None  # deferred, no real GPU context
        finally:
            with patch.object(core, "kernel32", fake_kernel):
                owner.close()
        assert owner.dll is None
        assert fake_kernel.FreeLibrary.call_count == 1
        assert fake_kernel.FreeLibrary.call_args.args[0].value == 17


class CoreModuleTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows DLL binding integration")
    def test_runtime_identity_and_callbacks(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--core-module-child"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    if "--core-module-child" in sys.argv:
        exercise_core()
    else:
        unittest.main()
