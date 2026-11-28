"""Refusals shared by every development-only tool (the local stack, its test sign-in page and its one-time-code viewer).

Nothing here is part of the product. These tools exist so a person can try every role on their own computer, and they
must be impossible to start against anything that is not that computer:

* the database must be on this machine (a loopback host or a local socket), never a hosted database;
* the environment must be development (``ENVIRONMENT`` unset, ``local`` or ``test``): never ``staging`` or ``production``;
* the servers bind to the loopback address only.

`tests/test_dev_guard.py` proves each refusal.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", ""})
DEVELOPMENT_ENVIRONMENTS = frozenset({"", "local", "test"})
BIND_HOST = "127.0.0.1"


class NotDevelopment(SystemExit):
    """Raised (as a plain exit with a clear message) when a development tool is started in the wrong place."""


def assert_development(environment: str | None = None) -> None:
    value = (os.environ.get("ENVIRONMENT", "") if environment is None else environment).strip().lower()
    if value not in DEVELOPMENT_ENVIRONMENTS:
        raise NotDevelopment(
            f"Refusing to start: ENVIRONMENT is '{value}'. This tool is for local development only "
            "(ENVIRONMENT must be unset, 'local' or 'test')."
        )


def assert_local_database(url: str) -> None:
    """The host of a database URL must be this machine. A URL without a host (a local socket) is local."""
    host = (urlparse(url).hostname or "").lower()
    if host not in LOCAL_HOSTS:
        raise NotDevelopment(
            "Refusing to start: the database host is not this computer. This tool only works against a local "
            "database and never against a hosted one."
        )


def assert_loopback(host: str) -> None:
    if host != BIND_HOST:
        raise NotDevelopment(f"Refusing to bind to '{host}': development servers listen on {BIND_HOST} only.")


def assert_safe_to_start(database_url: str, bind_host: str = BIND_HOST, environment: str | None = None) -> None:
    assert_development(environment)
    assert_local_database(database_url)
    assert_loopback(bind_host)
