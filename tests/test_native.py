"""Synthetic native compilation checks; no assets, services, or simulator run."""

from __future__ import annotations

import builtins
import copy
import hashlib
import json
from pathlib import Path

import pytest

from fastsim_configgen.native import NativeValidationError, validate_native


def _joint(value: float = 0.1, *, robot: str = "robot") -> dict:
    return {
        "kind": "action",
        "action": {
            "type": "move_to_joint_state",
            "robot": robot,
            "joints": {"joint": value},
        },
    }


def _pose(*, source: str = "inline") -> dict:
    data = [{"name": "goal", "position": [0.1, 0.2, 0.3], "quaternion": [1, 0, 0, 0]}]
    return {
        "kind": "action",
        "action": {
            "type": "move",
            "robot": "robot",
            "ee": "tool",
            "solver_profile": "arm",
            "pose": {
                "name": "world_to_ee",
                "pose": {
                    "source": source,
                    "frame": "world",
                    "data": data if source == "inline" else "must-not-open.json",
                },
                "trans": [],
            },
        },
    }


@pytest.fixture
def native_fixture(tmp_path: Path):
    project = tmp_path / ".fastsim" / "project.json"
    project.parent.mkdir()
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"schema": "fastsim-registry-index/1", "components": {}}))
    project.write_text(
        json.dumps(
            {
                "schema": "fastsim-project/1",
                "installed_packages": False,
                "offline": True,
                "registries": [{"name": "synthetic", "path": "index.json"}],
            }
        )
    )
    model = tmp_path / "robot.urdf"
    model.write_text('<robot name="synthetic"><link name="base"/></robot>')
    robot = {
        "asset": {
            "uri": "robot.urdf",
            "format": "model/vnd.urdf+xml",
            "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
            "semantics": {"joints": ["joint"], "joint_units": {"joint": "rad"}, "groups": {"arm": ["joint"]}},
        }
    }
    first, second = _joint(), _joint(0.2)
    first["next"] = {"success": ["second"]}
    run = {
        "schema": "fastsim/2",
        "name": "synthetic-native",
        "backend": "pybullet",
        "scenario": {
            "scene": {"robots": {"robot": robot}},
            "behavior": {
                "task": {
                    "schema": "mission-blueprint/3",
                    "name": "task",
                    "entry": "first",
                    "first": first,
                    "second": second,
                }
            },
        },
    }
    return run, project, tmp_path


def _validate(fixture):
    run, project, base = fixture
    return validate_native(run, project_path=project, base_path=base)


def test_public_compilers_admit_all_actions_and_return_plain_resource_evidence(native_fixture):
    import fastsim
    import fastsim_plugin_mission
    from fastsim_plugin_mission import blueprint
    from fastsim_plugin_mission.blueprint import admission

    run, project, base = native_fixture
    original = copy.deepcopy(run)
    report = _validate(native_fixture)
    assert report["status"] == "passed"
    assert report["action_nodes"] == ["first", "second"]
    assert report["action_count"] == report["motion_count"] == 2
    assert len(report["fastsim_plan_sha256"]) == len(report["mission_blueprint_sha256"]) == 64
    assert report["checks"]["simulation"] == "not_run"
    assert report["checks"]["oss_integrity"] == report["checks"]["resource_closure"] == "not_checked"
    assert report["checks"]["mission_runtime_contracts"] == "not_checked"
    assert report["checks"]["native_source_consistency"] == "not_checked"
    assert report["native_modules"] == {
        module.__name__: module.__file__ for module in (fastsim, fastsim_plugin_mission, blueprint, admission)
    }
    assert "do not certify" in report["native_version_note"]
    assert report["resources"][0]["local_path"] == str(base / "robot.urdf")
    assert report["resources"][0]["role"] == "simulation"
    assert report["component_manifests"][0]["identity"].startswith("inline://robot/")
    entity = report["entities"]["robots.robot"]
    assert entity["component"]["identity"] == report["resources"][0]["component"]
    assert entity["resources"][0]["sha256"] == report["resources"][0]["sha256"]
    assert {item["path"] for item in report["config_dependencies"]} == {str(project), str(base / "index.json")}
    json.dumps(report, allow_nan=False)
    assert run == original
    assert _validate(native_fixture) == report


def test_native_sequence_container_covers_every_child_and_recipe_motion(native_fixture):
    task = native_fixture[0]["scenario"]["behavior"]["task"]
    task["entry"] = "sequence"
    task["sequence"] = {"kind": "sequence", "children": ["first", "second", "third"]}
    task["first"].pop("next")
    task["second"] = _pose()
    task["third"] = {
        "kind": "action",
        "action": {
            "type": "custom",
            "robot": "robot",
            "motions": [
                {"name": "open", "kind": "joints", "robot": "robot", "joints": {"joint": 0}},
                {"name": "close", "kind": "joints", "robot": "robot", "joints": {"joint": 0.1}},
            ],
        },
    }
    report = _validate(native_fixture)
    assert report["action_nodes"] == ["first", "second", "third"]
    assert report["action_count"] == 3
    assert report["motion_count"] == 4


@pytest.mark.parametrize("source", ["local", "remote"])
@pytest.mark.parametrize("omit_frame", [False, True])
def test_later_external_pose_is_rejected_before_admission_io(native_fixture, monkeypatch, source, omit_frame):
    from fastsim_plugin_mission.blueprint import admission

    native_fixture[0]["scenario"]["behavior"]["task"]["second"] = _pose(source=source)
    if omit_frame:
        del native_fixture[0]["scenario"]["behavior"]["task"]["second"]["action"]["pose"]["pose"]["frame"]

    def unexpected_admission(*args, **kwargs):
        pytest.fail("external pose admission must not execute")

    monkeypatch.setattr(admission, "admit_blueprint", unexpected_admission)
    with pytest.raises(NativeValidationError, match="EXTERNAL_POSE_UNSUPPORTED"):
        _validate(native_fixture)


def test_later_action_robot_is_checked(native_fixture):
    native_fixture[0]["scenario"]["behavior"]["task"]["second"] = _joint(robot="other")
    with pytest.raises(NativeValidationError, match="ROBOT_SCOPE_UNSUPPORTED"):
        _validate(native_fixture)


def test_multi_robot_scene_is_rejected(native_fixture):
    robots = native_fixture[0]["scenario"]["scene"]["robots"]
    robots["other"] = copy.deepcopy(robots["robot"])
    with pytest.raises(NativeValidationError, match="ROBOT_SCOPE_UNSUPPORTED"):
        _validate(native_fixture)


@pytest.mark.parametrize("kind", ["fork", "failure_branch", "checkpoint", "dynamic", "subgraph"])
def test_graphs_outside_sequential_scope_are_rejected(native_fixture, kind):
    task = native_fixture[0]["scenario"]["behavior"]["task"]
    if kind == "fork":
        task["third"] = _joint()
        task["first"]["next"]["success"].append("third")
    elif kind == "failure_branch":
        task["third"] = {"kind": "fail", "code": "FAILED"}
        task["first"]["next"]["failure"] = ["third"]
    elif kind == "checkpoint":
        task["entry"] = "save"
        task["save"] = {
            "kind": "checkpoint",
            "operation": "save",
            "checkpoint": "point",
            "next": {"success": ["first"]},
        }
    elif kind == "dynamic":
        task["inputs"] = {"value": {"type": "number", "default": 0.1}}
    else:
        task["subgraphs"] = {
            "child": {
                "entry": "move",
                "move": _joint(),
            }
        }
    with pytest.raises(NativeValidationError):
        _validate(native_fixture)


def test_invalid_later_pose_is_not_hidden_by_valid_first_action(native_fixture):
    node = _pose()
    node["action"]["pose"]["pose"]["data"][0]["quaternion"] = [0, 0, 0, 0]
    native_fixture[0]["scenario"]["behavior"]["task"]["second"] = node
    with pytest.raises(NativeValidationError, match="MISSION_"):
        _validate(native_fixture)


@pytest.mark.parametrize("mutation", ["online", "remote_registry"])
def test_project_network_policy_is_rejected_before_loading_registry(native_fixture, monkeypatch, mutation):
    import fastsim.config

    project_path = native_fixture[1]
    project = json.loads(project_path.read_text())
    if mutation == "online":
        project["offline"] = False
    else:
        project["registries"] = [{"uri": "https://registry.invalid/index.json", "sha256": "a" * 64}]
    project_path.write_text(json.dumps(project))

    def unexpected_loading(*args, **kwargs):
        pytest.fail("network policy must be rejected before registry loading")

    monkeypatch.setattr(fastsim.config, "load_project", unexpected_loading)
    with pytest.raises(NativeValidationError, match="PROJECT_"):
        _validate(native_fixture)


def test_missing_native_package_fails_without_fallback(native_fixture, monkeypatch):
    original_import = builtins.__import__

    def import_without_mission(name, *args, **kwargs):
        if name.startswith("fastsim_plugin_mission"):
            raise ModuleNotFoundError("synthetic missing Mission")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_mission)
    with pytest.raises(NativeValidationError, match="NATIVE_DEPENDENCY_MISSING"):
        _validate(native_fixture)


def test_fastsim_compile_diagnostics_are_errors(native_fixture):
    native_fixture[0]["schema"] = "fastsim/1"
    with pytest.raises(NativeValidationError, match="FASTSIM_COMPILE_FAILED"):
        _validate(native_fixture)
