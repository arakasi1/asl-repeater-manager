"""Fork feature (ISP short names): a short name for a session's ISP, as the page shows it.

The ISP stored with a session is the AS organization from DB-IP's file
(``isp.IspLookup``), often long and formal: "CenturyLink Communications, LLC",
"Space Exploration Technologies Corporation". The page shows a short name, with
the full one on hover; the stored ISP, the CSV and searches keep the full name.

A short name comes from, in order: the site's own ``[sessions] isp_names``
(an exact match on the full name), a built-in table of national providers, and
otherwise the full name without its trailing corporate words. Nothing is stored
and nothing is looked up anywhere.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping

log = logging.getLogger(__name__)

# National providers by their names in DB-IP's file (checked against the 2026-12 file), plus older spellings.
# Matched on ``_key``, so punctuation, case and corporate suffixes don't matter.
_BUILT_IN = {
    "Space Exploration Technologies Corporation": "Starlink",
    "SpaceX Services, Inc.": "Starlink",
    "CenturyLink Communications, LLC": "CenturyLink",
    "Qwest Communications Company, LLC": "CenturyLink",
    "Level 3 Communications, Inc.": "CenturyLink",
    "Level 3 Parent, LLC": "CenturyLink",
    "Charter Communications Inc": "Spectrum",
    "Comcast Cable Communications, LLC": "Comcast",
    "Cox Communications Inc.": "Cox",
    "Cellco Partnership DBA Verizon Wireless": "Verizon",
    "Verizon Business": "Verizon",
    "T-Mobile USA, Inc.": "T-Mobile",
    "AT&T Services, Inc.": "AT&T",
    "AT&T Mobility LLC": "AT&T",
    "AT&T Enterprises, LLC": "AT&T",
    "Hughes Network Systems, LLC": "HughesNet",
    "Viasat, Inc.": "Viasat",
    "Frontier Communications of America, Inc.": "Frontier",
    "Google Fiber Inc.": "Google Fiber",
    "Amazon.com, Inc.": "AWS",
    "DIGITALOCEAN-ASN": "DigitalOcean",
}

# One trailing corporate word (whole words only, any case), or an ASN handle's "-ASN" / "-AS64500".
_SUFFIX = re.compile(
    r"(?:[\s,]+(?:inc|llc|l\.l\.c|corp|corporation|co|company|ltd|limited|lp|l\.p|communications|"
    r"telecommunications|technologies|services|networks|holdings|group)|-asn|-as\d+)\.?$",
    re.IGNORECASE,
)
# "Cellco Partnership DBA Verizon Wireless": the name after "doing business as".
_DBA = re.compile(r"^.*?\s(?:dba|d/b/a)\s+(\S.*)$", re.IGNORECASE)
_AS_NUMBER = re.compile(r"AS\d+")
_VOWELS = set("AEIOUY")
# Initialisms and legal forms with a vowel that stay in capitals ("KDDI", "OVH SAS").
_INITIALISMS = {
    "KDDI", "USDA", "OVH", "USA", "US", "UK", "EU", "UAE", "ISP", "IP", "IX",
    "SA", "SAS", "SASU", "SARL", "AG", "AB", "UAB", "OOO", "EOOD", "SIA", "SPA", "EPP", "OY",
}
# Words a name can't be left ending on: "Eli Lilly and Company" keeps its "Company".
_DANGLING = {"a", "an", "and", "&", "of", "the", "de", "for"}


def _spaced(text: str) -> str:
    return " ".join(str(text or "").split())


def _trim_end(name: str) -> str:
    # A trailing period goes, unless it ends an abbreviation such as "S.A.".
    name = name.rstrip(" ,")
    if name.endswith(".") and "." not in name.rsplit(" ", 1)[-1][:-1]:
        name = name[:-1].rstrip(" ,")
    return name


def _strip(name: str) -> str:
    """``name`` after any "DBA" and without trailing corporate words, never emptied."""
    match = _DBA.match(name)
    if match:
        name = match.group(1)
    name = _trim_end(name) or name
    while (match := _SUFFIX.search(name)) is not None:
        rest = _trim_end(name[: match.start()])
        words = rest.split()
        if not words or words[-1].casefold() in _DANGLING:
            break
        name = rest
    return name


def _key(name: str) -> str:
    """What the built-in table matches on: the stripped name in lower case, punctuation as spaces."""
    return " ".join(re.sub(r"[^\w&]+", " ", _strip(name).casefold()).split())


_ALIASES = {_key(full): short for full, short in _BUILT_IN.items()}


def _capital(part: str) -> str:
    for index, ch in enumerate(part):
        if ch.isalpha():
            return part[: index + 1] + part[index + 1:].lower()
    return part


def _word(word: str) -> str:
    # An initialism ("TDS", "KDDI"), a word with "&" ("AT&T") or an abbreviation ("S.A.") keeps its capitals;
    # "T-MOBILE" becomes "T-Mobile".
    if "." in word or "&" in word or word in _INITIALISMS or (len(word) <= 4 and not _VOWELS & set(word)):
        return word
    return "-".join(_capital(part) for part in word.split("-"))


def _cased(name: str) -> str:
    if name != name.upper() or not any(ch.isalpha() for ch in name):
        return name
    return " ".join(_word(word) for word in name.split(" "))


def short_name(org: str, aliases: Mapping[str, str] | None = None) -> str:
    """The short name the page shows for the ISP ``org`` (an AS organization, or "AS<n>").

    ``aliases`` are the site's own (``Settings.isp_names``): full names to short
    names. They are matched first, on the whole name in any case and spacing; then the built-in table of national providers; otherwise the name loses
    a leading "... DBA" and its trailing corporate words ("Inc", "LLC",
    "Communications", ...), and an ALL CAPS name is put in mixed case. A bare AS
    number and a blank are returned unchanged, unless the site names them.
    """
    name = _spaced(org)
    if not name:
        return ""
    if aliases:
        folded = name.casefold()
        own = aliases.get(folded) or next(
            (short for full, short in aliases.items() if _spaced(full).casefold() == folded), "")
        if own:
            return own
    if _AS_NUMBER.fullmatch(name):
        return name
    known = _ALIASES.get(_key(name))
    if known:
        return known
    return _cased(_strip(name))


def parse_aliases(raw: str) -> dict[str, str]:
    """A site's ``[sessions] isp_names``: one ``Full name = Short name`` per line, as ``short_name`` takes them.

    A line that isn't one (no "=", or a side left blank) is skipped with a warning.
    """
    aliases = {}
    for line in str(raw or "").splitlines():
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        full, sep, short = line.partition("=")
        full, short = _spaced(full), _spaced(short)
        if not sep or not full or not short:
            log.warning("[sessions] isp_names: %r is not 'Full name = Short name'; skipped", line)
            continue
        aliases[full.casefold()] = short
    return aliases
