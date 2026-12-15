"""Derive a plugin's container image from the runtimes its skills declare.

A V13 skill's ``tasks.yaml`` declares a runtime such as ``universal@1``. The
runtime's image lives in ``runtimes/<name>/runtime.yaml`` (field ``image``)
in the same repository. This module reads those two files so image sync can
track «plugin -> image» without hand-listing ``image_registry`` per plugin.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)

# repo path -> {runtime name: image}, populated on first read per clone.
_RUNTIME_CACHE: Dict[str, Dict[str, str]] = {}


def _read_yaml(path: Path) -> Dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 - best effort
        logger.warning(f"Failed to read {path}: {exc}")
        return {}


def runtime_name(runtime_spec: str) -> str:
    """``universal@1`` -> ``universal`` (version-tolerant)."""
    return str(runtime_spec).split("@", 1)[0].strip()


def load_runtime_images(repo_root) -> Dict[str, str]:
    """Return ``{runtime name: image}`` from ``runtimes/*/runtime.yaml``.

    Cached per clone (the temp checkout path is stable for the duration of a
    sync run), so repeated lookups do not re-read the files.
    """
    key = str(Path(repo_root).resolve())
    cached = _RUNTIME_CACHE.get(key)
    if cached is not None:
        return cached

    images: Dict[str, str] = {}
    runtimes_dir = Path(repo_root) / "runtimes"
    if runtimes_dir.is_dir():
        for runtime_dir in sorted(p for p in runtimes_dir.iterdir() if p.is_dir()):
            meta = _read_yaml(runtime_dir / "runtime.yaml")
            name = str(meta.get("name") or runtime_dir.name)
            image = meta.get("image")
            if image:
                images[name] = str(image)

    _RUNTIME_CACHE[key] = images
    return images


def plugin_runtime_specs(plugin_dir) -> List[str]:
    """Distinct ``runtime`` values declared by a plugin's skills."""
    skills_dir = Path(plugin_dir) / "skills"
    if not skills_dir.is_dir():
        return []

    specs: List[str] = []
    seen = set()
    for skill_dir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        tasks = _read_yaml(skill_dir / "tasks.yaml")
        spec = tasks.get("runtime")
        if spec and str(spec) not in seen:
            seen.add(str(spec))
            specs.append(str(spec))
    return specs


def derive_plugin_image(repo_root, plugin_path: Optional[str] = None, slug: Optional[str] = None) -> Optional[str]:
    """Image declared by the runtime a plugin's skills use, or None.

    A plugin with no runtime (no skills, or skills without a ``runtime``) and
    no explicit image returns None and is skipped by image sync — that is not
    an error.
    """
    if not plugin_path and not slug:
        return None

    plugin_dir = Path(repo_root) / (plugin_path or f"plugins/{slug}")
    if not plugin_dir.is_dir():
        return None

    images = load_runtime_images(repo_root)
    for spec in plugin_runtime_specs(plugin_dir):
        image = images.get(runtime_name(spec))
        if image:
            return image
    return None
