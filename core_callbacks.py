"""Do not let Python exceptions escape through a ctypes callback into native code."""

from functools import wraps


class CoreCallbackError(RuntimeError):
    pass


def protect(owner, name, fallback=None):
    def decorate(function):
        @wraps(function)
        def guarded(*args):
            if getattr(owner, "_callback_error", None) is not None:
                return fallback
            try:
                return function(*args)
            except BaseException as exc:
                if getattr(owner, "_callback_error", None) is None:
                    # Store text only, not a traceback retaining arbitrary frames.
                    try:
                        detail = str(exc)
                    except BaseException:
                        detail = "<unprintable exception>"
                    owner._callback_error = f"{name}: {type(exc).__name__}: {detail}"
                    try:
                        from core_lifecycle import retain_uncertain

                        retain_uncertain(owner, owner._callback_error)
                    except BaseException:
                        # Failed logging must never turn a safe callback result
                        # back into an exception crossing the native boundary.
                        pass
                return fallback

        return guarded

    return decorate


def raise_pending(owner):
    error = getattr(owner, "_callback_error", None)
    if error:
        raise CoreCallbackError(error)


def install_callbacks(self):
    """Keep every callback on the owner before passing any to the DLL."""
    from libretro_abi import (
        EnvironmentCallback,
        VideoRefreshCallback,
        AudioSampleCallback,
        AudioSampleBatchCallback,
        InputPollCallback,
        InputStateCallback,
    )

    @EnvironmentCallback
    @protect(self, "env", False)
    def env(cmd, data):
        return self._handle_environment(cmd, data)

    @VideoRefreshCallback
    @protect(self, "video", None)
    def video(data, width, height, pitch):
        return self._receive_video(data, width, height, pitch)

    @AudioSampleCallback
    def audio_sample(left, right):
        return

    @AudioSampleBatchCallback
    def audio_batch(data, frames):
        return frames

    @InputPollCallback
    def input_poll():
        return

    @InputStateCallback
    @protect(self, "input_state", 0)
    def input_state(port, device, index, ident):
        if self._startup_input is not None:
            return self._startup_input.state(port, device, index, ident)
        return 0

    self._env = env
    self._video = video
    self._audio = audio_sample
    self._audio_batch = audio_batch
    self._poll = input_poll
    self._state = input_state
    self.dll.retro_set_environment(env)
    self.dll.retro_set_video_refresh(video)
    self.dll.retro_set_audio_sample(audio_sample)
    self.dll.retro_set_audio_sample_batch(audio_batch)
    self.dll.retro_set_input_poll(input_poll)
    self.dll.retro_set_input_state(input_state)
