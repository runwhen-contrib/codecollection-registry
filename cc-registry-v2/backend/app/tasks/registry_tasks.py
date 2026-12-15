"""
Registry Task System - Sync and Parse Collections/Codebundles

This is the CANONICAL code path for syncing and parsing codebundles.
All tasks here use the shared Celery app from celery_app.py.
"""
import os
import yaml
import tempfile
import logging
import subprocess
from typing import Dict, Any, List, Optional
from datetime import datetime
from git import Repo
import requests

from app.core.config import settings
from app.core.database import SessionLocal
from app.core import plugin_sources as plugin_source_loader
from app.models import Plugin, Codebundle, RawRepositoryData
from app.models.version import PluginVersion
from app.tasks.plugin_sync import (
    clone_repository_cached,
    deactivate_stale_codebundles,
    iter_source_plugins,
    parse_collection_plugin,
    sync_plugin_collection,
)

logger = logging.getLogger(__name__)

# Use the shared Celery app (single instance for the entire application)
from app.tasks.celery_app import celery_app

def _create_display_name(name: str) -> str:
    """Create a display name from a codebundle name"""
    import re
    display_words = []
    words = re.split(r'[-_]', name)
    
    for word in words:
        if word:
            camel_words = re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\b)', word)
            if camel_words:
                display_words.extend([w.capitalize() for w in camel_words])
            else:
                display_words.append(word.capitalize())
    
    return ' '.join(display_words)

def _parse_robot_file_content(content: str, file_path: str, collection_slug: str = None) -> Optional[Dict[str, Any]]:
    """Parse Robot Framework file content using the WORKING parser from generate_registry.py"""
    from app.tasks.fixed_parser import parse_robot_file_content
    return parse_robot_file_content(content, file_path, collection_slug)


def _validate_git_url(git_url: str, collection_slug: str) -> Optional[str]:
    """Sanity-check a CC's git_url at YAML ingestion time.

    Returns None if the URL resolves (HTTP 200/301/302), or an
    error string if it doesn't. The check is intentionally lenient:

      - HEAD before GET (cheap; GitHub returns the same status codes).
      - Short timeout (5s) — sync_all_collections_task runs ~30 CCs and
        we don't want one DNS hang to stall the whole sync.
      - Network errors are reported but never fatal: a transient outage
        shouldn't make a sync fail. We log + collect the error and let
        the rest of the task continue.

    This is the guard that would have caught the stewartshea typo
    (`rw-cli-codecollectionn`) at ingestion time, before image-sync
    started silently skipping the bad entry.
    """
    if not git_url:
        return "missing git_url"
    if not git_url.startswith(("http://", "https://")):
        return f"git_url {git_url!r} is not an http(s) URL"
    try:
        resp = requests.head(git_url, allow_redirects=True, timeout=5)
        if resp.status_code in (200, 301, 302):
            return None
        if resp.status_code == 404:
            return (
                f"git_url returned 404 — repository does not exist or is "
                f"private without auth (got {git_url})"
            )
        return f"git_url returned HTTP {resp.status_code} for {git_url}"
    except requests.RequestException as e:
        return f"git_url request failed: {type(e).__name__}: {e}"

@celery_app.task(bind=True)
def sync_all_plugins_task(self):
    """
    Sync every plugin in every configured source into Plugin rows.

    Sources come from plugins.yaml (see app/core/plugin_sources.py). With
    `discover: auto` every `plugins/*/plugin.yaml` in a repository becomes a
    row; explicit entries and `overrides:` win over what the repository
    declares. Repositories are cloned once per (git_url, git_ref) to walk
    them.

    NOT updated here: `image_registry`. That field is not a column on
    Plugin; image refs are stored per-version on
    PluginVersion by `sync_plugin_image_tags_task`, which derives them from
    the runtimes a plugin's skills declare. See docs/CCV.md.
    """
    try:
        logger.info(f"Starting sync_all_plugins_task {self.request.id}")

        # Missing config is a hard failure — raise so the task is recorded as
        # FAILURE in Celery + task_executions, rather than silently returning
        # SUCCESS with an empty payload nobody checks.
        cfg_path = plugin_source_loader.resolve_config_path()
        if cfg_path is None:
            raise FileNotFoundError("plugins.yaml not found in any known location")
        sources = plugin_source_loader.load_plugin_sources()
        logger.info(f"Loaded {len(sources)} plugin source(s) from {cfg_path}")

        plugins_synced = 0
        synced_slugs: set = set()
        # Collect per-plugin ingestion warnings so the task result surfaces
        # them in one place (task_executions.result). Non-fatal: a single
        # plugin with a bad git_url shouldn't block the rest of the sync.
        ingestion_warnings: List[Dict[str, str]] = []
        validated_urls: set = set()
        db = SessionLocal()
        clone_cache: Dict[tuple, Optional[str]] = {}

        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                for source, repo_path, spec in iter_source_plugins(sources, tmp_dir, clone_cache):
                    collection_slug = spec.slug
                    if not collection_slug:
                        logger.warning("Skipping plugin with missing slug")
                        continue

                    # Validate the git_url once per source (it is shared by
                    # every discovered plugin). Catches typos at the earliest
                    # point instead of letting them silently break image-sync.
                    if source.git_url not in validated_urls:
                        validated_urls.add(source.git_url)
                        url_err = _validate_git_url(source.git_url, collection_slug)
                        if url_err:
                            logger.warning(f"[{collection_slug}] git_url validation failed: {url_err}")
                            ingestion_warnings.append({
                                "slug": collection_slug,
                                "git_url": source.git_url,
                                "error": url_err,
                            })

                    # Visibility defaults to 'public' if omitted; only ever
                    # take on the values declared in config so a plugin can be
                    # toggled hidden/public by re-deploying config alone.
                    visibility = spec.visibility or "public"
                    if visibility not in ("public", "hidden"):
                        logger.warning(
                            f"Unknown visibility {visibility!r} for {collection_slug}, defaulting to 'public'"
                        )
                        visibility = "public"

                    # `last_synced` is OWNED by this task. It means "when was
                    # this plugin last (re-)ingested from config". Per-version
                    # image refreshes and stats reads do NOT bump it.
                    now = datetime.utcnow()

                    plugin = db.query(Plugin).filter(
                        Plugin.slug == collection_slug
                    ).first()

                    if not plugin:
                        plugin = Plugin(
                            name=spec.name or collection_slug,
                            slug=collection_slug,
                            git_url=source.git_url,
                            description=spec.description,
                            owner=spec.owner,
                            owner_email=spec.owner_email,
                            owner_icon=spec.owner_icon,
                            git_ref=spec.git_ref or "main",
                            visibility=visibility,
                            is_active=True,
                            last_synced=now,
                        )
                        db.add(plugin)
                        logger.info(f"Created collection: {collection_slug} (visibility={visibility})")
                    else:
                        plugin.name = spec.name or collection_slug
                        plugin.git_url = source.git_url
                        plugin.description = spec.description
                        plugin.owner = spec.owner
                        plugin.owner_email = spec.owner_email
                        plugin.owner_icon = spec.owner_icon
                        plugin.git_ref = spec.git_ref or "main"
                        plugin.visibility = visibility
                        plugin.is_active = True
                        plugin.last_synced = now
                        logger.info(f"Updated collection: {collection_slug} (visibility={visibility})")

                    db.commit()
                    plugins_synced += 1
                    synced_slugs.add(collection_slug)

            # Collections removed from config are retired rather than deleted,
            # so their historical versions/metrics stay intact.
            stale_plugins = []
            if synced_slugs:
                stale_plugins = db.query(Plugin).filter(
                    Plugin.is_active == True,  # noqa: E712 - SQLAlchemy comparison
                    Plugin.slug.notin_(synced_slugs),
                ).all()
            for stale in stale_plugins:
                stale.is_active = False
                # Public endpoints filter on Codebundle.is_active but not on
                # the parent collection, so retire its Skills too —
                # otherwise a collection removed from config keeps showing.
                db.query(Codebundle).filter(
                    Codebundle.plugin_id == stale.id,
                    Codebundle.is_active == True,  # noqa: E712 - SQLAlchemy comparison
                ).update({Codebundle.is_active: False}, synchronize_session=False)
                logger.info(f"Deactivated collection no longer in config: {stale.slug}")
            if stale_plugins:
                db.commit()

            logger.info(
                f"Synced {plugins_synced} collections "
                f"({len(ingestion_warnings)} ingestion warning(s), "
                f"{len(stale_plugins)} deactivated)"
            )
            return {
                "status": "success",
                # `plugins_*` are canonical; `collections_*` are the legacy
                # aliases, removed in the release after this one.
                "plugins_synced": plugins_synced,
                "plugins_deactivated": len(stale_plugins),
                "collections_synced": plugins_synced,
                "collections_deactivated": len(stale_plugins),
                "ingestion_warnings": ingestion_warnings,
            }

        finally:
            db.close()

    except Exception:
        # logger.exception captures the full traceback into the log. The bare
        # `raise` re-throws so Celery marks the task FAILURE (persisted to
        # task_executions by celery_app.py's failure handler).
        logger.exception("sync_all_plugins_task failed")
        raise

@celery_app.task(bind=True)
def parse_all_plugins_task(self):
    """
    Parse all codebundles from plugins:
    - Clone each plugin repository
    - Parse robot files and create/update Codebundle records
    - Extract tasks, metadata, discovery config
    """
    try:
        logger.info(f"Starting parse_all_plugins_task {self.request.id}")
        
        db = SessionLocal()
        codebundles_created = 0
        codebundles_updated = 0
        codebundles_deactivated = 0
        
        try:
            cfg_path = plugin_source_loader.resolve_config_path()
            if cfg_path is None:
                raise FileNotFoundError("plugins.yaml not found in any known location")
            sources = plugin_source_loader.load_plugin_sources()
            logger.info(f"Found {len(sources)} plugin source(s) to parse from {cfg_path}")

            # One clone per (git_url, git_ref). V13 plugins share the
            # `runwhen-plugins` monorepo, so all 20 plugins clone once. The
            # resolved spec carries `plugin_path`, so no config read is
            # needed here to locate a plugin inside its repository.
            clone_cache: Dict[tuple, Optional[str]] = {}
            with tempfile.TemporaryDirectory() as tmp_dir:
                for source, repo_path, spec in iter_source_plugins(sources, tmp_dir, clone_cache):
                    plugin = db.query(Plugin).filter(
                        Plugin.slug == spec.slug
                    ).first()
                    if not plugin:
                        logger.warning(
                            f"[{spec.slug}] not in DB yet (run sync first); skipping"
                        )
                        continue
                    try:
                        # --- V13 plugins: plugins/<slug>/skills/<skill> ---
                        plugin_parsed = parse_collection_plugin(
                            repo_path,
                            spec.slug,
                            git_url=source.git_url,
                            git_ref=spec.git_ref,
                            plugin_path=spec.plugin_path,
                        )
                        if plugin_parsed is not None:
                            git_date = _get_git_last_commit_date(
                                repo_path, plugin_parsed.get("plugin_path", f"plugins/{plugin.slug}")
                            )
                            created, updated, deactivated = sync_plugin_collection(
                                db, plugin, repo_path, plugin_parsed, git_date
                            )
                            codebundles_created += created
                            codebundles_updated += updated
                            codebundles_deactivated += deactivated
                            db.commit()
                            logger.info(
                                f"[{plugin.slug}] {len(plugin_parsed.get('skills', []))} skills "
                                f"({created} created, {updated} updated, {deactivated} deactivated)"
                            )
                            if plugin_parsed.get("errors"):
                                logger.warning(
                                    f"[{plugin.slug}] plugin parse errors: {plugin_parsed['errors']}"
                                )
                            continue

                        # --- Legacy fallback: codebundles/<bundle>/runbook.robot ---
                        codebundles_dir = os.path.join(repo_path, 'codebundles')
                        if not os.path.exists(codebundles_dir):
                            logger.warning(f"No plugin or codebundles directory in {plugin.slug}")
                            continue
                        
                        legacy_active_slugs = set()
                        for bundle_name in os.listdir(codebundles_dir):
                            bundle_path = os.path.join(codebundles_dir, bundle_name)
                            if not os.path.isdir(bundle_path):
                                continue
                            
                            runbook_path = os.path.join(bundle_path, 'runbook.robot')
                            sli_path = os.path.join(bundle_path, 'sli.robot')
                            
                            has_runbook = os.path.exists(runbook_path)
                            has_sli = os.path.exists(sli_path)
                            
                            if not has_runbook and not has_sli:
                                continue
                            
                            # Parse robot files
                            runbook_parsed = None
                            if has_runbook:
                                with open(runbook_path, 'r', encoding='utf-8') as f:
                                    content = f.read()
                                relative_path = f"codebundles/{bundle_name}/runbook.robot"
                                runbook_parsed = _parse_robot_file_content(content, relative_path, plugin.slug)
                            
                            sli_parsed = None
                            if has_sli:
                                with open(sli_path, 'r', encoding='utf-8') as f:
                                    content = f.read()
                                relative_path = f"codebundles/{bundle_name}/sli.robot"
                                sli_parsed = _parse_robot_file_content(content, relative_path, plugin.slug)
                            
                            primary_parsed = runbook_parsed or sli_parsed
                            if not primary_parsed:
                                continue
                            
                            # Extract tasks
                            taskset_tasks = runbook_parsed.get('tasks', []) if runbook_parsed else []
                            sli_tasks = sli_parsed.get('tasks', []) if sli_parsed else []
                            
                            support_tags = list(set(
                                (runbook_parsed.get('support_tags', []) if runbook_parsed else []) +
                                (sli_parsed.get('support_tags', []) if sli_parsed else [])
                            ))
                            
                            # Read README
                            readme_content = ""
                            readme_path_file = os.path.join(bundle_path, "README.md")
                            if os.path.exists(readme_path_file):
                                with open(readme_path_file, 'r', encoding='utf-8') as f:
                                    readme_content = f.read()
                            
                            # Create/update codebundle
                            existing = db.query(Codebundle).filter(
                                Codebundle.slug == primary_parsed['slug'],
                                Codebundle.plugin_id == plugin.id
                            ).first()
                            
                            runbook_source_url = f"{plugin.git_url.rstrip('/').removesuffix('.git')}/tree/{plugin.git_ref or 'main'}/codebundles/{bundle_name}"
                            legacy_active_slugs.add(primary_parsed['slug'])
                            
                            # Get git date
                            git_date = _get_git_last_commit_date(repo_path, f"codebundles/{bundle_name}")
                            
                            if existing:
                                existing.name = primary_parsed.get('name', bundle_name)
                                existing.display_name = primary_parsed.get('display_name', bundle_name)
                                existing.description = primary_parsed.get('description', '')
                                existing.doc = primary_parsed.get('doc', '')
                                existing.readme = readme_content
                                existing.author = primary_parsed.get('author', '')
                                existing.support_tags = support_tags
                                existing.tasks = taskset_tasks
                                existing.slis = sli_tasks
                                existing.task_count = len(taskset_tasks)
                                existing.sli_count = len(sli_tasks)
                                existing.runbook_source_url = runbook_source_url
                                existing.user_variables = primary_parsed.get('user_variables', [])
                                existing.data_classifications = (
                                    runbook_parsed.get('data_classifications', {}) if runbook_parsed else {}
                                )  # Extract user variables
                                if git_date:
                                    existing.git_updated_at = git_date
                                codebundles_updated += 1
                            else:
                                codebundle = Codebundle(
                                    name=primary_parsed.get('name', bundle_name),
                                    slug=primary_parsed['slug'],
                                    display_name=primary_parsed.get('display_name', bundle_name),
                                    description=primary_parsed.get('description', ''),
                                    doc=primary_parsed.get('doc', ''),
                                    readme=readme_content,
                                    author=primary_parsed.get('author', ''),
                                    support_tags=support_tags,
                                    tasks=taskset_tasks,
                                    slis=sli_tasks,
                                    task_count=len(taskset_tasks),
                                    sli_count=len(sli_tasks),
                                    plugin_id=plugin.id,
                                    runbook_source_url=runbook_source_url,
                                    user_variables=primary_parsed.get('user_variables', []),
                                    data_classifications=(
                                        runbook_parsed.get('data_classifications', {}) if runbook_parsed else {}
                                    ),
                                    is_active=True,
                                    git_updated_at=git_date
                                )
                                db.add(codebundle)
                                codebundles_created += 1
                            
                            db.commit()

                        # Retire legacy codebundles removed from the repo.
                        codebundles_deactivated += deactivate_stale_codebundles(
                            db, plugin, list(legacy_active_slugs)
                        )
                        db.commit()
                            
                    except Exception as e:
                        logger.error(f"Error processing collection {plugin.slug}: {e}")
                        continue
            
            logger.info(
                f"Parsed codebundles: {codebundles_created} created, "
                f"{codebundles_updated} updated, {codebundles_deactivated} deactivated"
            )
            return {
                "status": "success",
                "codebundles_created": codebundles_created,
                "codebundles_updated": codebundles_updated,
                "codebundles_deactivated": codebundles_deactivated,
            }

        finally:
            db.close()

    except Exception:
        logger.exception("parse_all_plugins_task failed")
        raise

def _get_git_last_commit_date(repo_path: str, folder_path: str) -> Optional[datetime]:
    """Get the last commit date for files in a folder, excluding meta.yml"""
    import subprocess
    try:
        result = subprocess.run(
            ['git', 'log', '-1', '--format=%ct', '--', folder_path,
             f':(exclude){folder_path}/meta.yml',
             f':(exclude){folder_path}/meta.yaml'],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=10
        )
        if result.returncode == 0 and result.stdout.strip():
            timestamp = int(result.stdout.strip())
            return datetime.fromtimestamp(timestamp)
    except Exception as e:
        logger.warning(f"Could not get git date for {folder_path}: {e}")
    return None

def _parse_runwhen_discovery(db, plugin_slug: str, codebundle_name: str) -> Dict[str, Any]:
    """Parse .runwhen directory for discovery configuration"""
    return {}


# ---------------------------------------------------------------------------
# Legacy task-name aliases (removed in the release after this one).
#
# A stale `schedules.yaml` shipped in a ConfigMap may still name the old
# dotted paths. These thin, explicitly-named aliases keep those schedules
# resolving for one release while the canonical names above are adopted.
# ---------------------------------------------------------------------------
@celery_app.task(name="app.tasks.registry_tasks.sync_all_collections_task")
def sync_all_collections_task(*args, **kwargs):
    """Deprecated alias for `sync_all_plugins_task`."""
    return sync_all_plugins_task(*args, **kwargs)


@celery_app.task(name="app.tasks.registry_tasks.parse_all_codebundles_task")
def parse_all_codebundles_task(*args, **kwargs):
    """Deprecated alias for `parse_all_plugins_task`."""
    return parse_all_plugins_task(*args, **kwargs)
