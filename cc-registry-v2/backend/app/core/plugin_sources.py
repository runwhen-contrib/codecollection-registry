"""Load registry plugin sources from ``plugins.yaml``.

One source is one git repository that holds one or more V13 plugins. A
source can either *discover* every ``plugins/*/plugin.yaml`` in the repo
(``discover: auto``) or carry an explicit list of single-plugin entries
(``plugins:`` / a legacy ``slug:``). Only plugins that must differ from
what the repository declares need a per-plugin ``overrides:`` entry.

Config-file resolution (logged at INFO by :func:`resolve_config_path`):

  1. ``settings.PLUGIN_SOURCES_FILE`` (env ``PLUGIN_SOURCES_FILE``)
  2. ``settings.CODECOLLECTIONS_FILE`` - legacy fallback; its
     ``codecollections:`` key is still read for one release
  3. ``/app/plugins.yaml`` - the file baked into the backend image
  4. source-checkout / devcontainer paths, so local dev and tests find the
     repo-root ``plugins.yaml`` without any env configuration

The parsed file is cached by ``(mtime, size)`` so repeated task invocations
re-read it only when it actually changes on disk.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from app.core.config import settings

logger = logging.getLogger(__name__)

# Fields copied from an explicit `plugins:` / legacy entry onto one spec.
_SPEC_FIELDS = (
    "slug",
    "name",
    "description",
    "plugin_path",
    "git_ref",
    "owner",
    "owner_icon",
    "owner_email",
    "visibility",
    "image_source",
    "image_registry",
    "default_ref",
)

# Fields a per-plugin `overrides:` entry may set.
_OVERRIDE_FIELDS = (
    "name",
    "description",
    "visibility",
    "git_ref",
    "plugin_path",
    "image_source",
    "image_registry",
    "default_ref",
)


@dataclass
class PluginSource:
    """One git repository that contributes plugins to the registry."""

    name: str
    git_url: str
    git_ref: str = "main"
    owner: str = ""
    owner_icon: str = ""
    owner_email: str = ""
    discover: Optional[str] = None
    visibility: str = "public"
    overrides: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    explicit: List[Dict[str, Any]] = field(default_factory=list)
    # Source-level image/ref defaults inherited by every plugin in the repo.
    image_source: Optional[str] = None
    image_registry: Optional[str] = None
    default_ref: Optional[str] = None


@dataclass
class PluginSourceEntry:
    """A single plugin resolved from a source (discovered or explicit)."""

    slug: str
    name: str
    description: str = ""
    plugin_path: Optional[str] = None
    git_ref: str = "main"
    owner: str = ""
    owner_icon: str = ""
    owner_email: str = ""
    visibility: str = "public"
    image_source: Optional[str] = None
    image_registry: Optional[str] = None
    default_ref: Optional[str] = None
    override_applied: bool = False
    version: Optional[str] = None
    license: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "plugin_path": self.plugin_path,
            "git_ref": self.git_ref,
            "owner": self.owner,
            "owner_icon": self.owner_icon,
            "owner_email": self.owner_email,
            "visibility": self.visibility,
            "image_source": self.image_source,
            "image_registry": self.image_registry,
            "default_ref": self.default_ref,
            "override_applied": self.override_applied,
            "version": self.version,
            "license": self.license,
        }


# ---------------------------------------------------------------------------
# Display names
# ---------------------------------------------------------------------------
def _display_name(slug: str) -> str:
    """Display name for a plugin slug, using the shared brand/acronym map.

    ``kubernetes`` -> ``Kubernetes``; ``aws`` -> ``AWS``;
    ``carbon-black-app-control`` -> ``Carbon Black App Control``. Imported
    lazily to avoid an import cycle with ``app.tasks`` (whose package
    ``__init__`` imports the registry tasks that import this module).
    """
    try:
        from app.tasks.plugin_parser import _create_display_name

        return _create_display_name(slug)
    except Exception:  # noqa: BLE001 - display name is cosmetic
        return slug


def _read_yaml(path: Path) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 - best effort
        logger.warning(f"Failed to read {path}: {exc}")
        return {}


# ---------------------------------------------------------------------------
# Config-file resolution + parse cache
# ---------------------------------------------------------------------------
def _candidate_paths() -> List[Path]:
    """Ordered config-file candidates (first existing wins).

    ``parents`` is indexed defensively: inside the container the module lives
    at ``/app/app/core``, whose parents are only ``/app/app``, ``/app`` and
    ``/``, so a bare ``parents[3]`` raised ``IndexError``.
    """
    core_dir = Path(__file__).resolve().parent          # .../app/core
    parents = list(core_dir.parents)
    backend_dir = parents[1] if len(parents) > 1 else core_dir
    cc_registry_dir = parents[2] if len(parents) > 2 else backend_dir
    repo_root = parents[3] if len(parents) > 3 else cc_registry_dir

    raw = [
        Path(settings.PLUGIN_SOURCES_FILE),
        Path(settings.CODECOLLECTIONS_FILE),
        Path("/app/plugins.yaml"),
        Path("/workspaces/codecollection-registry/plugins.yaml"),
        repo_root / "plugins.yaml",
        cc_registry_dir / "plugins.yaml",
        backend_dir / "plugins.yaml",
    ]

    seen = set()
    candidates: List[Path] = []
    for path in raw:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(path)
    return candidates


def resolve_config_path() -> Optional[Path]:
    """Return the plugins config file to use, or None when none exists."""
    for path in _candidate_paths():
        if path.is_file():
            logger.info(f"Plugin sources config: using {path}")
            return path
    logger.error(
        "No plugin sources config found. Tried: %s",
        ", ".join(str(p) for p in _candidate_paths()),
    )
    return None


_CONFIG_CACHE: Dict[str, tuple] = {}


def _load_raw(path: Path) -> Dict[str, Any]:
    """Read + cache the config file, keyed by mtime and size."""
    try:
        stat = path.stat()
    except OSError as exc:
        logger.warning(f"Could not stat {path}: {exc}")
        return {}

    key = str(path)
    cached = _CONFIG_CACHE.get(key)
    if cached and cached[0] == stat.st_mtime and cached[1] == stat.st_size:
        return cached[2]

    data = _read_yaml(path)
    _CONFIG_CACHE[key] = (stat.st_mtime, stat.st_size, data)
    return data


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def _parse_source(raw: Dict[str, Any]) -> Optional[PluginSource]:
    if not raw.get("git_url"):
        logger.warning(f"Skipping plugin source without git_url: {raw.get('name')!r}")
        return None

    explicit: List[Dict[str, Any]] = []
    plugins = raw.get("plugins")
    if isinstance(plugins, list):
        explicit = [dict(p) for p in plugins if isinstance(p, dict)]
    elif raw.get("slug"):
        # A single-plugin source written at the top level (legacy style).
        explicit = [{k: raw[k] for k in _SPEC_FIELDS if raw.get(k) is not None}]

    overrides = raw.get("overrides")
    if not isinstance(overrides, dict):
        overrides = {}

    return PluginSource(
        name=raw.get("name") or raw.get("git_url") or "",
        git_url=raw["git_url"],
        git_ref=raw.get("git_ref") or "main",
        owner=raw.get("owner", "") or "",
        owner_icon=raw.get("owner_icon", "") or "",
        owner_email=raw.get("owner_email", "") or "",
        discover=(str(raw.get("discover")).lower() if raw.get("discover") else None),
        visibility=raw.get("visibility") or "public",
        overrides={str(k): (v if isinstance(v, dict) else {}) for k, v in overrides.items()},
        explicit=explicit,
        image_source=raw.get("image_source"),
        image_registry=raw.get("image_registry"),
        default_ref=raw.get("default_ref"),
    )


def _parse_legacy_source(raw: Dict[str, Any]) -> Optional[PluginSource]:
    """Map one legacy flat ``codecollections:`` entry onto a source.

    The old file carried one flat entry per plugin. Each becomes a source
    with a single explicit ``plugins:`` entry so downstream code has a
    single shape to consume.
    """
    if not raw.get("git_url"):
        logger.warning(f"Skipping legacy entry without git_url: {raw.get('slug')!r}")
        return None

    explicit = {k: raw[k] for k in _SPEC_FIELDS if raw.get(k) is not None}
    return PluginSource(
        name=raw.get("name") or raw.get("slug") or "",
        git_url=raw["git_url"],
        git_ref=raw.get("git_ref") or "main",
        owner=raw.get("owner", "") or "",
        owner_icon=raw.get("owner_icon", "") or "",
        owner_email=raw.get("owner_email", "") or "",
        discover=None,
        visibility=raw.get("visibility") or "public",
        overrides={},
        explicit=[explicit],
        image_source=raw.get("image_source"),
        image_registry=raw.get("image_registry"),
        default_ref=raw.get("default_ref"),
    )


def load_plugin_sources() -> List[PluginSource]:
    """Load and parse every plugin source from the config file."""
    path = resolve_config_path()
    if not path:
        return []

    data = _load_raw(path)
    if isinstance(data.get("plugin_sources"), list):
        sources = [
            _parse_source(entry)
            for entry in data["plugin_sources"]
            if isinstance(entry, dict)
        ]
        return [s for s in sources if s is not None]

    if isinstance(data.get("codecollections"), list):
        logger.warning(
            "Config %s still uses the legacy `codecollections:` key. It is "
            "read for one release; migrate to `plugin_sources:` with "
            "`discover: auto` (see plugins.yaml).",
            path,
        )
        legacy = [
            _parse_legacy_source(entry)
            for entry in data["codecollections"]
            if isinstance(entry, dict)
        ]
        return [s for s in legacy if s is not None]

    logger.warning(f"No `plugin_sources:` or legacy `codecollections:` key in {path}")
    return []


# ---------------------------------------------------------------------------
# Discovery + resolution
# ---------------------------------------------------------------------------
def discover_plugins(repo_root: Path, source: PluginSource) -> List[Dict[str, Any]]:
    """Walk ``repo_root/plugins/*/plugin.yaml`` and return plugin specs.

    Every directory with a ``plugin.yaml`` becomes a plugin, even when it
    has no ``skills/`` (e.g. ``core``, ``misc``). Source defaults and any
    ``overrides[slug]`` are merged on top of the ``plugin.yaml`` metadata.
    """
    plugins_dir = Path(repo_root) / "plugins"
    if not plugins_dir.is_dir():
        return []

    discovered: List[Dict[str, Any]] = []
    for plugin_dir in sorted(p for p in plugins_dir.iterdir() if p.is_dir()):
        plugin_yaml = plugin_dir / "plugin.yaml"
        if not plugin_yaml.is_file():
            continue  # a repo file, not a plugin

        meta = _read_yaml(plugin_yaml)
        slug = plugin_dir.name

        spec: Dict[str, Any] = {
            "slug": slug,
            "name": _display_name(slug),
            "description": meta.get("description", "") or "",
            "plugin_path": f"plugins/{slug}",
            "git_ref": source.git_ref or "main",
            "owner": source.owner,
            "owner_icon": source.owner_icon,
            "owner_email": source.owner_email,
            "visibility": source.visibility or "public",
            "image_source": source.image_source,
            "image_registry": source.image_registry,
            "default_ref": source.default_ref,
            "version": meta.get("version"),
            "license": meta.get("license"),
            "override_applied": False,
        }

        override = (source.overrides or {}).get(slug)
        if override:
            for key in _OVERRIDE_FIELDS:
                if override.get(key) is not None:
                    spec[key] = override[key]
            spec["override_applied"] = True

        discovered.append(spec)
    return discovered


def _default_plugin_path(repo_root: Path, slug: str) -> Optional[str]:
    if (Path(repo_root) / "plugins" / slug / "plugin.yaml").is_file():
        return f"plugins/{slug}"
    return None


def _source_defaults(source: PluginSource) -> Dict[str, Any]:
    return {
        "git_ref": source.git_ref or "main",
        "owner": source.owner,
        "owner_icon": source.owner_icon,
        "owner_email": source.owner_email,
        "visibility": source.visibility or "public",
        "image_source": source.image_source,
        "image_registry": source.image_registry,
        "default_ref": source.default_ref,
    }


def resolve_plugin_sources(repo_root: Path, source: PluginSource) -> List[PluginSourceEntry]:
    """Resolve one repository into its final list of plugin specs.

    Combines ``discover: auto`` results with the source's explicit entries.
    An explicit entry always wins over a discovered plugin of the same slug.
    """
    repo_root = Path(repo_root)

    by_slug: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    if (source.discover or "").lower() == "auto":
        for spec in discover_plugins(repo_root, source):
            by_slug[spec["slug"]] = spec
            order.append(spec["slug"])

    defaults = _source_defaults(source)
    for raw in source.explicit or []:
        slug = raw.get("slug")
        if not slug:
            logger.warning(f"Skipping explicit plugin without slug in source {source.name!r}")
            continue

        merged: Dict[str, Any] = {}
        if slug in by_slug:
            merged.update(by_slug[slug])
        for key, value in defaults.items():
            merged.setdefault(key, value)
        for key in _SPEC_FIELDS:
            if raw.get(key) is not None:
                merged[key] = raw[key]

        merged["slug"] = slug
        merged.setdefault("name", _display_name(slug))
        if merged.get("plugin_path") is None:
            merged["plugin_path"] = _default_plugin_path(repo_root, slug)
        # An explicit entry is authoritative for this plugin.
        merged["override_applied"] = True

        if slug not in by_slug:
            order.append(slug)
        by_slug[slug] = merged

    entries: List[PluginSourceEntry] = []
    for slug in order:
        spec = by_slug[slug]
        entries.append(
            PluginSourceEntry(
                slug=spec["slug"],
                name=spec.get("name") or spec["slug"],
                description=spec.get("description", "") or "",
                plugin_path=spec.get("plugin_path"),
                git_ref=spec.get("git_ref") or "main",
                owner=spec.get("owner", "") or "",
                owner_icon=spec.get("owner_icon", "") or "",
                owner_email=spec.get("owner_email", "") or "",
                visibility=spec.get("visibility") or "public",
                image_source=spec.get("image_source"),
                image_registry=spec.get("image_registry"),
                default_ref=spec.get("default_ref"),
                override_applied=bool(spec.get("override_applied")),
                version=spec.get("version"),
                license=spec.get("license"),
            )
        )
    return entries
