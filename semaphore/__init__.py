"""Semaphore Protocol: flag signalling as an ultra-low-bandwidth protocol.

Simulation only.  See :mod:`semaphore.core` for the model and metrics.
"""

from .core import (
    POLICIES,
    SCENARIOS,
    SYMBOLS,
    decode_pair,
    encode_symbol,
    normalize_message,
    simulate,
)

__all__ = [
    "SYMBOLS",
    "POLICIES",
    "SCENARIOS",
    "encode_symbol",
    "decode_pair",
    "normalize_message",
    "simulate",
]
