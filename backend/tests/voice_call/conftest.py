"""Loads the packages of a voice call while pytest collects this folder, before any test is timed.

Right after `uv sync --extra voice-call` the first import of these packages takes longer than the limit of one test
(`timeout` in pytest.ini). The limit then cuts the import half way: that test fails, and the next one imports `av`
again beside the half that stayed loaded, so its classes exist twice and `aiortc` refuses the frames.
"""
from __future__ import annotations

import importlib
import importlib.util

# The worker pulls in the whole call (pipeline, services, agent); the other one is what the tests run it with.
LOADED_BEFORE_THE_TESTS = ("backend.voice_call.worker", "pipecat.tests.utils")

if importlib.util.find_spec("pipecat") is not None:
    for name in LOADED_BEFORE_THE_TESTS:
        importlib.import_module(name)
