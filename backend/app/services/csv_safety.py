"""CSV safety shared by every export (spreadsheet formula injection).

A spreadsheet treats a cell that starts with = + - @ (or a tab, carriage return or line feed) as a formula. Text that
people type (an expense title, a payee, a reference, a branch or service name) can therefore carry a formula into a
downloaded file. `csv_safe` prefixes such TEXT cells with an apostrophe; typed values (numbers, dates, None) are
returned unchanged, so a legitimate negative amount stays a number.
"""

import unicodedata

_DANGEROUS_FIRST = ("=", "+", "-", "@")
_CONTROL_FIRST = ("\t", "\r", "\n")


def csv_safe(value: object) -> object:
    """Neutralise spreadsheet formula injection in a TEXT cell; every other value is returned unchanged.

    A text cell is written with a leading apostrophe when, after leading spaces, it starts with = + - @ (also in
    full-width look-alike forms, found through Unicode compatibility normalisation) or when it starts with a tab,
    carriage return or line feed.
    """
    if not isinstance(value, str) or value == "":
        return value
    if value[0] in _CONTROL_FIRST:
        return "'" + value
    first = unicodedata.normalize("NFKC", value.lstrip("  "))[:1]
    if first in _DANGEROUS_FIRST or first in _CONTROL_FIRST:
        return "'" + value
    return value
