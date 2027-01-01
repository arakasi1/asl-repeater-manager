"""The site's Web SDR (``[web_sdr]`` in asl-rm.ini, #394): its address, checked once as the dashboard starts.

Viewers' browsers connect to it, never the dashboard (ADR 0012), so its address opens the page's security policy. What
is sent is therefore put together from the parts the address was parsed into, and never from the text as typed. Who
gets it is ``limited_view.web_sdr``'s to say.

A problem with the settings turns off only this feature. It is logged once and listed for admins, and never repeats
what was typed for ``url``, which may hold a password.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from ipaddress import AddressValueError, IPv4Address
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Settings

log = logging.getLogger("asl_rm")

DEMO = "demo"  # url = demo: the made-up Web SDR, on the dashboard's own port (demo_web_sdr.py)
# Its address, from the dashboard's own page: the dashboard may be under a path of its own behind a proxy, which only the
# browser knows.
DEMO_URL = "demo-web-sdr/"
EVERYONE, LOGIN = "everyone", "login"

SCHEMES = {"http": "ws", "https": "wss"}
# One label of a host name as a policy can name it: so no underscore, and no "*", which would open it for more.
LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
# A browser reads a host whose last label is a number, in any of its forms, as an IPv4 address.
NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")
PATH = re.compile(r"(?:[A-Za-z0-9._~/:+=-]|%[0-9A-Fa-f]{2})*")
MEGAHERTZ = re.compile(r"[0-9]+\.[0-9]+")


@dataclass(frozen=True)
class WebSdr:
    """The Web SDR as set up."""

    url: str  # ends in "/"; DEMO_URL for the made-up one; "" when the address is bad, which turns the feature off
    opening: str  # what the page's policy adds to connect-src; "" for the made-up one, which is the dashboard's own origin
    name: str  # replaces the name it gives itself; "" = that one
    access: str  # EVERYONE or LOGIN
    problems: tuple[str, ...]  # for admins


class BadAddress(ValueError):
    """Why an address can't be used, in words that hold nothing of it."""


def for_site(settings: Settings) -> WebSdr | None:
    """The Web SDR the site has set, with each problem logged; None without a ``url``."""
    typed = settings.web_sdr_url.strip()
    if not typed:
        return None
    problems = []
    url = opening = ""
    try:
        url, opening = _demo(settings) if typed.lower() == DEMO else _parse(typed)
    except BadAddress as exc:
        problems.append(f"[web_sdr] url can't be used, so the Web SDR is off: {exc}")
    access = settings.web_sdr_access.strip().lower() or EVERYONE
    if access not in (EVERYONE, LOGIN):
        problems.append(f"[web_sdr] access = {' '.join(access.split())} is neither everyone nor login; only people who are logged in"
                        " get the Web SDR")
        access = LOGIN
    for node in settings.monitored_ids():
        frequency = settings.node_info(node).frequency
        if frequency and megahertz(frequency) is None:
            problems.append(f"nodes.ini [{node}]: frequency = {frequency} has no number in MHz, such as 146.940, so the node"
                            " has no place on the Web SDR")
    for problem in problems:
        log.warning("%s", problem)
    return WebSdr(url, opening, " ".join(settings.web_sdr_name.split()), access, tuple(problems))


def megahertz(frequency: str) -> float | None:
    """A node's ``frequency`` in MHz: the first decimal number in its text, so not the 2 of "2 m 146.940"."""
    found = MEGAHERTZ.search(frequency)
    return float(found[0]) if found else None


def _demo(settings: Settings) -> tuple[str, str]:
    if not settings.demo:
        raise BadAddress("demo is the made-up Web SDR of demo mode, and this dashboard isn't in demo mode")
    return DEMO_URL, ""


def _parse(typed: str) -> tuple[str, str]:
    """An address as the page gets it and what the policy opens for it, or BadAddress."""
    scheme, separator, rest = typed.partition("://")
    scheme = scheme.lower()
    if not separator or scheme not in SCHEMES:
        raise BadAddress("it has to start with http:// or https://")
    place, path = re.fullmatch(r"([^/?#]*)([^?#]*).*", rest, re.DOTALL).groups()
    # A password may hold a "/", "?" or "#", which ends the host for a parser: "user:12#3@host" would be port 12 of "user".
    # So after a colon an @ counts wherever it is, even where the rest is dropped.
    if "@" in place + path or (":" in place and "@" in rest):
        raise BadAddress("it has a username or password in it (an @), and everyone who gets the Web SDR would get that too")
    if place.startswith("["):
        raise BadAddress("browsers don't let a page connect to an IPv6 address by its number; use a host name")
    host, _, port = place.partition(":")
    if not host:
        raise BadAddress("it has no host")
    _check_host(host.lower())
    if not PATH.fullmatch(path):
        raise BadAddress("its path has a character that doesn't belong in it")
    origin = f"{host.lower()}:{_port(port)}" if port else host.lower()
    return f"{scheme}://{origin}{path.rstrip('/')}/", f"{scheme}://{origin} {SCHEMES[scheme]}://{origin}"


def _check_host(host: str) -> None:
    if host.isprintable() and not host.isascii():
        raise BadAddress("its host has letters beyond a to z; write it in its xn-- form")
    labels = host.split(".")
    if len(host) > 253 or not all(LABEL.fullmatch(label) for label in labels):
        raise BadAddress("its host has a character that doesn't belong in it, or isn't a host name")
    if NUMBER.fullmatch(labels[-1]):
        try:
            IPv4Address(host)
        except AddressValueError:
            raise BadAddress("its host is a number but not an IPv4 address") from None


def _port(typed: str) -> int:
    digits = typed.lstrip("0")
    if not re.fullmatch(r"[0-9]{1,5}", digits) or int(digits) > 65535:
        raise BadAddress("its port isn't a number from 1 to 65535")
    return int(digits)
