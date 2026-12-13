"""Conformance tests need the libsdformat Python bindings (``sdformat14``)."""

import importlib.util


def pytest_report_header(config):
    if importlib.util.find_spec("sdformat14") is None:
        return "libsdformat: not installed (conformance tests will be skipped)"
    import sdformat14

    return (
        f"libsdformat: sdformat14 SDF_VERSION={sdformat14.SDF_VERSION} "
        f"SDF_PROTOCOL_VERSION={sdformat14.SDF_PROTOCOL_VERSION}"
    )
