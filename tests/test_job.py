"""Synthetic I/O gates; OSS and native validation are explicitly replaced."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from fastsim_configgen import job
from fastsim_configgen.core import ConversionError
from fastsim_configgen.oss import ObjectVerificationError


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def target(run, node):
    motions = run["scenario"]["behavior"]["task"][node]["action"]["motions"]
    return next(motion for motion in motions if motion["name"] == "move")["target"]


@pytest.fixture
def conversion(tmp_path, monkeypatch):
    def goal(name):
        return {
            "kind": "action",
            "action": {
                "type": "custom",
                "robot": "robot",
                "motions": [
                    {
                        "name": "move",
                        "kind": "pose",
                        "robot": "robot",
                        "ee": "tool",
                        "solver_profile": "arm",
                        "target": {
                            "name": name,
                            "pose": {
                                "source": "inline",
                                "frame": "world",
                                "data": [
                                    {
                                        "name": "authored",
                                        "position": [0, 0, 0],
                                        "quaternion": [1, 0, 0, 0],
                                    }
                                ],
                            },
                            "trans": [],
                        },
                    }
                ],
            },
        }

    model = tmp_path / "cup.usda"
    model.write_text('#usda 1.0\n(\n defaultPrim = "Cup"\n metersPerUnit = 1\n upAxis = "Z"\n)\ndef Xform "Cup" {}\n')
    template = {
        "schema": "fastsim/2",
        "backend": "isaaclab",
        "plugins": {"mission": {"use": "plugin://fastsim/mission", "enabled": True}},
        "scenario": {
            "scene": {
                "robots": {"robot": {"use": "robot://synthetic/robot"}},
                "objects": {
                    "cup": {
                        "asset": {"uri": "cup.usda", "format": "model/vnd.usd", "sha256": sha(model)},
                        "scale": [1, 1, 1],
                        "pose": {"xyz_m": [0, 0, 0], "quat_xyzw": [0, 0, 0, 1]},
                    }
                },
            },
            "behavior": {
                "task": {
                    "schema": "mission-blueprint/3",
                    "entry": "pick",
                    "pick": goal("world_to_tool"),
                    "place": goal("world_to_tool"),
                }
            },
        },
    }
    layout = {
        "base": {"root_dir": str(tmp_path), "root_scale": [1, 1, 1]},
        "objects": [
            {
                "object_id": "cup",
                "category": "rigid",
                "usd_path": "cup.usda",
                "unit_scale": [1, 1, 1],
                "scale": [1, 1, 1],
                "y_axis_up": False,
            }
        ],
        "stages": [
            {
                "name": "spawn",
                "objects": [{"object_id": "cup"}],
                "ik_conditions": [
                    {
                        "name": "transfer",
                        "action_type": "pick_then_place",
                        "source_action_id": "transfer-1",
                        "source_action_name": "transfer",
                        "base": {"place_object_id": "cup", "target_object_id": "table"},
                        "pose": {
                            "pick": {"source_action_name": "pick-cup"},
                            "place": {"source_action_name": "place-cup"},
                        },
                    }
                ],
            }
        ],
    }
    world = {"position": [1, 2, 3], "quaternion_wxyz": [1, 0, 0, 0]}
    records = [
        {
            "type": "placement",
            "stage_name": "spawn",
            "stage_idx": 0,
            "retry": 0,
            "object_id": "cup",
            "success": True,
            "stage_success": True,
            "pose_frame": "sim_world",
            "pose_world": world,
        },
        {
            "type": "ik_joint_state",
            "stage_name": "spawn",
            "stage_idx": 0,
            "retry": 0,
            "condition_name": "transfer",
            "action_type": "pick_then_place",
            "success": True,
            "stage_success": True,
            "approximate_joint_state": False,
            "joint_names": ["joint"],
            "joint_positions_rad": [0.0],
        },
        {
            "type": "pick_and_place_pose_pairs",
            "condition_name": "transfer",
            "source_action_id": "transfer-1",
            "source_action_name": "transfer",
            "source_pick_action_name": "pick-cup",
            "source_place_action_name": "place-cup",
            "place_object_id": "cup",
            "target_object_id": "table",
            "pose_frame": "sim_world",
            "pose_semantics": "ee_world",
            "pairs": [{"pick_pose": world, "place_pose": {"position": [4, 5, 6], "quaternion_wxyz": [1, 0, 0, 0]}}],
        },
    ]
    inputs = {
        "layout_config": "layout.json",
        "results": "results.json",
        "template": "template.json",
        "project": "project.json",
    }
    documents = {
        "layout_config": layout,
        "results": records,
        "template": template,
        "project": {"installed_packages": False, "offline": True, "registries": []},
    }
    for key, filename in inputs.items():
        (tmp_path / filename).write_text(json.dumps(documents[key]))
    inventory = [
        {"local_path": filename, "bucket": "synthetic-bucket", "key": filename, "sha256": sha(tmp_path / filename)}
        for filename in [*inputs.values(), "cup.usda"]
    ]
    bindings = {
        "expected_stages": ["spawn"],
        "conventions": {"length_unit": "m", "up_axis": "Z", "pose_frame": "sim_world"},
        "entities": [{"object_id": "cup", "stage_name": "spawn", "group": "objects", "entity": "cup"}],
        "pairs": [
            {
                "condition_name": "transfer",
                "stage_name": "spawn",
                "pair_index": 0,
                "pick": {"node": "pick", "motion": "move", "source_action_name": "pick-cup"},
                "place": {"node": "place", "motion": "move", "source_action_name": "place-cup"},
            }
        ],
    }
    job_path = tmp_path / "job.json"
    manifest = {"schema": "fastsim-configgen-job/0", "inputs": inputs, "objects": inventory, "bindings": bindings}
    job_path.write_text(json.dumps(manifest))
    events = []

    def verify(objects, *, credentials_path):
        events.append("oss")
        assert credentials_path == tmp_path / "unused-credentials"
        assert all(Path(item["local_path"]).is_absolute() for item in objects)
        return {"verified": True, "objects": objects}

    def native(run, *, project_path, base_path):
        events.append("native")
        assert base_path == tmp_path
        assert project_path == tmp_path / "project.json"
        assert run["scenario"]["scene"]["objects"]["cup"]["pose"]["xyz_m"] == [1.0, 2.0, 3.0]
        return {
            "status": "passed",
            "resources": [
                {
                    "local_path": str(model),
                    "sha256": sha(model),
                    "uri": "cup.usda",
                    "role": "simulation",
                    "format": "model/vnd.usd",
                    "component": "object://synthetic/cup",
                }
            ],
            "config_dependencies": [{"path": str(project_path), "sha256": sha(project_path)}],
            "component_manifests": [],
            "entities": {
                "objects.cup": {
                    "enabled": True,
                    "resources": [
                        {
                            "role": "simulation",
                            "format": "model/vnd.usd",
                            "sha256": sha(model),
                        }
                    ],
                }
            },
        }

    monkeypatch.setattr(job, "verify_objects", verify)
    monkeypatch.setattr(job, "validate_native", native)
    return {
        "root": tmp_path,
        "job": job_path,
        "manifest": manifest,
        "output": tmp_path / "generated.json",
        "credentials": tmp_path / "unused-credentials",
        "events": events,
        "native": native,
    }


def convert(case):
    return job.convert_job(case["job"], output=case["output"], credentials_path=case["credentials"])


def rewrite_job(case):
    case["job"].write_text(json.dumps(case["manifest"]))


def test_conversion_gates_inputs_and_writes_self_consistent_report(conversion):
    result = convert(conversion)
    assert conversion["events"] == ["oss", "native"]
    run = json.loads(conversion["output"].read_text())
    report = json.loads(conversion["output"].with_suffix(".report.json").read_text())
    assert result["status"] == report["status"] == "generated_static"
    assert report["output_sha256"] == result["sha256"] == sha(conversion["output"])
    assert report["simulation"] == "not_run"
    assert report["publication"] == "not_uploaded"
    assert report["closure"]["status"] == "passed"
    assert target(run, "place")["pose"]["data"][0]["position"] == [4.0, 5.0, 6.0]


def test_output_must_keep_template_resource_context(conversion):
    conversion["output"] = conversion["root"] / "elsewhere" / "generated.json"
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "OUTPUT_CONTEXT"
    assert conversion["events"] == []


@pytest.mark.parametrize("suffix", [".json", ".report.json"])
def test_existing_output_or_report_is_preserved(conversion, suffix):
    existing = conversion["output"].with_suffix(suffix)
    existing.write_text("user content")
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "OUTPUT_EXISTS"
    assert existing.read_text() == "user content"
    assert conversion["events"] == []


def test_oss_failure_stops_before_asset_inspection_and_native(conversion, monkeypatch):
    def fail(*args, **kwargs):
        raise ObjectVerificationError("synthetic failure")

    monkeypatch.setattr(job, "verify_objects", fail)
    monkeypatch.setattr(job, "check_closure", lambda *args: pytest.fail("closure ran after failed OSS verification"))
    with pytest.raises(ObjectVerificationError, match="synthetic failure"):
        convert(conversion)
    assert not conversion["output"].exists()


def test_uninventoried_input_is_rejected_before_oss(conversion):
    conversion["manifest"]["objects"].pop(0)
    rewrite_job(conversion)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "INPUT_INVENTORY_REQUIRED"
    assert conversion["events"] == []


def test_closure_detects_missing_usd_dependency_before_native(conversion):
    model = conversion["root"] / "cup.usda"
    model.write_text('#usda 1.0\n def Xform "Cup" (prepend references = @missing.usda@) {}\n')
    conversion["manifest"]["objects"][-1]["sha256"] = sha(model)
    rewrite_job(conversion)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "DEPENDENCY_MISSING"
    assert conversion["events"] == ["oss"]


def test_local_changes_after_oss_are_rejected_before_native(conversion, monkeypatch):
    def verify(objects, **kwargs):
        (conversion["root"] / "layout.json").write_text("{}")
        return {"verified": True, "objects": objects}

    monkeypatch.setattr(job, "verify_objects", verify)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "INPUT_CHANGED"
    assert not conversion["output"].exists()


def test_native_unverified_resource_is_rejected(conversion, monkeypatch):
    native = conversion["native"]

    def unverified(*args, **kwargs):
        report = native(*args, **kwargs)
        report["resources"][0]["local_path"] = str(conversion["root"] / "other.usda")
        return report

    monkeypatch.setattr(job, "validate_native", unverified)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "NATIVE_RESOURCE_UNVERIFIED"
    assert not conversion["output"].exists()


def test_different_verified_source_and_runtime_usds_are_rejected(conversion, monkeypatch):
    native = conversion["native"]
    other = conversion["root"] / "other-cup.usda"
    other.write_text('#usda 1.0\ndef Xform "DifferentCup" {}\n')
    template_path = conversion["root"] / "template.json"
    template = json.loads(template_path.read_text())
    template["scenario"]["scene"]["objects"]["cup"]["asset"].update(uri=other.name, sha256=sha(other))
    template_path.write_text(json.dumps(template))
    for entry in conversion["manifest"]["objects"]:
        if entry["local_path"] == template_path.name:
            entry["sha256"] = sha(template_path)
    conversion["manifest"]["objects"].append(
        {
            "local_path": other.name,
            "bucket": "synthetic-bucket",
            "key": other.name,
            "sha256": sha(other),
        }
    )
    rewrite_job(conversion)

    def different(*args, **kwargs):
        report = native(*args, **kwargs)
        report["resources"][0].update(local_path=str(other), uri=other.name, sha256=sha(other))
        report["entities"]["objects.cup"]["resources"][0]["sha256"] = sha(other)
        return report

    monkeypatch.setattr(job, "validate_native", different)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "ASSET_IDENTITY_CONFLICT"
    assert not conversion["output"].exists()


def test_changes_during_native_compilation_are_rejected_before_writing(conversion, monkeypatch):
    native = conversion["native"]

    def changed(*args, **kwargs):
        report = native(*args, **kwargs)
        (conversion["root"] / "layout.json").write_text("{}")
        return report

    monkeypatch.setattr(job, "validate_native", changed)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "INPUT_CHANGED"
    assert not conversion["output"].exists()


def test_report_creation_failure_leaves_no_partial_run(conversion, monkeypatch):
    original_open = Path.open
    report_path = conversion["output"].with_suffix(".report.json")

    def report_failure(path, *args, **kwargs):
        if path == report_path and args and args[0] == "x":
            raise PermissionError("synthetic report failure")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", report_failure)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "OUTPUT_WRITE_FAILED"
    assert not conversion["output"].exists()
    assert not report_path.exists()


def test_report_race_preserves_other_writers_file_and_rolls_back_own_run(conversion, monkeypatch):
    native = conversion["native"]
    report_path = conversion["output"].with_suffix(".report.json")

    def raced(*args, **kwargs):
        result = native(*args, **kwargs)
        report_path.write_text("another writer's report")
        return result

    monkeypatch.setattr(job, "validate_native", raced)
    with pytest.raises(ConversionError) as error:
        convert(conversion)
    assert error.value.code == "OUTPUT_WRITE_FAILED"
    assert not conversion["output"].exists()
    assert report_path.read_text() == "another writer's report"


@pytest.mark.parametrize("payload", [b'{"schema": 1, "schema": 2}', b'{"value": NaN}', b'{"value": Infinity}'])
def test_job_json_cannot_hide_duplicate_or_nonfinite_values(payload):
    with pytest.raises(ConversionError):
        job.read_json(payload, "synthetic")


@pytest.fixture
def scene_identity(tmp_path):
    canonical = tmp_path / "canonical.usda"
    preview = tmp_path / "preview.usda"
    inventory = {canonical: {"sha256": "a" * 64}, preview: {"sha256": "b" * 64}}
    layout = {"base": {"scene_usd": "source.usda", "root_scale": [1.2, 1.2, 1.0]}}
    records = [
        {
            "type": "scene_usd",
            "scene_kind": "layoutgen_root_scaled",
            "pose_frame": "sim_world",
            "scene_usd_path": canonical.name,
        },
        {
            "type": "scene_usd",
            "scene_kind": "layoutgen_final_preview",
            "pose_frame": "sim_world",
            "scene_usd_path": preview.name,
        },
    ]
    native = {
        "entities": {
            "environment": {
                "enabled": True,
                "scale": [1, 1, 1],
                "pose": {"xyz_m": [0, 0, 0], "quat_xyzw": [0, 0, 0, 1]},
                "resources": [{"role": "simulation", "format": "model/vnd.usd", "sha256": "a" * 64}],
            }
        }
    }
    paths = {"results": tmp_path / "results.json", "layout_config": tmp_path / "layout.json"}
    return layout, records, native, paths, inventory


def test_environment_selects_canonical_usd_and_ignores_later_preview(scene_identity):
    report = job._scene_identity(*scene_identity)
    assert report["status"] == "passed"
    assert Path(report["local_path"]).name == "canonical.usda"
    assert report["sha256"] == "a" * 64


def test_environment_selects_final_replacement_by_stage_identity_not_record_order(scene_identity):
    _, records, native, paths, inventory = scene_identity
    for index, digest_value in [(3, "c"), (1, "d")]:
        replacement = paths["results"].parent / f"replacement-{index}.usda"
        inventory[replacement] = {"sha256": digest_value * 64}
        records.append(
            {
                "type": "scene_usd",
                "scene_kind": "replacement_environment",
                "pose_frame": "sim_world",
                "stage_idx": index,
                "scene_usd_path": replacement.name,
            }
        )
    native["entities"]["environment"]["resources"][0]["sha256"] = "c" * 64
    report = job._scene_identity(*scene_identity)
    assert Path(report["local_path"]).name == "replacement-3.usda"
    assert report["sha256"] == "c" * 64


def test_environment_rejects_applying_scene_scale_twice(scene_identity):
    scene_identity[2]["entities"]["environment"]["scale"] = [1.2, 1.2, 1.0]
    with pytest.raises(ConversionError) as error:
        job._scene_identity(*scene_identity)
    assert error.value.code == "DOUBLE_SCENE_SCALE"


def test_environment_cannot_use_preview_instead_of_canonical_asset(scene_identity):
    scene_identity[2]["entities"]["environment"]["resources"][0]["sha256"] = "b" * 64
    with pytest.raises(ConversionError) as error:
        job._scene_identity(*scene_identity)
    assert error.value.code == "SCENE_IDENTITY_CONFLICT"


def test_environment_rejects_nonidentity_instance_pose(scene_identity):
    scene_identity[2]["entities"]["environment"]["pose"]["xyz_m"] = [0.1, 0, 0]
    with pytest.raises(ConversionError) as error:
        job._scene_identity(*scene_identity)
    assert error.value.code == "SCENE_FRAME_CONFLICT"


def test_environment_rejects_ambiguous_canonical_sources(scene_identity):
    scene_identity[1].append(dict(scene_identity[1][0]))
    with pytest.raises(ConversionError) as error:
        job._scene_identity(*scene_identity)
    assert error.value.code == "SCENE_AMBIGUOUS"


def test_absent_source_and_template_environment_is_not_applicable(tmp_path):
    report = job._scene_identity(
        {}, [], {"entities": {}}, {"results": tmp_path / "results.json", "layout_config": tmp_path / "layout.json"}, {}
    )
    assert report["status"] == "not_applicable"


def test_usd_texture_asset_fields_require_verified_local_dependencies(tmp_path):
    from pxr import Sdf

    source = tmp_path / "material.usda"
    texture = tmp_path / "texture.png"
    layer = Sdf.Layer.CreateNew(str(source))
    prim = Sdf.CreatePrimInLayer(layer, "/Material")
    attribute = Sdf.AttributeSpec(prim, "texture", Sdf.ValueTypeNames.Asset)
    attribute.default = Sdf.AssetPath(texture.name)
    layer.Save()
    inventory = {source: {"sha256": sha(source)}}
    with pytest.raises(ConversionError, match="DEPENDENCY_MISSING"):
        job.check_closure(inventory)
    texture.write_bytes(b"synthetic texture bytes; no rendering is performed")
    inventory[texture] = {"sha256": sha(texture)}
    report = job.check_closure(inventory)
    assert report["references"] == [{"source": str(source), "reference": texture.name, "local_path": str(texture)}]
