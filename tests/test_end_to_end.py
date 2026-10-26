"""Synthetic full conversion through the real FastSim and Mission compilers.

Only the bucket GET boundary is replaced by an in-memory object store. The USD
layers and plugin manifest are small static contract fixtures, not runnable
robot/solver assets, and no simulator or external service is started.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
from fastsim.config import load_project
from fastsim_plugin_mission.blueprint import compile_blueprint
from fastsim_plugin_mission.blueprint.admission import admit_blueprint

from fastsim_configgen import job
from fastsim_configgen.core import ConversionError, assemble


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _world_pose(position: list[int]) -> dict:
    return {"position": position, "quaternion_wxyz": [1, 0, 0, 0]}


def _pose_action(next_node: str) -> dict:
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
                    "solver_profile": "synthetic-arm",
                    "target": {
                        "name": "world_to_ee",
                        "pose": {
                            "source": "inline",
                            "frame": "world",
                            "data": [{"name": "authored", "position": [9, 8, 7], "quaternion": [1, 0, 0, 0]}],
                        },
                        "trans": [],
                    },
                }
            ],
        },
        "next": {"success": [next_node]},
    }


@pytest.fixture
def pipeline(tmp_path: Path, monkeypatch):
    """Prepare local, inventoried bytes and replace only job.verify_objects."""
    (tmp_path / ".fastsim").mkdir()
    (tmp_path / "catalog").mkdir()
    cup = (
        '#usda 1.0\n(defaultPrim = "Cup"\n metersPerUnit = 1\n upAxis = "Z")\n'
        'def Xform "Cup"\n{\n def Cube "visual"\n {\n  double size = 0.05\n }\n}\n'
    )
    (tmp_path / "cup.usda").write_text(cup)
    (tmp_path / "other.usda").write_text(cup.replace("0.05", "0.1"))
    (tmp_path / "robot.usda").write_text(
        '#usda 1.0\n(defaultPrim = "Robot"\n metersPerUnit = 1\n upAxis = "Z")\ndef Xform "Robot" {}\n'
    )
    manifest = {
        "schema": "fastsim-component/2",
        "id": "plugin://fastsim/mission",
        "version": "1.0.0",
        "kind": "plugin",
        "capabilities": ["plugin.control_producer"],
        "defaults": {},
        "semantics": {
            "plugin": {
                "role": "control_producer",
                "runtime": {
                    "api_version": "fastsim-plugin-runtime/1",
                    "distribution": "synthetic-mission-contract",
                    "distribution_version": "1.0.0",
                    "entry_point": "synthetic.mission",
                    "value": "synthetic_mission:factory",
                },
                "bindings": {"allowed_entity_kinds": ["robot"], "implicit": "scenario_aliases", "mode": "dynamic"},
                "control": {"target_discovery": "bound_entities"},
                "scenario_inputs": {"scene": "required", "behavior": "required"},
                "services": {"required": ["control", "control.targets", "scenario.read"], "optional": []},
                "session": {
                    "defaults": {
                        "freshness": {"max_observation_age_sim_s": 0.25},
                        "heartbeat": {"timeout_s": 2.0},
                        "lease": {"timeout_s": 5.0},
                    }
                },
            }
        },
        "config_schema": {"type": "object", "properties": {}, "additionalProperties": False},
        "variants": {"*": {}},
    }
    manifest_path = tmp_path / "catalog" / "mission.json"
    manifest_path.write_text(json.dumps(manifest))
    index = {
        "schema": "fastsim-registry-index/1",
        "components": {
            "plugin://fastsim/mission": {
                "stable": "1.0.0",
                "releases": {
                    "1.0.0": {
                        "manifest": "mission.json",
                        "sha256": _sha(manifest_path.read_bytes()),
                    }
                },
            }
        },
    }
    template = {
        "schema": "fastsim/2",
        "name": "synthetic-pipeline",
        "backend": "isaaclab",
        "runtime": {"launch_profile": "headless", "seed": 13},
        "scenario": {
            "scene": {
                "robots": {
                    "robot": {
                        "asset": {
                            "uri": "robot.usda",
                            "format": "model/vnd.usd",
                            "sha256": _sha((tmp_path / "robot.usda").read_bytes()),
                            "semantics": {
                                "joints": ["joint"],
                                "joint_units": {"joint": "rad"},
                                "groups": {"arm": ["joint"]},
                            },
                        },
                        "pose": {"xyz_m": [0, 0, 0], "quat_xyzw": [0, 0, 0, 1]},
                        "scale": [1, 1, 1],
                        "initial_state": {"joints": {"joint": 0}},
                    }
                },
                "objects": {
                    "vessel": {
                        "asset": {
                            "uri": "cup.usda",
                            "format": "model/vnd.usd",
                            "sha256": _sha((tmp_path / "cup.usda").read_bytes()),
                        },
                        "scale": [1, 1, 1],
                        "pose": {"xyz_m": [9, 9, 9], "quat_xyzw": [0, 0, 0, 1]},
                    }
                },
            },
            "behavior": {
                "task": {
                    "schema": "mission-blueprint/3",
                    "name": "synthetic-transfer",
                    "entry": "pick",
                    "pick": _pose_action("place"),
                    "place": _pose_action("after_place"),
                    "after_place": {
                        "kind": "action",
                        "action": {
                            "type": "custom",
                            "robot": "robot",
                            "motions": [
                                {
                                    "name": "retain",
                                    "kind": "joints",
                                    "robot": "robot",
                                    "joints": {"joint": 0.45},
                                }
                            ],
                        },
                        "next": {"success": ["done"]},
                    },
                    "done": {"kind": "success"},
                }
            },
        },
        "control": {"default_robot": "robot", "precedence": ["mission"]},
        "plugins": {"mission": {"use": "plugin://fastsim/mission", "bindings": {"robot": "robot"}}},
    }
    layout = {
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
                        "source_action_name": "task-transfer",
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
    records = [
        {
            "type": "placement",
            "object_id": "cup",
            "stage_name": "spawn",
            "stage_idx": 0,
            "retry": 0,
            "success": True,
            "stage_success": True,
            "pose_frame": "sim_world",
            "pose_world": _world_pose([1, 2, 3]),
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
            "joint_positions_rad": [0],
        },
        {
            "type": "pick_and_place_pose_pairs",
            "condition_name": "transfer",
            "source_action_id": "transfer-1",
            "source_action_name": "task-transfer",
            "source_pick_action_name": "pick-cup",
            "source_place_action_name": "place-cup",
            "place_object_id": "cup",
            "target_object_id": "table",
            "pose_frame": "sim_world",
            "pose_semantics": "ee_world",
            "pairs": [
                {
                    "pick_pose": _world_pose([1, 2, 4]),
                    "place_pose": _world_pose([4, 5, 6]),
                }
            ],
        },
    ]
    bindings = {
        "expected_stages": ["spawn"],
        "conventions": {"length_unit": "m", "up_axis": "Z", "pose_frame": "sim_world"},
        "entities": [{"object_id": "cup", "stage_name": "spawn", "group": "objects", "entity": "vessel"}],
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
    documents = {
        "layout.json": layout,
        "results.json": records,
        "template.json": template,
        ".fastsim/project.json": {
            "schema": "fastsim-project/1",
            "installed_packages": False,
            "offline": True,
            "registries": [{"name": "synthetic", "path": "catalog/index.json"}],
        },
        "catalog/index.json": index,
    }
    for relative, document in documents.items():
        (tmp_path / relative).write_text(json.dumps(document))
    input_paths = {
        "layout_config": "layout.json",
        "results": "results.json",
        "template": "template.json",
        "project": ".fastsim/project.json",
    }
    files = [*documents, "catalog/mission.json", "cup.usda", "other.usda", "robot.usda"]
    inventory = [
        {
            "local_path": relative,
            "bucket": "synthetic-bucket",
            "key": f"fixture/{relative}",
            "sha256": _sha((tmp_path / relative).read_bytes()),
        }
        for relative in files
    ]
    manifest = {"schema": "fastsim-configgen-job/0", "inputs": input_paths, "objects": inventory, "bindings": bindings}
    job_path = tmp_path / "job.json"
    job_path.write_text(json.dumps(manifest))
    remote = {(item["bucket"], item["key"]): (tmp_path / item["local_path"]).read_bytes() for item in inventory}
    events = []

    def verify(objects, *, credentials_path):
        events.append("synthetic_bucket_get")
        assert credentials_path == tmp_path / "unused-credentials"
        for item in objects:
            payload = remote[(item["bucket"], item["key"])]
            assert _sha(payload) == item["sha256"]
            assert Path(item["local_path"]).read_bytes() == payload
        return {"verified": True, "mode": "synthetic_in_memory_store", "objects": objects}

    def refresh(relative, document):
        documents[relative] = document
        payload = json.dumps(document).encode()
        (tmp_path / relative).write_bytes(payload)
        item = next(item for item in inventory if item["local_path"] == relative)
        item["sha256"] = _sha(payload)
        remote[(item["bucket"], item["key"])] = payload
        job_path.write_text(json.dumps(manifest))

    monkeypatch.setattr(job, "verify_objects", verify)
    return {
        "root": tmp_path,
        "job": job_path,
        "output": tmp_path / "generated.json",
        "credentials": tmp_path / "unused-credentials",
        "documents": documents,
        "bindings": bindings,
        "events": events,
        "refresh": refresh,
    }


def _convert(case):
    return job.convert_job(case["job"], output=case["output"], credentials_path=case["credentials"])


def test_verified_conversion_recompiles_and_admits_the_complete_generated_run(pipeline):
    documents = pipeline["documents"]
    original = copy.deepcopy(documents)
    assembled = assemble(
        documents["template.json"], documents["layout.json"], documents["results.json"], pipeline["bindings"]
    )
    result = _convert(pipeline)
    assert documents == original
    assert pipeline["events"] == ["synthetic_bucket_get"]
    assert pipeline["output"].parent == pipeline["root"]
    generated = json.loads(pipeline["output"].read_text())
    report = json.loads(Path(result["report"]).read_text())
    assert generated == assembled.run
    assert generated["scenario"]["scene"]["objects"]["vessel"]["pose"]["xyz_m"] == [1, 2, 3]
    task = generated["scenario"]["behavior"]["task"]
    assert task["pick"]["action"]["motions"][0]["target"]["pose"]["data"][0]["position"] == [1, 2, 4]
    assert task["place"]["action"]["motions"][0]["target"]["pose"]["data"][0]["position"] == [4, 5, 6]
    assert task["after_place"] == original["template.json"]["scenario"]["behavior"]["task"]["after_place"]
    assert generated["plugins"] == original["template.json"]["plugins"]
    context = load_project(
        pipeline["output"], project_file=pipeline["root"] / ".fastsim/project.json", offline_override=True
    )
    compiled = context.compiler().compile_file(pipeline["output"])
    blueprint = compile_blueprint(compiled.execution_plan.scenario.behavior["task"])
    admitted = admit_blueprint(blueprint, base_path=pipeline["root"])
    assert {entry.node_id for entry in admitted.entries} == {"pick", "place", "after_place"}
    assert sum(len(entry.unit.motion_list) for entry in admitted.entries) == 3
    assert report["native"]["action_nodes"] == ["pick", "place", "after_place"]
    assert report["native"]["mission_blueprint_sha256"] == blueprint.digest
    assert report["output_sha256"] == result["sha256"] == _sha(pipeline["output"].read_bytes())
    assert report["status"] == "generated_static"
    assert report["simulation"] == report["native"]["checks"]["simulation"] == "not_run"
    assert report["oss"]["mode"] == "synthetic_in_memory_store"
    assert report["closure"]["status"] == "passed"
    assert report["asset_identity"] == [
        {"object_id": "cup", "entity": "objects.vessel", "sha256": _sha((pipeline["root"] / "cup.usda").read_bytes())}
    ]


@pytest.mark.parametrize("failure", ["missing_mission", "non_world_pose", "different_asset"])
def test_real_pipeline_rejects_incomplete_execution_or_conflicting_asset_identity(pipeline, failure):
    template = copy.deepcopy(pipeline["documents"]["template.json"])
    if failure == "missing_mission":
        template["plugins"] = {}
        expected = "MISSION_PLUGIN_REQUIRED"
    elif failure == "non_world_pose":
        template["scenario"]["behavior"]["task"]["pick"]["action"]["motions"][0]["target"]["pose"]["frame"] = "robot"
        expected = "WORLD_TARGET_REQUIRED"
    else:
        asset = template["scenario"]["scene"]["objects"]["vessel"]["asset"]
        asset["uri"] = "other.usda"
        asset["sha256"] = _sha((pipeline["root"] / "other.usda").read_bytes())
        expected = "ASSET_IDENTITY_CONFLICT"
    pipeline["refresh"]("template.json", template)
    with pytest.raises(ConversionError) as error:
        _convert(pipeline)
    assert error.value.code == expected
    assert pipeline["events"] == ["synthetic_bucket_get"]
    assert not pipeline["output"].exists()
    assert not pipeline["output"].with_suffix(".report.json").exists()
