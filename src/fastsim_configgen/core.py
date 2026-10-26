"""Pure assembly: no asset I/O, inference, planning, or runtime state mutation."""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass
from typing import Any


class ConversionError(ValueError):
    """One actionable failure in the experimental conversion contract."""

    def __init__(self, code: str, path: str, message: str):
        self.code, self.path, self.message = code, path, message
        super().__init__(f"{code} at {path}: {message}")

    def to_dict(self) -> dict:
        return {"code": self.code, "path": self.path, "message": self.message}


@dataclass(frozen=True)
class Assembly:
    run: dict
    changes: list[dict]
    checks: dict


def require(condition: bool, code: str, path: str, message: str) -> None:
    if not condition:
        raise ConversionError(code, path, message)


def mapping(value: Any, path: str) -> dict:
    require(isinstance(value, dict), "MAPPING_REQUIRED", path, "expected an object")
    return value


def fields(value: dict, allowed: set[str], required: set[str], path: str) -> None:
    require(not (set(value) - allowed), "UNKNOWN_FIELD", path, f"unknown fields: {sorted(set(value) - allowed)}")
    require(not (required - set(value)), "MISSING_FIELD", path, f"required fields: {sorted(required - set(value))}")


def name(value: Any, path: str) -> str:
    require(isinstance(value, str) and bool(value.strip()), "IDENTITY_REQUIRED", path, "expected a nonempty identity")
    return value


def vector(value: Any, size: int, path: str) -> list[float]:
    require(isinstance(value, (list, tuple)) and len(value) == size, "INVALID_VECTOR", path, f"expected {size} numbers")
    require(
        all(type(v) in (int, float) and math.isfinite(v) for v in value),
        "INVALID_VECTOR",
        path,
        "numbers must be finite and cannot be booleans",
    )
    return [float(v) for v in value]


def pose(value: Any, path: str) -> dict:
    value = mapping(value, path)
    position = vector(value.get("position"), 3, path + ".position")
    quaternion = vector(value.get("quaternion_wxyz"), 4, path + ".quaternion_wxyz")
    require(
        abs(math.sqrt(sum(v * v for v in quaternion)) - 1.0) <= 1e-3,
        "INVALID_QUATERNION",
        path,
        "expected a unit WXYZ quaternion; no automatic normalization",
    )
    return {"position": position, "quaternion_wxyz": quaternion}


def stage_objects(stage: dict, path: str) -> list[str]:
    raw = stage.get("objects")
    if raw is not None:
        require(isinstance(raw, list), "INVALID_STAGE", path + ".objects", "expected a list")
        return [name(mapping(item, path).get("object_id"), path + ".object_id") for item in raw]
    object_id = mapping(stage.get("base", {}), path + ".base").get("object_id")
    return [name(object_id, path + ".base.object_id")] if object_id is not None else []


def _evidence(config: dict, records: list[dict], expected_stages: Any) -> tuple[dict, dict, dict]:
    stages = config.get("stages")
    require(isinstance(stages, list) and bool(stages), "STAGES_REQUIRED", "layout.stages", "expected nonempty stages")
    assert isinstance(stages, list)
    stage_names = [name(mapping(s, "layout.stages").get("name"), "layout.stages.name") for s in stages]
    require(len(set(stage_names)) == len(stage_names), "DUPLICATE_STAGE", "layout.stages", "stage names must be unique")
    require(
        expected_stages == stage_names,
        "STAGE_COVERAGE",
        "bindings.expected_stages",
        "must exactly match all LayoutGen stages in source order",
    )
    require(
        isinstance(records, list) and bool(records) and len(records) <= 100_000,
        "INVALID_RESULTS",
        "results",
        "expected 1..100000 records",
    )
    for index, record in enumerate(records):
        mapping(record, f"results[{index}]")
        if "stage_name" in record and record.get("type") != "robot_base_pose":
            require(
                record["stage_name"] in stage_names, "UNKNOWN_STAGE", f"results[{index}]", "stage is absent from config"
            )
        require(
            record.get("success") is not False and record.get("stage_success") is not False,
            "FAILED_RESULT",
            f"results[{index}]",
            "failed or diagnostic results cannot be accepted",
        )
        require(
            not record.get("approximate_joint_state"),
            "APPROXIMATE_RESULT",
            f"results[{index}]",
            "approximate IK evidence cannot be accepted",
        )
    placement_index: dict[tuple[str, str], dict] = {}
    condition_index: dict[str, tuple[str, dict]] = {}
    first_placement: dict[str, str] = {}
    retries: set[int] = set()
    for stage_idx, (stage, stage_name) in enumerate(zip(stages, stage_names)):
        object_ids = stage_objects(stage, f"layout.stages[{stage_idx}]")
        require(len(set(object_ids)) == len(object_ids), "DUPLICATE_OBJECT", stage_name, "duplicate stage object")
        conditions = stage.get("ik_conditions", [])
        require(isinstance(conditions, list), "INVALID_CONDITIONS", stage_name, "ik_conditions must be a list")
        require(
            bool(object_ids or conditions),
            "UNPROVABLE_STAGE",
            stage_name,
            "empty stages have no completion evidence in the supported LayoutGen export",
        )
        for object_id in object_ids:
            first_placement.setdefault(object_id, stage_name)
            selected = [
                r
                for r in records
                if r.get("type") == "placement"
                and r.get("stage_name") == stage_name
                and r.get("object_id") == object_id
            ]
            require(
                len(selected) == 1, "PLACEMENT_COVERAGE", f"{stage_name}/{object_id}", "expected one placement record"
            )
            record = selected[0]
            _successful(record, stage_idx, retries, f"{stage_name}/{object_id}")
            placement_index[(stage_name, object_id)] = record
        for condition in conditions:
            condition = mapping(condition, stage_name + ".ik_conditions")
            condition_name = name(condition.get("name"), stage_name + ".ik_conditions.name")
            require(
                condition_name not in condition_index,
                "DUPLICATE_CONDITION",
                condition_name,
                "condition names must be globally unique because pose records have no stage identity",
            )
            condition_index[condition_name] = (stage_name, condition)
            selected = [
                r
                for r in records
                if r.get("type") == "ik_joint_state"
                and r.get("stage_name") == stage_name
                and r.get("condition_name") == condition_name
            ]
            require(len(selected) == 1, "IK_COVERAGE", condition_name, "expected one stage-scoped IK evidence record")
            _successful(selected[0], stage_idx, retries, condition_name)
            require(
                selected[0].get("action_type") == condition.get("action_type"),
                "ACTION_TYPE_CONFLICT",
                condition_name,
                "IK action type differs from the LayoutGen configuration",
            )
    require(len(retries) == 1, "MIXED_RETRIES", "results", "all completion evidence must belong to one retry")
    expected_placements = set(placement_index)
    expected_ik = {(s, c) for c, (s, _) in condition_index.items()}
    for r in records:
        if r.get("type") == "placement":
            require(
                (r.get("stage_name"), r.get("object_id")) in expected_placements,
                "UNEXPECTED_PLACEMENT",
                "results",
                "placement has no corresponding configured stage object",
            )
        if r.get("type") == "ik_joint_state":
            require(
                (r.get("stage_name"), r.get("condition_name")) in expected_ik,
                "UNEXPECTED_IK",
                "results",
                "IK evidence has no corresponding configured condition",
            )
    return placement_index, condition_index, first_placement


def _successful(record: dict, stage_idx: int, retries: set, path: str) -> None:
    require(
        record.get("success") is True and record.get("stage_success") is True,
        "SUCCESS_REQUIRED",
        path,
        "both success and stage_success must be explicitly true",
    )
    require(
        type(record.get("stage_idx")) is int and record["stage_idx"] == stage_idx,
        "STAGE_INDEX_CONFLICT",
        path,
        "stage_idx differs from source configuration order",
    )
    require(
        type(record.get("retry")) is int and record["retry"] >= 0,
        "RETRY_REQUIRED",
        path,
        "expected a nonnegative integer retry",
    )
    retries.add(record["retry"])


def _entity(scene: dict, group: str, entity_id: str) -> dict:
    require(
        group in {"objects", "articulations", "robots"},
        "UNSUPPORTED_ENTITY_GROUP",
        group,
        "supported groups: objects, articulations, robots",
    )
    require(
        entity_id in scene.get(group, {}),
        "MISSING_ENTITY",
        f"scene.{group}.{entity_id}",
        "destination must already exist in the complete template",
    )
    return mapping(scene[group][entity_id], f"scene.{group}.{entity_id}")


def _target(task: dict, binding: dict, path: str) -> tuple[dict, str]:
    fields(binding, {"node", "motion", "source_action_name"}, {"node", "motion", "source_action_name"}, path)
    node_id = name(binding["node"], path + ".node")
    motion_id = name(binding["motion"], path + ".motion")
    node = mapping(task.get(node_id), path + ".node")
    require(node.get("kind") == "action", "ACTION_REQUIRED", path, "destination must be an existing action node")
    action = mapping(node.get("action"), path + ".action")
    motions = action.get("motions")
    require(
        isinstance(motions, list),
        "MOTION_LIST_REQUIRED",
        path + ".motions",
        "native Motion recipes must be an ordered list with explicit names",
    )
    assert isinstance(motions, list)
    selected = [motion for motion in motions if isinstance(motion, dict) and motion.get("name") == motion_id]
    require(
        len(selected) == 1,
        "MOTION_IDENTITY_REQUIRED",
        path + ".motion",
        "motion name must identify exactly one existing recipe entry",
    )
    motion = selected[0]
    target = mapping(motion.get("target"), path + ".target")
    source = mapping(target.get("pose"), path + ".target.pose")
    require(
        source.get("frame") == "world", "WORLD_TARGET_REQUIRED", path, "only explicit world-frame targets are supported"
    )
    require(
        not target.get("trans")
        and vector(target.get("world_offset_m", [0, 0, 0]), 3, path + ".world_offset_m") == [0, 0, 0],
        "TARGET_TRANSFORM_UNSUPPORTED",
        path,
        "world pose targets with additional transforms require explicit support",
    )
    require(
        source.get("source") == "inline" and isinstance(source.get("data"), list) and len(source["data"]) == 1,
        "INLINE_SINGLETON_REQUIRED",
        path,
        "target must contain exactly one existing inline pose",
    )
    entry = mapping(source["data"][0], path + ".target.pose.data[0]")
    require(
        "position" in entry and "quaternion" in entry and "name" in entry,
        "POSE_TARGET_REQUIRED",
        path,
        "target must already contain a named position/quaternion pose",
    )
    return entry, f"scenario.behavior.task.{node_id}.action.motions[name={motion_id}].target.pose.data"


def assemble(template: dict, layout_config: dict, records: list[dict], bindings: dict) -> Assembly:
    """Assemble one Run using only explicit, successful, compatible pose bindings.

    This pure function neither verifies files/OSS nor certifies physical compatibility.
    The CLI performs those I/O gates and native compilation before writing an output.
    """
    for value, path in [(template, "template"), (layout_config, "layout"), (bindings, "bindings")]:
        mapping(value, path)
    fields(
        bindings,
        {"expected_stages", "conventions", "entities", "robot_start", "pairs"},
        {"expected_stages", "conventions", "entities", "pairs"},
        "bindings",
    )
    require(
        bindings["conventions"] == {"length_unit": "m", "up_axis": "Z", "pose_frame": "sim_world"},
        "UNSUPPORTED_CONVENTIONS",
        "bindings.conventions",
        "first version accepts metre, Z-up, sim_world only",
    )
    require(template.get("schema") == "fastsim/2", "RUN_SCHEMA", "template.schema", "expected fastsim/2")
    placements, conditions, first = _evidence(layout_config, records, bindings["expected_stages"])
    run = deepcopy(template)
    scene = mapping(mapping(run.get("scenario"), "scenario").get("scene"), "scenario.scene")
    task = mapping(mapping(run["scenario"].get("behavior"), "scenario.behavior").get("task"), "scenario.behavior.task")
    require(
        task.get("schema") == "mission-blueprint/3",
        "TASK_SCHEMA",
        "scenario.behavior.task",
        "expected mission-blueprint/3",
    )
    robots = mapping(scene.get("robots"), "scenario.scene.robots")
    require(len(robots) == 1, "SINGLE_ROBOT_REQUIRED", "scenario.scene.robots", "first version supports one robot")
    catalog = layout_config.get("objects")
    require(
        isinstance(catalog, list), "OBJECT_CATALOG_REQUIRED", "layout.objects", "expected an explicit object catalog"
    )
    assert isinstance(catalog, list)
    objects = {}
    for obj in catalog:
        obj = mapping(obj, "layout.objects")
        object_id = name(obj.get("object_id"), "layout.objects.object_id")
        require(object_id not in objects, "DUPLICATE_OBJECT", object_id, "catalog object IDs must be unique")
        objects[object_id] = obj
    entities = bindings["entities"]
    require(
        isinstance(entities, list) and bool(entities),
        "ENTITY_BINDINGS_REQUIRED",
        "bindings.entities",
        "expected nonempty bindings",
    )
    changes: list[dict] = []
    seen_objects: set[str] = set()
    destinations: set[tuple[str, str]] = set()
    for index, binding in enumerate(entities):
        path = f"bindings.entities[{index}]"
        binding = mapping(binding, path)
        fields(
            binding,
            {"object_id", "stage_name", "group", "entity"},
            {"object_id", "stage_name", "group", "entity"},
            path,
        )
        object_id, stage_name = name(binding["object_id"], path), name(binding["stage_name"], path)
        group, entity_id = name(binding["group"], path), name(binding["entity"], path)
        require(object_id in objects, "MISSING_OBJECT", path, "object is absent from LayoutGen catalog")
        require(
            object_id not in seen_objects and (group, entity_id) not in destinations,
            "DUPLICATE_BINDING",
            path,
            "source objects and destination entities must be one-to-one",
        )
        seen_objects.add(object_id)
        destinations.add((group, entity_id))
        category = objects[object_id].get("category")
        require(
            (category, group) in {("rigid", "objects"), ("articulated", "articulations")},
            "ENTITY_KIND_CONFLICT",
            path,
            "LayoutGen category must match destination physical kind",
        )
        require(
            first.get(object_id) == stage_name,
            "INITIAL_STAGE_REQUIRED",
            path,
            "only the object's first placement stage may initialize the Run",
        )
        record = placements[(stage_name, object_id)]
        require(record.get("pose_frame") == "sim_world", "POSE_FRAME_REQUIRED", path, "placement must be in sim_world")
        entity = _entity(scene, group, entity_id)
        value = pose(record.get("pose_world"), path + ".pose_world")
        w, x, y, z = value["quaternion_wxyz"]
        new_pose = {"xyz_m": value["position"], "quat_xyzw": [x, y, z, w]}
        old_pose = deepcopy(entity.get("pose"))
        entity["pose"] = new_pose
        changes.append(
            {
                "path": f"scenario.scene.{group}.{entity_id}.pose",
                "before": old_pose,
                "after": new_pose,
                "source": {"type": "placement", "stage_name": stage_name, "object_id": object_id},
            }
        )
        obj = objects[object_id]
        require(
            "unit_scale" in obj and "scale" in obj,
            "SCALE_REQUIRED",
            path,
            "catalog must explicitly declare unit_scale and scale; legacy defaults are not assumed",
        )

        def scale3(value: Any, location: str) -> list[float]:
            return vector([value] * 3 if type(value) in (int, float) else value, 3, location)

        units = scale3(obj["unit_scale"], path + ".unit_scale")
        relative_scale = scale3(record.get("scale", obj["scale"]), path + ".scale")
        source_scale = [a * b for a, b in zip(units, relative_scale)]
        require(
            not obj.get("y_axis_up") and not record.get("axis_y_up"),
            "UNSUPPORTED_ASSET_AXIS",
            path,
            "prepare Z-up assets before LayoutGen; per-object Y-up conversion is not supported",
        )
        require(all(s > 0 for s in source_scale), "INVALID_SCALE", path, "effective scale must be positive")
        target_scale = entity.get("scale", [1, 1, 1])
        target_scale = [target_scale] * 3 if type(target_scale) in (int, float) else target_scale
        require(
            all(
                math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
                for a, b in zip(vector(target_scale, 3, path + ".destination.scale"), source_scale)
            ),
            "SCALE_CONFLICT",
            path,
            "template must already use the same effective asset scale; automatic rescaling is unsupported",
        )
    require(
        seen_objects == set(first),
        "ENTITY_COVERAGE",
        "bindings.entities",
        "every placed object must map to exactly one existing scene entity",
    )
    if "robot_start" in bindings:
        binding = mapping(bindings["robot_start"], "bindings.robot_start")
        fields(binding, {"stage_name", "entity"}, {"stage_name", "entity"}, "bindings.robot_start")
        require(
            binding["stage_name"] == "initial",
            "INITIAL_STAGE_REQUIRED",
            "bindings.robot_start",
            "robot start must use LayoutGen's reserved initial robot-base record",
        )
        selected = [
            r for r in records if r.get("type") == "robot_base_pose" and r.get("stage_name") == binding["stage_name"]
        ]
        require(
            len(selected) == 1 and selected[0].get("pose_frame") == "sim_world",
            "ROBOT_POSE_REQUIRED",
            "bindings.robot_start",
            "expected one sim_world robot base record",
        )
        entity = _entity(scene, "robots", binding["entity"])
        value = pose(selected[0].get("pose_world"), "bindings.robot_start")
        w, x, y, z = value["quaternion_wxyz"]
        new_pose = {"xyz_m": value["position"], "quat_xyzw": [x, y, z, w]}
        changes.append(
            {
                "path": f"scenario.scene.robots.{binding['entity']}.pose",
                "before": deepcopy(entity.get("pose")),
                "after": new_pose,
                "source": {"type": "robot_base_pose", "stage_name": binding["stage_name"]},
            }
        )
        entity["pose"] = new_pose
    pairs = bindings["pairs"]
    require(
        isinstance(pairs, list) and bool(pairs),
        "PAIR_BINDINGS_REQUIRED",
        "bindings.pairs",
        "expected explicit pair selections",
    )
    bound_conditions: set[str] = set()
    changed_targets: set[str] = set()
    for index, binding in enumerate(pairs):
        path = f"bindings.pairs[{index}]"
        binding = mapping(binding, path)
        fields(
            binding,
            {"condition_name", "stage_name", "pair_index", "pick", "place"},
            {"condition_name", "stage_name", "pair_index", "pick", "place"},
            path,
        )
        condition_name = name(binding["condition_name"], path)
        require(
            condition_name in conditions and condition_name not in bound_conditions,
            "CONDITION_BINDING",
            path,
            "condition must exist and be bound once",
        )
        bound_conditions.add(condition_name)
        stage_name, condition = conditions[condition_name]
        require(stage_name == binding["stage_name"], "STAGE_CONFLICT", path, "condition belongs to another stage")
        require(
            condition.get("action_type") in {"pick_then_place", "pick_and_place"},
            "UNSUPPORTED_ACTION",
            path,
            "first version supports paired pick/place conditions only",
        )
        base = mapping(condition.get("base"), path + ".condition.base")
        require(
            base.get("place_object_id") in seen_objects,
            "OBJECT_BINDING_REQUIRED",
            path,
            "manipulated object must have an entity binding",
        )
        selected = [
            r
            for r in records
            if r.get("type") == "pick_and_place_pose_pairs" and r.get("condition_name") == condition_name
        ]
        require(len(selected) == 1, "PAIR_RECORD_REQUIRED", path, "expected one paired pose record")
        record = selected[0]
        require(
            record.get("pose_frame") == "sim_world" and record.get("pose_semantics") == "ee_world",
            "PAIR_SEMANTICS",
            path,
            "expected sim_world EE pose pairs",
        )
        for key in ("source_action_id", "source_action_name"):
            if condition.get(key) is not None:
                name(condition[key], path + "." + key)
            require(
                record.get(key) == condition.get(key), "SOURCE_CONFLICT", path, f"{key} conflicts with source config"
            )
        require(
            bool(condition.get("source_action_id") or condition.get("source_action_name")),
            "SOURCE_IDENTITY_REQUIRED",
            path,
            "paired condition must carry an explicit source action identity",
        )
        for key in ("place_object_id", "target_object_id"):
            require(record.get(key) == base.get(key), "OBJECT_CONFLICT", path, f"{key} differs from source config")
        selection = binding["pair_index"]
        available = record.get("pairs")
        require(
            isinstance(available, list) and type(selection) is int and 0 <= selection < len(available),
            "PAIR_INDEX",
            path,
            "pair_index must select one existing successful pair",
        )
        assert isinstance(available, list)
        pair = mapping(available[selection], path + ".pair")
        condition_pose = mapping(condition.get("pose"), path + ".condition.pose")
        for phase in ("pick", "place"):
            destination = mapping(binding[phase], path + "." + phase)
            source_name = name(
                mapping(condition_pose.get(phase), path).get("source_action_name"), path + ".source_action_name"
            )
            require(
                destination.get("source_action_name") == source_name
                and record.get(f"source_{phase}_action_name") == source_name,
                "SOURCE_CONFLICT",
                path,
                f"{phase} source action identity must agree across all inputs",
            )
            entry, target_path = _target(task, destination, path + "." + phase)
            require(
                target_path not in changed_targets,
                "TARGET_CONFLICT",
                path,
                "two bindings cannot overwrite one motion target",
            )
            changed_targets.add(target_path)
            value = pose(pair.get(phase + "_pose"), path + ".pair." + phase + "_pose")
            before = deepcopy(entry)
            entry["position"] = value["position"]
            entry["quaternion"] = value["quaternion_wxyz"]
            changes.append(
                {
                    "path": target_path,
                    "before": before,
                    "after": deepcopy(entry),
                    "source": {
                        "condition_name": condition_name,
                        "pair_index": selection,
                        "phase": phase,
                        "source_action_name": source_name,
                    },
                }
            )
    require(
        bound_conditions == set(conditions),
        "CONDITION_COVERAGE",
        "bindings.pairs",
        "every IK condition must have a supported explicit pair binding",
    )
    return Assembly(
        run,
        changes,
        {
            "stage_evidence": "passed",
            "identity_bindings": "passed",
            "pose_conversion": "passed",
            "candidate_policy": "one_explicit_pair_per_condition",
            "source_binding": "job_declared",
            "simulation": "not_run",
            "physical_compatibility": "not_certified",
        },
    )
