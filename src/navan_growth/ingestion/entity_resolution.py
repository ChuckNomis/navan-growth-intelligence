"""Domain normalization and input-level entity resolution (MASTER_PLAN §7, §11.1).

The canonical domain is the company key. This step checks the input only, so every lead starts with
entity_match `uncertain`. Only research can set `confirmed`, after the sources match the domain (rule R02).
A company duplicate (same domain, different event) is not an event duplicate (same event_id, M04).
Rows that share a domain are flagged, not merged: they can be different business units.
"""

from collections import Counter
from urllib.parse import urlsplit

from navan_growth.domain.enums import EntityMatch
from navan_growth.domain.schemas import LeadSubmitEvent, NormalizedLead

DUPLICATE_DOMAIN = "DUPLICATE_DOMAIN"
DUPLICATE_EVENT = "DUPLICATE_EVENT"


def canonical_domain(text: str) -> str:
    """'https://WWW.Attio.com/about' -> 'attio.com'. The Domain schema rejects what is still invalid."""
    text = text.strip().lower()
    host = urlsplit(text if "//" in text else f"//{text}").hostname or ""
    host = host.rstrip(".")
    return host.removeprefix("www.")


def normalize(leads: list[LeadSubmitEvent]) -> list[NormalizedLead]:
    # Count each event once: a repeated event is M04, not a second company with the same domain.
    domains = Counter({lead.event_id: lead.company_domain for lead in leads}.values())
    events = Counter(lead.event_id for lead in leads)
    out = []
    for lead in leads:
        flags = []
        if domains[lead.company_domain] > 1:
            flags.append(DUPLICATE_DOMAIN)
        if events[lead.event_id] > 1:
            flags.append(DUPLICATE_EVENT)
        out.append(NormalizedLead(
            canonical_company_id=lead.company_domain,
            canonical_domain=lead.company_domain,
            entity_match=EntityMatch.UNCERTAIN,
            lead=lead,
            validation_flags=flags,
            provenance=f"{lead.source}:{lead.scenario_id}",
        ))
    return out
