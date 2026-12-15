"""
Image-tag sync tasks.

Periodically reads the configured plugin sources (plugins.yaml, see
app/core/plugin_sources.py), derives each plugin's image, asks each
plugin's ImageSource for every known build, and upserts
PluginVersion rows so PAPI (and any other consumer) can resolve
refs to concrete image tags without ever talking to a git server.

Design notes:

  - This task is the single writer for image metadata in the catalog. It
    is intentionally idempotent: re-running it converges the DB onto
    whatever the OCI registry reports, including marking gone-from-registry
    versions inactive.
  - Image resolution: an explicit `image_source`/`image_registry` (on the
    source or a per-plugin override) always wins. Otherwise the image is
    derived from the runtimes a plugin's skills declare
    (`runtime: universal@1` -> `runtimes/universal/runtime.yaml` -> image).
    A plugin with neither is skipped, not an error.
  - It does NOT push to any registry. The registry remains the source of
    truth for whether an image exists.
  - It runs on a regular celery-beat schedule (see schedules.yaml) and is
    also exposed manually via the admin/task UI for on-demand refreshes.
"""
from __future__ import annotations

import logging
import tempfile
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

from app.core import plugin_sources as plugin_source_loader
from app.core.database import SessionLocal
from app.models import Plugin
from app.models.version import PluginVersion
from app.services.runtime_images import derive_plugin_image
from app.sources import DiscoveredImageRef, get_source
from app.tasks.celery_app import celery_app
from app.tasks.plugin_sync import iter_source_plugins

logger = logging.getLogger(__name__)


def _resolve_plugin_image(spec, repo_path: str) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(image_source, image_registry)`` for a resolved plugin spec.

    An explicit ``image_source``/``image_registry`` (source-level or a
    per-plugin override) always wins. Otherwise the image is derived from
    the runtimes the plugin's skills declare. Returns ``(None, None)`` when
    the plugin has neither, which callers treat as "skip", not an error.
    """
    image_source = spec.image_source
    image_registry = spec.image_registry

    if not (image_source and image_registry):
        derived = derive_plugin_image(
            repo_path, plugin_path=spec.plugin_path, slug=spec.slug
        )
        if derived:
            image_source = image_source or "oci"
            image_registry = image_registry or derived

    if not image_source or not image_registry:
        return None, None
    return image_source, image_registry


@celery_app.task(bind=True, name="app.tasks.image_sync_tasks.sync_plugin_image_tags_task")
def sync_plugin_image_tags_task(self):
    """
    For every configured plugin whose image can be resolved, discover its
    image refs and upsert one PluginVersion row per ref.
    """
    logger.info("Starting sync_plugin_image_tags_task %s", self.request.id)

    sources = plugin_source_loader.load_plugin_sources()
    summary = {
        "plugins_processed": 0,
        "plugins_skipped": 0,
        "refs_upserted": 0,
        "refs_deactivated": 0,
        "errors": [],
    }

    db = SessionLocal()
    clone_cache: Dict[tuple, Optional[str]] = {}
    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            for source, repo_path, spec in iter_source_plugins(sources, tmp_dir, clone_cache):
                slug = spec.slug
                image_source, image_registry = _resolve_plugin_image(spec, repo_path)
                if not image_source or not image_registry:
                    # No runtime and no explicit image (e.g. template-only
                    # plugins). Expected; not an error.
                    summary["plugins_skipped"] += 1
                    continue

                cc_row = (
                    db.query(Plugin)
                    .filter(Plugin.slug == slug)
                    .first()
                )
                if not cc_row:
                    # Image sync runs after collection sync, so a missing row
                    # almost always means the config edit hasn't reached the DB
                    # yet — bail rather than create a half-formed row.
                    logger.warning(
                        "Skipping image sync for %s: plugin not yet in DB", slug
                    )
                    continue

                src = get_source(image_source)
                if src is None:
                    summary["errors"].append(
                        {"slug": slug, "error": f"unknown image_source {image_source!r}"}
                    )
                    continue

                cc_yaml = {
                    "slug": slug,
                    "image_source": image_source,
                    "image_registry": image_registry,
                    "default_ref": spec.default_ref,
                }

                try:
                    refs = src.discover_refs(cc_yaml)
                    latest_tag = src.resolve_latest(cc_yaml, refs)
                    stable_tag = src.resolve_stable(cc_yaml, refs)
                except Exception as exc:  # pragma: no cover - logged for ops
                    logger.exception("source %s failed for %s", image_source, slug)
                    summary["errors"].append({"slug": slug, "error": str(exc)})
                    continue

                upserted, deactivated = _upsert_versions(
                    db,
                    cc_row,
                    image_registry,
                    refs,
                    latest_tag,
                    stable_tag,
                )
                db.commit()
                summary["plugins_processed"] += 1
                summary["refs_upserted"] += upserted
                summary["refs_deactivated"] += deactivated

        logger.info("sync_plugin_image_tags_task finished: %s", summary)
        return {"status": "success", **summary}
    finally:
        db.close()


# Legacy task-name alias (removed in the release after this one). Keeps a
# stale `schedules.yaml` in a ConfigMap resolving for one release.
@celery_app.task(name="app.tasks.image_sync_tasks.sync_image_tags_task")
def sync_image_tags_task(*args, **kwargs):
    """Deprecated alias for `sync_plugin_image_tags_task`."""
    return sync_plugin_image_tags_task(*args, **kwargs)


def _upsert_versions(
    db,
    cc_row: Plugin,
    image_registry: Optional[str],
    refs: list[DiscoveredImageRef],
    latest_tag: Optional[str],
    stable_tag: Optional[str],
) -> tuple[int, int]:
    """
    Mirror the discovered refs onto codecollection_versions.

    Strategy:
      - Each (cc, ref) maps to a PluginVersion keyed by version_name=ref.
      - Versions that exist in the DB but no longer appear in the source are
        marked is_active=False (we keep the row for history rather than
        deleting it — PAPI may still reference a now-gone image).
      - `is_latest` is set ONLY on the latest-tag row; `is_prerelease` is
        flipped off the stable row.
    """
    upserted = 0
    deactivated = 0
    now = datetime.utcnow()

    # Group by ref name. Multiple discovered tags can share a single git ref
    # (e.g. several builds of `main`). The row schema keys on version_name,
    # so we have to pick one. Match OCISource.resolve_latest's ordering
    # exactly: prefer the highest ``built_at`` (manifest creation time as
    # populated by the source's tiebreak enrichment), falling back to a
    # lex sort on ``image_tag`` when timestamps are missing or tied.
    #
    # Earlier versions used the lex sort alone — that's wrong for our
    # canonical ``<ref>-<cc_sha7>-<rt_sha7>`` schema because cc_sha7 is hex
    # and has no temporal ordering (``main-1...`` sorts before ``main-d...``
    # even if the ``1...`` build is newer). With ``built_at`` populated, the
    # surviving row tracks what ``resolve_latest`` declared so ``is_latest``
    # always lands on the right row and ``/resolve?pointer=latest`` returns
    # the freshest build.
    _EPOCH_MIN = datetime.min.replace(tzinfo=timezone.utc)

    def _ensure_aware(ts):
        # Sources return tz-aware datetimes (HTTP Last-Modified is RFC 7231,
        # OCI manifests use RFC 3339), but custom sources may return naive
        # values. Mixing the two in a comparison raises TypeError; treating
        # naive as UTC is consistent with how `now = datetime.utcnow()`
        # writes timestamps elsewhere in this module.
        if ts is None:
            return None
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts

    def _newer(a, b) -> bool:
        a_ts = _ensure_aware(getattr(a, "built_at", None)) or _EPOCH_MIN
        b_ts = _ensure_aware(getattr(b, "built_at", None)) or _EPOCH_MIN
        if a_ts != b_ts:
            return a_ts > b_ts
        return (a.image_tag or "") > (b.image_tag or "")

    refs_by_name: dict[str, DiscoveredImageRef] = {}
    for r in refs:
        existing_choice = refs_by_name.get(r.ref)
        if existing_choice is None or _newer(r, existing_choice):
            refs_by_name[r.ref] = r

    existing_versions = (
        db.query(PluginVersion)
        .filter(PluginVersion.plugin_id == cc_row.id)
        .all()
    )
    existing_by_name = {v.version_name: v for v in existing_versions}

    # Deactivate rows that no longer appear in the source.
    #   - Skip the whole pass when refs is empty: an empty registry response
    #     usually means transient flake / first-time CC, not "every image
    #     was deleted". Better to leave the catalog state alone and let the
    #     next sync converge.
    #   - Only touch image-bearing rows; other processes (git branch/tag
    #     tracking via VersionCodebundle / RawRepositoryData) create CCV
    #     rows without an image_tag and must not be flipped off here.
    if refs_by_name:
        for name, row in existing_by_name.items():
            if (
                name not in refs_by_name
                and row.is_active
                and row.image_tag
            ):
                row.is_active = False
                row.updated_at = now
                deactivated += 1

    # Upsert each discovered ref.
    for name, ref in refs_by_name.items():
        is_latest_row = (latest_tag is not None and ref.image_tag == latest_tag)
        is_stable_row = (stable_tag is not None and ref.image_tag == stable_tag)
        row = existing_by_name.get(name)
        if row is None:
            row = PluginVersion(
                plugin_id=cc_row.id,
                version_name=name,
                git_ref=name,
                display_name=name,
                version_type=ref.ref_type,
            )
            db.add(row)

        row.image_registry = image_registry
        row.image_tag = ref.image_tag
        row.image_digest = ref.image_digest
        row.commit_hash = ref.commit
        row.rt_revision = ref.rt_revision
        row.image_built_at = ref.built_at
        row.is_active = True
        row.is_latest = is_latest_row
        # Treat anything that isn't the stable pointer (and isn't semver) as a prerelease.
        row.is_prerelease = not (is_stable_row or ref.ref_type == "tag")
        row.synced_at = now
        row.updated_at = now
        upserted += 1

    return upserted, deactivated
