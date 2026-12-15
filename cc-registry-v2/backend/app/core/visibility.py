"""
Visibility filter helpers.

A Plugin's `visibility` flag controls whether it appears on
public-audience surfaces:

  - 'public'  – default. Shown on the registry website, MCP, AI search, etc.
  - 'hidden'  – tracked for PAPI consumption but excluded from public lists.

This is a UX/discovery toggle, NOT a security boundary. Image-level
access control still lives in the OCI registry.

Centralizing the filter here keeps the rule consistent across endpoints —
if we ever add a third visibility tier (e.g. 'archived'), we change one
place rather than auditing every router.
"""
from __future__ import annotations

from sqlalchemy.orm import Query

from app.models import Plugin

PUBLIC_VISIBILITY = "public"


def public_only(query: Query) -> Query:
    """
    Apply `visibility = 'public'` to a SQLAlchemy query that selects from
    or joins to `plugins`. Use this on every public-audience
    endpoint (anything PAPI / corestate would NOT call).
    """
    return query.filter(Plugin.visibility == PUBLIC_VISIBILITY)
