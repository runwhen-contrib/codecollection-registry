"""Unit tests for app.services.runtime_images (temp directory fixture)."""
from pathlib import Path

import pytest

from app.services import runtime_images


@pytest.fixture(autouse=True)
def _clear_cache():
    runtime_images._RUNTIME_CACHE.clear()
    yield
    runtime_images._RUNTIME_CACHE.clear()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A minimal repository with one runtime and one plugin using it."""
    runtime_dir = tmp_path / "runtimes" / "universal"
    runtime_dir.mkdir(parents=True)
    runtime_dir.joinpath("runtime.yaml").write_text(
        "name: universal\n"
        "version: 1.1.4\n"
        "image: ghcr.io/runwhen-contrib/runwhen-plugins-runtime-universal\n",
        encoding="utf-8",
    )

    skill_dir = tmp_path / "plugins" / "demo" / "skills" / "demo-skill"
    skill_dir.mkdir(parents=True)
    skill_dir.joinpath("tasks.yaml").write_text(
        "runtime: universal@1\ntasks:\n  - name: hello\n",
        encoding="utf-8",
    )

    # A plugin with no runtime at all (template-only).
    (tmp_path / "plugins" / "template-only").mkdir(parents=True)
    return tmp_path


def test_runtime_name_strips_version():
    assert runtime_images.runtime_name("universal@1") == "universal"
    assert runtime_images.runtime_name("universal") == "universal"


def test_load_runtime_images(repo: Path):
    images = runtime_images.load_runtime_images(repo)
    assert images == {
        "universal": "ghcr.io/runwhen-contrib/runwhen-plugins-runtime-universal"
    }


def test_derive_plugin_image(repo: Path):
    image = runtime_images.derive_plugin_image(repo, plugin_path="plugins/demo", slug="demo")
    assert image == "ghcr.io/runwhen-contrib/runwhen-plugins-runtime-universal"


def test_derive_plugin_image_default_path(repo: Path):
    # Falls back to plugins/<slug> when plugin_path is omitted.
    image = runtime_images.derive_plugin_image(repo, slug="demo")
    assert image == "ghcr.io/runwhen-contrib/runwhen-plugins-runtime-universal"


def test_plugin_without_runtime_returns_none(repo: Path):
    assert runtime_images.derive_plugin_image(repo, slug="template-only") is None


def test_missing_plugin_dir_returns_none(repo: Path):
    # A plugin_path that does not exist resolves to no image.
    image = runtime_images.derive_plugin_image(repo, plugin_path="plugins/absent", slug="absent")
    assert image is None


def test_missing_repo_runtimes_returns_empty(tmp_path: Path):
    assert runtime_images.load_runtime_images(tmp_path) == {}
