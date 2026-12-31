import json
from pathlib import Path

from tracking import FOLDERS, tracked_groups


def instance(root, family, name=None, **changes):
    return {
        "id": family,
        "instanceIdentity": "identity-" + changes.get("id", family),
        "type": family,
        "name": name or family,
        "availability": {"state": "available"},
        "lifecycle": {"state": "ready"},
        "running": False,
        "components": {"core": {"path": str(root)}},
        **changes,
    }


def test_exact_support_and_resolved_core_locations(tmp_path):
    instances = [instance(tmp_path / family.removeprefix("builtin:"), family) for family in FOLDERS]
    instances.extend(
        [
            instance(tmp_path, "builtin:sd-trainer"),
            instance(tmp_path, "plugin:adopted"),
            instance(tmp_path, "builtin:comfyui", lifecycle={"state": "deleting"}),
            instance(tmp_path, "builtin:invokeai", availability={"state": "unavailable"}),
        ]
    )
    groups = tracked_groups(instances, {})
    assert len(groups) == 4
    for group in groups:
        default = FOLDERS[group.id][1]
        assert group.paths == (tmp_path / group.id.removeprefix("builtin:") / default,)
    preferences = json.loads(Path("web/src/preferences.json").read_text(encoding="utf-8"))
    defaults = {item["key"]: item["default"] for item in preferences}
    for setting, default in FOLDERS.values():
        assert defaults[setting] == default


def test_user_settings_update_rename_and_remove_groups(tmp_path):
    core = tmp_path / "webui"
    shared = tmp_path / "shared"
    instances = [instance(core, "builtin:comfyui", "Comfy")]
    settings = {"comfyuiFolders": f"generated; {shared}; generated"}
    original = tracked_groups(instances, settings)
    assert original[0].paths == (core / "generated", shared)
    updated = tracked_groups([instance(core, "builtin:comfyui", "New name")], settings)
    assert updated[0].id == original[0].id
    assert updated[0].label == "New name"
    assert tracked_groups([], settings) == ()
    assert tracked_groups(instances, {"autoTrack": False}) == ()
    assert tracked_groups(instances, {"comfyuiFolders": ""}) == ()


def test_only_ready_instances_are_tracked(tmp_path):
    for state in ("created", "installing", "installFailed", "deleting"):
        assert not tracked_groups([instance(tmp_path, "builtin:comfyui", lifecycle={"state": state})], {})
    assert tracked_groups([instance(tmp_path, "builtin:comfyui", lifecycle={"state": "ready"})], {})
