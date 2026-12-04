"""Errors that end a run, each with the exit code from the spec."""


class RaddError(Exception):
    exit_code = 1


class InputError(RaddError):
    """Bad input or configuration (exit 2)."""

    exit_code = 2


class DataNotAvailable(RaddError):
    """GEE does not cover the requested dates yet (exit 3)."""

    exit_code = 3


class NetworkError(RaddError):
    """A download failed after its retries (exit 4)."""

    exit_code = 4
