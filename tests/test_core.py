"""Synthetic coverage of the actual LayoutGen record and Mission pose formats."""

import math
from copy import deepcopy

import pytest

from fastsim_configgen.core import ConversionError, assemble


def world_pose(position, quaternion=None):
    return {
        "position": list(position),
        "quaternion_wxyz": list(quaternion or [1.0, 0.0, 0.0, 0.0]),
    }


def motion_node(label, next_node):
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
                    "solver_profile": "existing-solver",
                    "target": {
                        "name": label,
                        "pose": {
                            "source": "inline",
                            "frame": "world",
                            "data": [{"name": "authored", "position": [9, 8, 7], "quaternion": [1, 0, 0, 0]}],
                        },
                        "trans": [],
                    },
                },
            ],
        },
        "next": {"success": [next_node]},
    }


@pytest.fixture
def source():
    template = {
        "schema": "fastsim/2",
        "runtime": {"seed": 9, "frequency_hz": 100},
        "scenario": {
            "scene": {
                "environment": {"use": "scene://synthetic/room"},
                "robots": {"robot": {"use": "robot://synthetic/robot", "pose": {"xyz_m": [0, 0, 0]}}},
                "objects": {
                    "vessel": {
                        "use": "object://synthetic/cup",
                        "scale": [0.002, 0.002, 0.002],
                        "pose": {"xyz_m": [9, 9, 9], "quat_xyzw": [0, 0, 0, 1]},
                        "metadata": {"retain": "authored component behavior"},
                    },
                },
            },
            "behavior": {
                "task": {
                    "schema": "mission-blueprint/3",
                    "entry": "acquire",
                    "acquire": motion_node("world_to_tool", "deposit"),
                    "deposit": motion_node("world_to_tool", "done"),
                    "done": {"kind": "success"},
                },
            },
        },
    }
    condition = {
        "name": "compatible_transfer",
        "action_type": "pick_then_place",
        "source_action_id": "task-transfer-17",
        "source_action_name": "task-transfer",
        "base": {"place_object_id": "cup", "target_object_id": "table"},
        "pose": {
            "pick": {"source_action_name": "grasp-vessel"},
            "place": {"source_action_name": "release-vessel"},
        },
    }
    layout = {
        "objects": [
            {
                "object_id": "cup",
                "category": "rigid",
                "unit_scale": [0.001] * 3,
                "scale": [2.0] * 3,
                "y_axis_up": False,
            }
        ],
        "stages": [{"name": "initial", "objects": [{"object_id": "cup"}], "ik_conditions": [condition]}],
    }
    rotation = [math.sqrt(0.5), 0.0, math.sqrt(0.5), 0.0]
    records = [
        {
            "type": "placement",
            "object_id": "cup",
            "stage_name": "initial",
            "stage_idx": 0,
            "retry": 2,
            "success": True,
            "stage_success": True,
            "pose_frame": "sim_world",
            "pose_world": world_pose([1, 2, 3], rotation),
        },
        {
            "type": "ik_joint_state",
            "stage_name": "initial",
            "stage_idx": 0,
            "retry": 2,
            "condition_name": "compatible_transfer",
            "action_type": "pick_then_place",
            "success": True,
            "stage_success": True,
            "approximate_joint_state": False,
            "joint_names": ["joint_a"],
            "joint_positions_rad": [0.1],
            "motion_gen_name": "right",
        },
        {
            "type": "pick_and_place_pose_pairs",
            "condition_name": "compatible_transfer",
            "source_action_id": "task-transfer-17",
            "source_action_name": "task-transfer",
            "source_pick_action_name": "grasp-vessel",
            "source_place_action_name": "release-vessel",
            "place_object_id": "cup",
            "target_object_id": "table",
            "pose_frame": "sim_world",
            "pose_semantics": "ee_world",
            "pairs": [
                {
                    "pick_candidate_id": "grasp-2",
                    "pick_pose": world_pose([1, 2, 4]),
                    "place_pose": world_pose([4, 5, 6]),
                },
                {
                    "pick_candidate_id": "grasp-8",
                    "pick_pose": world_pose([3, 2, 1]),
                    "place_pose": world_pose([6, 5, 4], rotation),
                },
            ],
        },
    ]
    bindings = {
        "expected_stages": ["initial"],
        "conventions": {"length_unit": "m", "up_axis": "Z", "pose_frame": "sim_world"},
        "entities": [{"object_id": "cup", "stage_name": "initial", "group": "objects", "entity": "vessel"}],
        "pairs": [
            {
                "condition_name": "compatible_transfer",
                "stage_name": "initial",
                "pair_index": 1,
                "pick": {"node": "acquire", "motion": "move", "source_action_name": "grasp-vessel"},
                "place": {"node": "deposit", "motion": "move", "source_action_name": "release-vessel"},
            }
        ],
    }
    return template, layout, records, bindings


def target(run, node):
    motions = run["scenario"]["behavior"]["task"][node]["action"]["motions"]
    return next(motion for motion in motions if motion["name"] == "move")["target"]


def target_entry(run, node):
    return target(run, node)["pose"]["data"][0]


def assert_rejected(source, code):
    with pytest.raises(ConversionError) as error:
        assemble(*source)
    assert error.value.code == code
    assert error.value.path
    assert error.value.to_dict()["message"]


def test_actual_world_pair_exports_one_compatible_selection_and_preserves_template(source):
    original = deepcopy(source)
    result = assemble(*source)
    assert source == original
    expected = deepcopy(source[0])
    expected["scenario"]["scene"]["objects"]["vessel"]["pose"] = {
        "xyz_m": [1.0, 2.0, 3.0],
        "quat_xyzw": [0.0, math.sqrt(0.5), 0.0, math.sqrt(0.5)],
    }
    target_entry(expected, "acquire")["position"] = [3.0, 2.0, 1.0]
    target_entry(expected, "deposit")["position"] = [6.0, 5.0, 4.0]
    target_entry(expected, "deposit")["quaternion"] = [math.sqrt(0.5), 0.0, math.sqrt(0.5), 0.0]
    assert result.run == expected
    assert len(result.changes) == 3
    assert result.checks["simulation"] == "not_run"
    assert result.checks["physical_compatibility"] == "not_certified"


def test_motion_recipe_binding_uses_explicit_name_without_reordering(source):
    motions = source[0]["scenario"]["behavior"]["task"]["acquire"]["action"]["motions"]
    untouched = deepcopy(motions[0])
    untouched["name"] = "authored-other-motion"
    motions.insert(0, untouched)
    result = assemble(*source)
    final_motions = result.run["scenario"]["behavior"]["task"]["acquire"]["action"]["motions"]
    assert final_motions[0] == untouched
    assert [motion["name"] for motion in final_motions] == ["authored-other-motion", "move"]
    assert target_entry(result.run, "acquire")["position"] == [3.0, 2.0, 1.0]


def test_rejects_legacy_motion_mapping_instead_of_coercing_it(source):
    action = source[0]["scenario"]["behavior"]["task"]["acquire"]["action"]
    action["motions"] = {"move": action["motions"][0]}
    assert_rejected(source, "MOTION_LIST_REQUIRED")


def test_rejects_duplicate_motion_names_in_ordered_recipe(source):
    motions = source[0]["scenario"]["behavior"]["task"]["acquire"]["action"]["motions"]
    motions.append(deepcopy(motions[0]))
    assert_rejected(source, "MOTION_IDENTITY_REQUIRED")


def test_replacement_record_scale_is_multiplied_by_explicit_unit_scale(source):
    source[2][0]["scale"] = [3.0] * 3
    source[0]["scenario"]["scene"]["objects"]["vessel"]["scale"] = [0.003] * 3
    assert assemble(*source).run["scenario"]["scene"]["objects"]["vessel"]["scale"] == [0.003] * 3


def test_rejects_effective_scale_conflict(source):
    source[0]["scenario"]["scene"]["objects"]["vessel"]["scale"] = [2.0] * 3
    assert_rejected(source, "SCALE_CONFLICT")


@pytest.mark.parametrize("field", ["unit_scale", "scale"])
def test_requires_explicit_asset_scale_convention(source, field):
    del source[1]["objects"][0][field]
    with pytest.raises(ConversionError):
        assemble(*source)


def test_rejects_y_up_asset_without_guessing_root_alignment(source):
    source[1]["objects"][0]["y_axis_up"] = True
    with pytest.raises(ConversionError):
        assemble(*source)


@pytest.mark.parametrize("field", ["success", "stage_success"])
@pytest.mark.parametrize("record_index", [0, 1])
def test_rejects_failed_stage_or_record(source, field, record_index):
    source[2][record_index][field] = False
    assert_rejected(source, "FAILED_RESULT")


def test_rejects_approximate_ik(source):
    source[2][1]["approximate_joint_state"] = True
    assert_rejected(source, "APPROXIMATE_RESULT")


@pytest.mark.parametrize("field", ["success", "stage_success", "stage_idx", "retry"])
def test_completion_evidence_cannot_omit_required_fields(source, field):
    del source[2][1][field]
    assert_rejected(
        source,
        {
            "success": "SUCCESS_REQUIRED",
            "stage_success": "SUCCESS_REQUIRED",
            "stage_idx": "STAGE_INDEX_CONFLICT",
            "retry": "RETRY_REQUIRED",
        }[field],
    )


def test_expected_stages_cannot_hide_missing_tail(source):
    source[1]["stages"].append({"name": "tail", "objects": [{"object_id": "cup"}]})
    assert_rejected(source, "STAGE_COVERAGE")


@pytest.mark.parametrize(
    ("index", "code"), [(0, "PLACEMENT_COVERAGE"), (1, "IK_COVERAGE"), (2, "PAIR_RECORD_REQUIRED")]
)
def test_rejects_missing_evidence(source, index, code):
    del source[2][index]
    assert_rejected(source, code)


@pytest.mark.parametrize(
    ("index", "code"), [(0, "PLACEMENT_COVERAGE"), (1, "IK_COVERAGE"), (2, "PAIR_RECORD_REQUIRED")]
)
def test_rejects_duplicate_evidence(source, index, code):
    source[2].append(deepcopy(source[2][index]))
    assert_rejected(source, code)


def test_rejects_records_from_different_global_retries(source):
    source[2][1]["retry"] = 3
    assert_rejected(source, "MIXED_RETRIES")


def test_rejects_stage_index_conflict(source):
    source[2][0]["stage_idx"] = 7
    assert_rejected(source, "STAGE_INDEX_CONFLICT")


def test_rejects_unknown_stage_records(source):
    source[2].append({"type": "ik_joint_state", "stage_name": "unknown"})
    assert_rejected(source, "UNKNOWN_STAGE")


def test_rejects_duplicate_configuration_stage_names(source):
    source[1]["stages"].append(deepcopy(source[1]["stages"][0]))
    source[3]["expected_stages"].append("initial")
    assert_rejected(source, "DUPLICATE_STAGE")


def test_rejects_ambiguous_condition_names(source):
    source[1]["stages"][0]["ik_conditions"].append(deepcopy(source[1]["stages"][0]["ik_conditions"][0]))
    assert_rejected(source, "DUPLICATE_CONDITION")


def test_rejects_unprovable_empty_stage(source):
    source[1]["stages"].append({"name": "empty"})
    source[3]["expected_stages"].append("empty")
    assert_rejected(source, "UNPROVABLE_STAGE")


def test_rejects_later_placement_as_initial_state(source):
    source[1]["stages"].append({"name": "final", "objects": [{"object_id": "cup"}]})
    source[3]["expected_stages"].append("final")
    record = deepcopy(source[2][0])
    record.update(stage_name="final", stage_idx=1)
    record["pose_world"] = world_pose([7, 8, 9])
    source[2].append(record)
    source[3]["entities"][0]["stage_name"] = "final"
    assert_rejected(source, "INITIAL_STAGE_REQUIRED")


def test_rejects_destination_overwrite_by_two_phases(source):
    source[3]["pairs"][0]["place"]["node"] = "acquire"
    assert_rejected(source, "TARGET_CONFLICT")


def test_rejects_undeclared_binding_fields(source):
    source[3]["pairs"][0]["position_override"] = [0, 0, 0]
    assert_rejected(source, "UNKNOWN_FIELD")


@pytest.mark.parametrize(
    "field", ["source_action_id", "source_action_name", "source_pick_action_name", "source_place_action_name"]
)
def test_rejects_pair_source_identity_conflicts(source, field):
    source[2][2][field] = "another-source"
    assert_rejected(source, "SOURCE_CONFLICT")


def test_rejects_bound_phase_identity_conflict(source):
    source[3]["pairs"][0]["pick"]["source_action_name"] = "another-source"
    assert_rejected(source, "SOURCE_CONFLICT")


def test_missing_source_identity_cannot_be_inferred_from_condition_name(source):
    condition = source[1]["stages"][0]["ik_conditions"][0]
    for key in ("source_action_id", "source_action_name"):
        del condition[key]
        del source[2][2][key]
    assert_rejected(source, "SOURCE_IDENTITY_REQUIRED")


@pytest.mark.parametrize("identity", ["   ", 123, {"id": "task-transfer-17"}])
def test_source_identity_must_be_a_nonempty_string(source, identity):
    condition = source[1]["stages"][0]["ik_conditions"][0]
    condition["source_action_id"] = identity
    source[2][2]["source_action_id"] = identity
    del condition["source_action_name"]
    del source[2][2]["source_action_name"]
    with pytest.raises(ConversionError):
        assemble(*source)


def test_missing_phase_identity_cannot_be_inferred_from_binding(source):
    del source[1]["stages"][0]["ik_conditions"][0]["pose"]["pick"]["source_action_name"]
    assert_rejected(source, "IDENTITY_REQUIRED")


@pytest.mark.parametrize("field", ["place_object_id", "target_object_id"])
def test_rejects_pair_object_conflicts(source, field):
    source[2][2][field] = "other-object"
    assert_rejected(source, "OBJECT_CONFLICT")


@pytest.mark.parametrize("selection", [-1, 2, True, "0"])
def test_pair_selection_must_be_an_explicit_existing_integer(source, selection):
    source[3]["pairs"][0]["pair_index"] = selection
    assert_rejected(source, "PAIR_INDEX")


def test_independent_candidates_cannot_replace_compatible_pairs(source):
    source[2][2]["type"] = "place_pose"
    source[2][2]["pose_world"] = {"0": world_pose([0, 0, 0])}
    assert_rejected(source, "PAIR_RECORD_REQUIRED")


@pytest.mark.parametrize("field", ["pose_frame", "pose_semantics"])
def test_rejects_unknown_pair_pose_semantics(source, field):
    source[2][2][field] = "target"
    assert_rejected(source, "PAIR_SEMANTICS")


def test_anchor_pairs_cannot_replace_ee_pose_pairs(source):
    source[2][2]["type"] = "grasp_anchor_pairs"
    assert_rejected(source, "PAIR_RECORD_REQUIRED")


def test_missing_pair_phase_does_not_fall_back_to_another_candidate(source):
    del source[2][2]["pairs"][1]["place_pose"]
    assert_rejected(source, "MAPPING_REQUIRED")


def test_rejects_object_frame_destination(source):
    target(source[0], "acquire")["pose"]["frame"] = "object"
    assert_rejected(source, "WORLD_TARGET_REQUIRED")


def test_rejects_post_pose_transform_chain(source):
    target(source[0], "acquire")["trans"] = [
        {"name": "object_to_tool", "from_object": "vessel", "to_link": "tool"},
    ]
    with pytest.raises(ConversionError):
        assemble(*source)


@pytest.mark.parametrize("offset", [[0.1, 0, 0], [0, -0.2, 0], [0, 0, 0.3]])
def test_rejects_world_offset_that_would_shift_the_selected_candidate(source, offset):
    target(source[0], "acquire")["world_offset_m"] = offset
    assert_rejected(source, "TARGET_TRANSFORM_UNSUPPORTED")


def test_accepts_explicit_zero_world_offset(source):
    target(source[0], "acquire")["world_offset_m"] = [0, 0, 0]
    result = assemble(*source)
    assert target_entry(result.run, "acquire")["position"] == [3, 2, 1]


@pytest.mark.parametrize("quaternion", [[0, 0, 0, 0], [2, 0, 0, 0], [float("nan"), 0, 0, 0], [True, 0, 0, 0]])
def test_rejects_invalid_quaternion_without_normalization(source, quaternion):
    source[2][2]["pairs"][1]["pick_pose"]["quaternion_wxyz"] = quaternion
    with pytest.raises(ConversionError) as error:
        assemble(*source)
    assert error.value.code in {"INVALID_QUATERNION", "INVALID_VECTOR"}


def test_rejects_legacy_quaternion_key(source):
    value = source[2][2]["pairs"][1]["pick_pose"]
    value["quaternion"] = value.pop("quaternion_wxyz")
    assert_rejected(source, "INVALID_VECTOR")


def test_rejects_nonfinite_position(source):
    source[2][0]["pose_world"]["position"][0] = float("inf")
    assert_rejected(source, "INVALID_VECTOR")


def test_template_requires_a_single_existing_inline_candidate(source):
    destination = target(source[0], "acquire")
    destination["pose"]["data"].append(deepcopy(destination["pose"]["data"][0]))
    assert_rejected(source, "INLINE_SINGLETON_REQUIRED")


def test_rejects_two_robot_templates(source):
    source[0]["scenario"]["scene"]["robots"]["another"] = {"use": "robot://synthetic/another"}
    assert_rejected(source, "SINGLE_ROBOT_REQUIRED")


@pytest.mark.parametrize("bind_robot", [False, True])
def test_real_reserved_initial_robot_record_is_independent_of_first_stage_name(source, bind_robot):
    source[1]["stages"][0]["name"] = "spawn-cup"
    source[3]["expected_stages"] = ["spawn-cup"]
    source[3]["entities"][0]["stage_name"] = "spawn-cup"
    source[3]["pairs"][0]["stage_name"] = "spawn-cup"
    for record in source[2]:
        if record.get("stage_name") == "initial":
            record["stage_name"] = "spawn-cup"
    source[2].append(
        {
            "type": "robot_base_pose",
            "stage_name": "initial",
            "pose_frame": "sim_world",
            "pose_world": world_pose([0.2, 0.3, 0.04]),
        }
    )
    if bind_robot:
        source[3]["robot_start"] = {"stage_name": "initial", "entity": "robot"}
    result = assemble(*source)
    if bind_robot:
        assert result.run["scenario"]["scene"]["robots"]["robot"]["pose"] == {
            "xyz_m": [0.2, 0.3, 0.04],
            "quat_xyzw": [0.0, 0.0, 0.0, 1.0],
        }
    else:
        assert result.run["scenario"]["scene"]["robots"] == source[0]["scenario"]["scene"]["robots"]
