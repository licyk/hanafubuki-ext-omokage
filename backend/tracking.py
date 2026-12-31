"""Map supported instance types and their resolved core locations to Omokage groups."""

from pathlib import Path

from omokage.embed import TrackedFolderGroup

FOLDERS = {
    "builtin:sd-webui": ("sdWebuiFolders", "outputs"),
    "builtin:comfyui": ("comfyuiFolders", "output"),
    "builtin:invokeai": ("invokeaiFolders", "outputs/images"),
    "builtin:fooocus": ("fooocusFolders", "outputs"),
}


def tracked_groups(instances, settings):
    if not settings.get("autoTrack", True):
        return ()
    result = []
    for instance in instances:
        family = FOLDERS.get(instance.get("type"))
        if family is None:
            continue
        if instance.get("availability", {}).get("state") != "available":
            continue
        if instance.get("lifecycle", {}).get("state") == "deleting":
            continue
        core_text = instance.get("components", {}).get("core", {}).get("path")
        if not core_text:
            continue
        core = Path(core_text)
        if not core.is_absolute():
            continue
        key, default = family
        configured = settings.get(key, default)
        paths = []
        for value in configured.split(";"):
            if not (value := value.strip()):
                continue
            path = Path(value).expanduser()
            paths.append(path if path.is_absolute() else core / path)
        if paths:
            result.append(TrackedFolderGroup(instance["id"], instance["name"], tuple(dict.fromkeys(paths))))
    return tuple(result)
