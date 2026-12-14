"""Hypothesis profiles for the property tests, chosen by ``HYPOTHESIS_PROFILE``.

``pr`` (the default) is small and derandomized, so a pull request run is
reproducible: the same examples run every time. ``scheduled`` is the weekly run
with many more examples and the random seed Hypothesis picks (a failure prints
the seed and a ``@reproduce_failure`` line). ``dev`` is a quick local profile.

The module is imported by ``tests/strategies.py`` rather than registered in a
``conftest.py``: the integration folders each have their own ``conftest`` that
their tests import by name, and a second top-level one would shadow them.
"""

from __future__ import annotations

import os

from hypothesis import HealthCheck, settings

PROFILES = {
    "pr": {
        "max_examples": 50,
        "derandomize": True,
        "deadline": 2000,
        "suppress_health_check": [HealthCheck.too_slow],
        "database": None,
    },
    "scheduled": {
        "max_examples": 2000,
        "deadline": 5000,
        "suppress_health_check": [HealthCheck.too_slow],
        "print_blob": True,
    },
    "dev": {"max_examples": 10, "deadline": 2000, "database": None},
}


def load_profile() -> str:
    """Register the profiles and activate the one named by the environment."""
    for name, options in PROFILES.items():
        settings.register_profile(name, **options)
    chosen = os.environ.get("HYPOTHESIS_PROFILE", "pr")
    if chosen not in PROFILES:
        raise ValueError(
            f"HYPOTHESIS_PROFILE={chosen!r}; choose one of {', '.join(PROFILES)}"
        )
    settings.load_profile(chosen)
    return chosen
