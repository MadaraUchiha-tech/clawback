"""Things that can go wrong in a way the person can understand. Each has an HTTP status."""

from __future__ import annotations

from typing import ClassVar


class Problematic(Exception):
    status: ClassVar[int] = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class Invalid(Problematic):
    status = 422


class NotSignedIn(Problematic):
    status = 401


class NotAllowed(Problematic):
    status = 403


class NotFound(Problematic):
    status = 404


class Conflict(Problematic):
    """Someone or something else got there first."""

    status = 409


class TooMany(Problematic):
    status = 429
