"""Product-specific settings for the shared native runtime."""


def initialize_logging(app_dir, argv, version):
    from log_output import start_runtime_logging

    return start_runtime_logging(app_dir, argv, version)


def startup_input_now(core, monotonic):
    return monotonic()


def make_start_twice(sid):
    from startup_input import StartTwice

    return StartTwice()
