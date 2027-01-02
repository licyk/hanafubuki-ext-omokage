import json
import zipfile
from pathlib import Path

import jsonschema
import pytest

from package import build, latest
from release import UPDATE_URL, ensure_newer, release_tag, verify_assets, version_parts


@pytest.fixture
def assets(tmp_path):
    archive = build(tmp_path)
    return tmp_path, archive


def test_tag_requires_a_matching_stable_manifest_version():
    tag = release_tag()
    assert release_tag(expected=tag) == tag
    with pytest.raises(ValueError, match="does not match"):
        release_tag(expected="v999.0.0")
    for invalid in ("1.2.3", "v1.2", "v1.02.3", "v1.2.3-rc1", "v1.2.3+build"):
        with pytest.raises(ValueError):
            version_parts(invalid)


def test_latest_version_cannot_move_backwards_or_repeat():
    ensure_newer("v0.1.10", "v0.1.9")
    for tag in ("v0.1.2", "v0.1.3"):
        with pytest.raises(ValueError, match="Refusing to publish"):
            ensure_newer(tag, "v0.1.3")


def test_release_assets_validated(assets):
    directory, _ = assets
    assert verify_assets(directory, release_tag()) == release_tag()


def test_release_rejects_mismatched_hash(assets):
    directory, archive = assets
    feed = directory / "latest.json"
    version = release_tag()[1:]
    content = latest(archive, version, UPDATE_URL)
    content[0]["sha256"] = "0" * 64
    feed.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(ValueError, match="New update feed"):
        verify_assets(directory)


def test_release_rejects_unexpected_files(assets):
    directory, _ = assets
    (directory / "other.zip").touch()
    with pytest.raises(ValueError, match="exactly"):
        verify_assets(directory)


def test_manifest_schema_and_native_bundle(assets):
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "extension.json").read_text(encoding="utf-8"))
    schema = json.loads(
        (root / "web/node_modules/@hanafubuki/extension-sdk/schemas/extension.schema.json").read_text(
            encoding="utf-8"
        )
    )
    jsonschema.validate(manifest, schema)
    assert manifest["engines"] == {"hanafubuki": ">=0.5.5", "sdk": ">=0.5.5"}
    with zipfile.ZipFile(assets[1]) as bundle:
        names = set(bundle.namelist())
        assert {
            "extension.json",
            "dist/index.js",
            "dist/style.css",
            "backend/main.py",
            "backend/bridge.py",
            "backend/tracking.py",
            "requirements.txt",
        } <= names
        assert not any(
            name.startswith(("web/", "ui/", "schemas/", "tests/")) or "__pycache__" in name for name in names
        )
        assert "hanafubuki-extension.toml" not in names
