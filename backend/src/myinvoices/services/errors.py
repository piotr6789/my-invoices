"""Errors the UI shows to the user (messages are Polish, ready to display)."""

from __future__ import annotations


class ServiceError(Exception):
    """One or more problems with user input or the current state; each message is displayable."""

    def __init__(self, *messages: str) -> None:
        super().__init__("; ".join(messages))
        self.messages = list(messages)
