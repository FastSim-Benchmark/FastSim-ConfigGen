"""Verified local job loading and explicit native validation gates."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .core import ConversionError, assemble, fields, mapping, name, require, vector
from .native import validate_native
from .oss import verify_objects

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
_CONFIG_SUFFIXES = {".yaml", ".yml", ".json", ".toml"}
_USD_SUFFIXES = {".usd", ".usda", ".usdc"}
_FILE_SUFFIXES = (
    _CONFIG_SUFFIXES
    | _USD_SUFFIXES
    | {
        ".png",
        ".jpg",
        ".jpeg",
        ".exr",
        ".hdr",
        ".bmp",
        ".tga",
        ".urdf",
        ".xml",
        ".stl",
        ".obj",
        ".mtl",
        ".glb",
        ".gltf",
        ".bin",
        ".dae",
        ".mdl",
        ".ply",
        ".usdz",
    }
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    result = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                result.update(block)
    except OSError as error:
        raise ConversionError("INPUT_UNREADABLE", str(path), "verified file cannot be read") from error
    return result.hexdigest()


def _unchanged(inventory: dict[Path, dict]) -> None:
    for path, item in inventory.items():
        require(
            path.is_file() and file_digest(path) == item["sha256"],
            "INPUT_CHANGED",
            str(path),
            "verified local content changed",
        )


def _pairs(items: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in items:
        require(key not in result, "DUPLICATE_KEY", key, "JSON keys must be unique")
        result[key] = value
    return result


def _constant(value: str) -> None:
    raise ConversionError("NONFINITE_JSON", "$", f"invalid JSON numeric constant {value}")


def _finite_float(value: str) -> float:
    result = float(value)
    require(math.isfinite(result), "NONFINITE_JSON", "$", "JSON exponent exceeds finite floating-point range")
    return result


def read_json(data: bytes, path: str) -> Any:
    require(len(data) <= MAX_DOCUMENT_BYTES, "DOCUMENT_TOO_LARGE", path, "maximum document size is 16 MiB")
    try:
        return json.loads(
            data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_finite_float
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ConversionError("INVALID_JSON", path, "expected bounded UTF-8 JSON") from error


def _document(path: Path, inventory: dict[Path, dict]) -> Any:
    require(path in inventory, "UNVERIFIED_INPUT", str(path), "file has no verified OSS inventory entry")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_DOCUMENT_BYTES + 1)
    except OSError as error:
        raise ConversionError("INPUT_UNREADABLE", str(path), "verified local input cannot be read") from error
    require(len(data) <= MAX_DOCUMENT_BYTES, "DOCUMENT_TOO_LARGE", str(path), "maximum document size is 16 MiB")
    require(
        digest(data) == inventory[path]["sha256"], "INPUT_CHANGED", str(path), "input changed after OSS verification"
    )
    if path.suffix.lower() == ".json":
        return read_json(data, str(path))
    require(path.suffix.lower() in _CONFIG_SUFFIXES, "CONFIG_FORMAT", str(path), "expected YAML, JSON, or TOML")
    try:
        from fastsim.config import ConfigCompileError, infer_config_format, load_config_text
    except ImportError as error:
        raise ConversionError(
            "HOST_REQUIRED", str(path), "the existing FastSim host must provide configuration parsing"
        ) from error
    try:
        return load_config_text(data.decode("utf-8"), config_format=infer_config_format(path), source=str(path)).data
    except (ConfigCompileError, UnicodeError) as error:
        raise ConversionError("INVALID_CONFIG", str(path), str(error)) from error


def _local_reference(value: str, base: Path, *, root: Path | None = None) -> Path:
    # Fragments select a solver profile; the physical file remains the same.
    if value.startswith("root_dir://"):
        require(root is not None, "ROOT_DIR_REQUIRED", value, "root_dir reference has no explicit root")
        assert root is not None
        return (root / value.removeprefix("root_dir://")).resolve()
    parsed = urlsplit(value)
    require(
        parsed.scheme in {"", "file"} and not parsed.netloc and not parsed.query,
        "LOCAL_REFERENCE_REQUIRED",
        value,
        "first version requires explicit local files; remote/custom asset resolvers are unsupported",
    )
    path = Path(unquote(parsed.path))
    return (path if path.is_absolute() else base / path).resolve()


def _references(value: Any, *, field: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key not in {
                "format",
                "media_type",
                "source_media_type",
                "target_profile",
                "schema",
                "name",
                "description",
                "type",
                "action_type",
                "comment",
            }:
                found.extend(_references(child, field=key))
    elif isinstance(value, list):
        for child in value:
            found.extend(_references(child, field=field))
    elif isinstance(value, str):
        # Logical component identities are resolved by the native Registry.
        if re.match(r"^(scene|object|articulation|robot|plugin|solver|config|sensor|light)://", value):
            return []
        if Path(urlsplit(value).path).suffix.lower() in _FILE_SUFFIXES:
            found.append(value)
    return found


def _usd_references(path: Path) -> list[str]:
    try:
        from pxr import Sdf, Tf
    except ImportError as error:
        raise ConversionError(
            "USD_INSPECTION_REQUIRED", str(path), "OpenUSD is required to inspect the asset dependency closure"
        ) from error
    try:
        # A single Sdf layer is parsed without composing/opening its references.
        layer = Sdf.Layer.OpenAsAnonymous(str(path))
        require(layer is not None, "USD_UNREADABLE", str(path), "cannot inspect the local USD layer")
        references = set(layer.GetExternalReferences()) | set(layer.GetExternalAssetDependencies())

        def assets(value: Any) -> None:
            if isinstance(value, Sdf.AssetPath):
                if value.path:
                    references.add(value.path)
            elif isinstance(value, dict):
                for child in value.values():
                    assets(child)
            elif isinstance(value, (list, tuple)) or type(value).__name__ == "AssetPathArray":
                for child in value:
                    assets(child)

        def visit(spec_path: Any) -> None:
            spec = layer.GetObjectAtPath(spec_path)
            for key in spec.ListInfoKeys():
                assets(spec.GetInfo(key))

        layer.Traverse("/", visit)
        return sorted(references)
    except Tf.ErrorException as error:
        raise ConversionError("USD_UNREADABLE", str(path), "local USD inspection failed") from error


def check_closure(inventory: dict[Path, dict]) -> dict:
    """Check declared local config and USD references after every object GET."""
    references = []
    _unchanged(inventory)
    for path in inventory:
        suffix = path.suffix.lower()
        root = None
        reference_base = path.parent
        if suffix in _CONFIG_SUFFIXES:
            document = _document(path, inventory)
            if isinstance(document, dict) and document.get("schema") == "fastsim-project/1":
                reference_base = path.parent.parent
            if isinstance(document, dict) and isinstance(document.get("base"), dict):
                root_dir = document["base"].get("root_dir")
                if root_dir is not None:
                    root = _local_reference(root_dir, path.parent)
            refs = _references(document)
        elif suffix in _USD_SUFFIXES:
            refs = _usd_references(path)
        else:
            require(
                suffix not in {".usdz", ".urdf", ".xml", ".obj", ".mtl", ".glb", ".gltf", ".dae", ".mdl"},
                "DEPENDENCY_FORMAT_UNSUPPORTED",
                str(path),
                "prepare a USD/config/image dependency closure before conversion",
            )
            refs = []
        for value in refs:
            require(
                not any(token in value for token in ("<UDIM>", "<UVTILE>", "[", "]")),
                "DEPENDENCY_PATTERN_UNSUPPORTED",
                value,
                "explicit files are required; tiles/packages need preprocessing",
            )
            target = _local_reference(value, reference_base, root=root)
            require(
                target in inventory,
                "DEPENDENCY_MISSING",
                str(path),
                f"referenced file is absent from the verified inventory: {value}",
            )
            references.append({"source": str(path), "reference": value, "local_path": str(target)})
    return {
        "status": "passed",
        "files": len(inventory),
        "references": references,
        "scope": "declared config file references and USD composition/asset fields",
    }


def _native_inventory(native: dict, inventory: dict[Path, dict]) -> None:
    for entry in native.get("resources", []):
        path = Path(entry["local_path"]).resolve()
        require(
            path in inventory and inventory[path]["sha256"] == entry["sha256"],
            "NATIVE_RESOURCE_UNVERIFIED",
            entry.get("uri", str(path)),
            "compiled resource differs from verified inventory",
        )
    for entry in native.get("config_dependencies", []):
        path = Path(entry["path"]).resolve()
        require(
            path in inventory and inventory[path]["sha256"] == entry["sha256"],
            "NATIVE_CONFIG_UNVERIFIED",
            str(path),
            "native compiler read an unverified configuration",
        )
    for entry in native.get("component_manifests", []):
        if entry["identity"].startswith("inline://"):
            continue  # Already covered by the verified template's exact bytes.
        uri = entry["uri"]
        path = _local_reference(uri, Path.cwd())
        # Manifest hashes are native canonical-content hashes, not file-byte hashes.
        require(
            path in inventory,
            "NATIVE_MANIFEST_UNVERIFIED",
            uri,
            "selected component manifest must have a verified local copy",
        )


def _asset_identity(
    layout: dict, bindings: dict, native: dict, layout_path: Path, inventory: dict[Path, dict]
) -> list[dict]:
    catalog = {obj["object_id"]: obj for obj in layout["objects"]}
    base = mapping(layout.get("base", {}), "layout.base")
    root = _local_reference(base["root_dir"], layout_path.parent) if "root_dir" in base else None
    checked = []
    for binding in bindings["entities"]:
        object_id = binding["object_id"]
        source = name(catalog[object_id].get("usd_path"), f"layout.objects.{object_id}.usd_path")
        path = _local_reference(source, layout_path.parent, root=root)
        require(
            path in inventory, "ASSET_UNVERIFIED", source, "source USD must be present in the verified object inventory"
        )
        entity_id = f"{binding['group']}.{binding['entity']}"
        entity = mapping(native.get("entities", {}).get(entity_id), f"native.entities.{entity_id}")
        require(entity.get("enabled") is True, "ENTITY_DISABLED", entity_id, "bound scene entity must be enabled")
        resources = [r for r in entity.get("resources", []) if r.get("role") == "simulation"]
        require(
            len(resources) == 1 and resources[0].get("format") == "model/vnd.usd",
            "USD_SIMULATION_REQUIRED",
            entity_id,
            "expected exactly one USD simulation resource",
        )
        require(
            resources[0].get("sha256") == inventory[path]["sha256"],
            "ASSET_IDENTITY_CONFLICT",
            entity_id,
            "LayoutGen and FastSim must use identical source USD bytes; post-IK asset replacement is unsupported",
        )
        checked.append({"object_id": object_id, "entity": entity_id, "sha256": inventory[path]["sha256"]})
    return checked


def _scene_identity(layout: dict, records: list, native: dict, paths: dict, inventory: dict[Path, dict]) -> dict:
    scenes = [r for r in records if r.get("type") == "scene_usd" and r.get("scene_kind") != "layoutgen_final_preview"]
    environment = native.get("entities", {}).get("environment")
    base = mapping(layout.get("base", {}), "layout.base")
    if not scenes and "scene_usd" not in base and environment is None:
        return {"status": "not_applicable", "reason": "neither input nor template has an environment"}
    require(
        environment is not None and environment.get("enabled") is True,
        "ENVIRONMENT_REQUIRED",
        "native.entities.environment",
        "the LayoutGen environment must already exist and be enabled in the template",
    )
    assert environment is not None
    replacements = [r for r in scenes if r.get("scene_kind") == "replacement_environment"]
    if replacements:
        require(
            all(type(r.get("stage_idx")) is int for r in replacements),
            "SCENE_STAGE_REQUIRED",
            "results.scene_usd",
            "replacement environments must carry their stage index",
        )
        latest = max(r["stage_idx"] for r in replacements)
        selected = [r for r in replacements if r["stage_idx"] == latest]
    else:
        selected = [r for r in scenes if r.get("scene_kind") in {"layoutgen_root_scaled", "source_unit_scale"}]
    if selected:
        require(
            len(selected) == 1 and selected[0].get("pose_frame") == "sim_world",
            "SCENE_AMBIGUOUS",
            "results.scene_usd",
            "expected a unique canonical or final successful replacement environment",
        )
        source = _local_reference(
            name(selected[0].get("scene_usd_path"), "results.scene_usd_path"), paths["results"].parent
        )
    else:
        require(
            not scenes and vector(base.get("root_scale", [1, 1, 1]), 3, "layout.base.root_scale") == [1, 1, 1],
            "SCENE_RECORD_REQUIRED",
            "results.scene_usd",
            "scaled/replaced scenes require an explicit canonical output record",
        )
        root = _local_reference(base["root_dir"], paths["layout_config"].parent) if "root_dir" in base else None
        source = _local_reference(
            name(base.get("scene_usd"), "layout.base.scene_usd"), paths["layout_config"].parent, root=root
        )
    require(
        source in inventory,
        "SCENE_UNVERIFIED",
        str(source),
        "execution environment must be an explicitly verified object",
    )
    resources = [r for r in environment.get("resources", []) if r.get("role") == "simulation"]
    require(
        len(resources) == 1
        and resources[0].get("format") == "model/vnd.usd"
        and resources[0].get("sha256") == inventory[source]["sha256"],
        "SCENE_IDENTITY_CONFLICT",
        "environment",
        "template must use the exact canonical/replacement USD, never the final preview",
    )
    require(
        vector(environment.get("scale"), 3, "environment.scale") == [1, 1, 1],
        "DOUBLE_SCENE_SCALE",
        "environment.scale",
        "canonical scene scale is already applied by LayoutGen; template environment scale must be one",
    )
    require(
        environment.get("pose") == {"xyz_m": [0, 0, 0], "quat_xyzw": [0, 0, 0, 1]},
        "SCENE_FRAME_CONFLICT",
        "environment.pose",
        "canonical sim_world environment requires the identity instance transform",
    )
    return {"status": "passed", "local_path": str(source), "sha256": inventory[source]["sha256"]}


def convert_job(job_path: Path, *, output: Path, credentials_path: Path) -> dict:
    """Verify all inputs, assemble and compile one Run, then write without overwrite."""
    job_path = job_path.resolve()
    try:
        with job_path.open("rb") as stream:
            raw_job = stream.read(MAX_DOCUMENT_BYTES + 1)
    except OSError as error:
        raise ConversionError("JOB_UNREADABLE", str(job_path), "cannot read local job") from error
    job = mapping(read_json(raw_job, str(job_path)), "job")
    fields(job, {"schema", "inputs", "objects", "bindings"}, {"schema", "inputs", "objects", "bindings"}, "job")
    require(
        job["schema"] == "fastsim-configgen-job/0",
        "JOB_SCHEMA",
        "job.schema",
        "expected experimental fastsim-configgen-job/0",
    )
    inputs = mapping(job["inputs"], "job.inputs")
    fields(
        inputs,
        {"layout_config", "results", "template", "project"},
        {"layout_config", "results", "template", "project"},
        "job.inputs",
    )
    paths = {key: _local_reference(name(value, f"job.inputs.{key}"), job_path.parent) for key, value in inputs.items()}
    output = output.resolve()
    require(
        output.suffix == ".json" and output.parent == paths["template"].parent,
        "OUTPUT_CONTEXT",
        str(output),
        "write a new .json beside the template to preserve its relative resource context",
    )
    report_path = output.with_suffix(".report.json")
    require(
        not output.exists() and not report_path.exists(),
        "OUTPUT_EXISTS",
        str(output),
        "output and report must be new files",
    )
    objects = job["objects"]
    require(
        isinstance(objects, list) and bool(objects),
        "OBJECTS_REQUIRED",
        "job.objects",
        "explicit OSS inventory is required",
    )
    inventory: dict[Path, dict] = {}
    for index, item in enumerate(objects):
        item = mapping(item, f"job.objects[{index}]")
        fields(
            item,
            {"local_path", "bucket", "key", "sha256", "version_id"},
            {"local_path", "bucket", "key", "sha256"},
            f"job.objects[{index}]",
        )
        path = _local_reference(name(item.get("local_path"), "job.objects.local_path"), job_path.parent)
        require(path not in inventory, "DUPLICATE_LOCAL_COPY", str(path), "a local file must map to exactly one object")
        require(
            path != credentials_path.resolve(),
            "CREDENTIAL_IN_INVENTORY",
            str(path),
            "credentials are deployment-local, never project assets",
        )
        sha256 = name(item["sha256"], "job.objects.sha256").lower()
        inventory[path] = {**item, "sha256": sha256, "local_path": str(path)}
    require(
        set(paths.values()).issubset(inventory),
        "INPUT_INVENTORY_REQUIRED",
        "job.inputs",
        "all four input files must be declared OSS objects",
    )
    # This precedes reading any project asset/configuration. The job itself is
    # deployment-local and contains no credentials or inferred bucket identity.
    oss = verify_objects(list(inventory.values()), credentials_path=credentials_path)
    closure = check_closure(inventory)
    documents = {key: _document(path, inventory) for key, path in paths.items()}
    project = mapping(documents["project"], "project")
    require(
        project.get("installed_packages") is False,
        "EXPLICIT_REGISTRIES_REQUIRED",
        "project.installed_packages",
        "first version requires explicit local registries, without implicit installed component catalogs",
    )
    assembled = assemble(documents["template"], documents["layout_config"], documents["results"], job["bindings"])
    require(
        assembled.run.get("backend") == "isaaclab",
        "BACKEND_UNSUPPORTED",
        "template.backend",
        "first version targets isaaclab",
    )
    plugins = mapping(assembled.run.get("plugins", {}), "template.plugins")
    require(
        any(
            isinstance(plugin, dict)
            and isinstance(plugin.get("use"), str)
            and plugin["use"].split("@")[0] == "plugin://fastsim/mission"
            and plugin.get("enabled", True) is True
            for plugin in plugins.values()
        ),
        "MISSION_PLUGIN_REQUIRED",
        "template.plugins",
        "a complete Run template must explicitly enable the Mission plugin",
    )
    native = validate_native(assembled.run, project_path=paths["project"], base_path=paths["template"].parent)
    _native_inventory(native, inventory)
    assets = _asset_identity(documents["layout_config"], job["bindings"], native, paths["layout_config"], inventory)
    scene = _scene_identity(documents["layout_config"], documents["results"], native, paths, inventory)
    _unchanged(inventory)
    payload = (json.dumps(assembled.run, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    report = {
        "schema": "fastsim-configgen-report/0",
        "status": "generated_static",
        "output_sha256": digest(payload),
        "job_sha256": digest(raw_job),
        "inputs": {key: {"path": str(path), "sha256": inventory[path]["sha256"]} for key, path in paths.items()},
        "changes": assembled.changes,
        "assembly": assembled.checks,
        "oss": oss,
        "closure": closure,
        "native": native,
        "asset_identity": assets,
        "scene_identity": scene,
        "publication": "not_uploaded",
        "simulation": "not_run",
        "limitations": [
            "LayoutGen source association is job-declared, not producer-attested",
            "Physical model/solver compatibility and dynamic task success are not certified",
        ],
    }
    # Exclusive creation avoids overwriting user files, including a raced writer.
    owned: list[tuple[Path, int, int]] = []
    try:
        with output.open("xb") as stream:
            metadata = os.fstat(stream.fileno())
            owned.append((output, metadata.st_dev, metadata.st_ino))
            stream.write(payload)
        with report_path.open("x", encoding="utf-8") as stream:
            metadata = os.fstat(stream.fileno())
            owned.append((report_path, metadata.st_dev, metadata.st_ino))
            json.dump(report, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
    except OSError as error:
        for created, device, inode in reversed(owned):
            try:
                metadata = created.lstat()
                if (metadata.st_dev, metadata.st_ino) == (device, inode):
                    created.unlink()
            except OSError:
                pass  # Never remove a replacement written by another process.
        raise ConversionError(
            "OUTPUT_WRITE_FAILED", str(output), "cannot exclusively write output/report; partial output is not accepted"
        ) from error
    return {"status": report["status"], "run": str(output), "report": str(report_path), "sha256": digest(payload)}
