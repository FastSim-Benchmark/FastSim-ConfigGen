"""Bounded native compilation and inline Mission admission, without execution."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


class NativeValidationError(ValueError):
    """A native diagnostic or an explicit first-version support boundary."""

    def __init__(self, message: str, *, code: str = "NATIVE_VALIDATION_FAILED", path: str = "$") -> None:
        self.code = code
        self.path = path
        self.message = message
        super().__init__(f"{code} at {path}: {message}")


def _sequential_actions(blueprint: Any) -> tuple[str, ...]:
    if blueprint.inputs or blueprint.outputs or blueprint.subgraphs:
        raise NativeValidationError(
            "inputs, outputs, and subgraphs are outside the sequential first version",
            code="MISSION_SCOPE_UNSUPPORTED",
        )
    if blueprint.joins or blueprint.back_edges or blueprint.has_checkpoints:
        raise NativeValidationError(
            "parallel joins, cycles, and checkpoints are unsupported", code="MISSION_SCOPE_UNSUPPORTED"
        )
    outgoing: dict[str, list[Any]] = {}
    for edge in blueprint.edges:
        outgoing.setdefault(edge.from_node, []).append(edge)
        if edge.from_port != "success" or edge.to_input is not None:
            raise NativeValidationError(
                "only a single success continuation is supported; branches are unsupported",
                code="MISSION_SCOPE_UNSUPPORTED",
                path=f"$.{edge.from_node}.next",
            )
    for node_id, node in blueprint.nodes.items():
        if node.kind not in {"action", "sequence", "success"}:
            raise NativeValidationError(
                f"node kind {node.kind!r} is outside sequential actions",
                code="MISSION_SCOPE_UNSUPPORTED",
                path=f"$.{node_id}.kind",
            )
        if any(key in node.config for key in ("bindings", "ready_after", "stop_when", "after", "feedback")):
            raise NativeValidationError(
                "dynamic bindings and lifecycle dependencies are unsupported",
                code="MISSION_SCOPE_UNSUPPORTED",
                path=f"$.{node_id}",
            )
        if len(outgoing.get(node_id, ())) > 1:
            raise NativeValidationError(
                "parallel success continuations are unsupported",
                code="MISSION_SCOPE_UNSUPPORTED",
                path=f"$.{node_id}.next",
            )

    # Sequence containers are native authoring too. Walk every child and its
    # continuation so an ordinary multi-action template cannot lose later nodes.
    pending = [blueprint.entry]
    visited: set[str] = set()
    actions: list[str] = []
    while pending:
        node_id = pending.pop()
        if node_id in visited:
            raise NativeValidationError(
                "each sequential node must execute exactly once", code="MISSION_SCOPE_UNSUPPORTED"
            )
        visited.add(node_id)
        node = blueprint.nodes[node_id]
        successors = [edge.to_node for edge in outgoing.get(node_id, ())]
        if node.kind == "sequence":
            successors = list(node.config["children"]) + successors
        elif node.kind == "action":
            actions.append(node_id)
        pending.extend(reversed(successors))
    if visited != set(blueprint.nodes) or not actions:
        raise NativeValidationError(
            "the graph must contain reachable sequential actions only", code="MISSION_SCOPE_UNSUPPORTED"
        )
    return tuple(actions)


def _robot_aliases(plan: Any) -> set[str]:
    robots = [
        entity_id for entity_id, entity in plan.entities.items() if entity["kind"] == "robot" and entity["enabled"]
    ]
    if len(robots) != 1:
        raise NativeValidationError(
            "exactly one enabled scene robot is required", code="ROBOT_SCOPE_UNSUPPORTED", path="scenario.scene.robots"
        )
    entity_id = robots[0]
    aliases = {entity_id, entity_id.removeprefix("robots.")}
    for plugin in plan.plugins.values():
        if plugin["component"]["identity"] != "plugin://fastsim/mission":
            continue
        for alias, binding in plugin["bindings"].items():
            if isinstance(binding, str) and binding in aliases:
                aliases.add(alias)
    return aliases


def _package_version(distribution: str) -> str:
    try:
        return version(distribution)
    except PackageNotFoundError as error:
        raise NativeValidationError(
            f"required installed distribution {distribution!r} is missing", code="NATIVE_DEPENDENCY_MISSING"
        ) from error


def _require_inline_poses(action: Mapping[str, Any], *, path: str) -> None:
    # Check every authored source selector without depending on adjacent fields
    # or compiler defaults. Structural decoding still belongs to Mission.
    pending: list[tuple[Any, str]] = [(action, path)]
    while pending:
        value, current_path = pending.pop()
        if isinstance(value, Mapping):
            if "source" in value and value["source"] != "inline":
                raise NativeValidationError(
                    "only inline pose candidates are supported; external pose sources are not read",
                    code="EXTERNAL_POSE_UNSUPPORTED",
                    path=current_path,
                )
            pending.extend((child, f"{current_path}.{key}") for key, child in value.items())
        elif isinstance(value, (list, tuple)):
            pending.extend((child, f"{current_path}[{index}]") for index, child in enumerate(value))


def validate_native(run: dict, *, project_path: Path, base_path: Path) -> dict:
    """Compile a Run and admit every sequential Action's inline pose candidates.

    This reads local compiler inputs. It never starts a simulator or verifies
    authoritative bucket objects, physical feasibility, or runtime solver setup.
    The caller must verify its permitted input files before calling this API.
    """
    try:
        import fastsim
        import fastsim_plugin_mission
        from fastsim.config import ConfigCompileError, load_config_file, load_project
        from fastsim_plugin_mission import blueprint as blueprint_module
        from fastsim_plugin_mission.blueprint import BlueprintCompileError, compile_blueprint
        from fastsim_plugin_mission.blueprint import admission as admission_module
        from fastsim_plugin_mission.blueprint.admission import admit_blueprint
    except ImportError as error:
        raise NativeValidationError(
            "FastSim and Mission public compilation APIs must be installed in the host environment",
            code="NATIVE_DEPENDENCY_MISSING",
        ) from error

    project_path = project_path.resolve()
    base_path = base_path.resolve()
    try:
        project = load_config_file(project_path).data
        if project.get("offline") is not True:
            raise NativeValidationError(
                "native validation requires an explicitly offline project", code="PROJECT_OFFLINE_REQUIRED"
            )
        registries = project.get("registries", [])
        if not isinstance(registries, list) or any(
            not isinstance(entry, dict)
            or "uri" in entry
            or not isinstance(entry.get("path"), str)
            or urlsplit(entry["path"]).scheme
            for entry in registries
        ):
            raise NativeValidationError(
                "native validation accepts local registry paths only", code="PROJECT_REGISTRY_UNSUPPORTED"
            )
        context = load_project(base_path, project_file=project_path, offline_override=True)
        compiled = context.compiler().compile_mapping(run, source="<configgen>", source_base=base_path)
    except ConfigCompileError as error:
        raise NativeValidationError(str(error), code="FASTSIM_COMPILE_FAILED") from error

    plan = compiled.execution_plan
    behavior = plan.scenario.behavior
    if not isinstance(behavior, Mapping) or set(behavior) != {"task"}:
        raise NativeValidationError(
            "Mission behavior must contain exactly task", code="MISSION_BEHAVIOR_INVALID", path="scenario.behavior"
        )
    _require_inline_poses(behavior["task"], path="scenario.behavior.task")
    try:
        blueprint = compile_blueprint(behavior["task"])
        action_nodes = _sequential_actions(blueprint)
        aliases = _robot_aliases(plan)
        for node_id in action_nodes:
            action = blueprint.nodes[node_id].action
            if action is None:
                raise NativeValidationError("compiled Action is missing", path=f"$.{node_id}.action")
            for unit in (action, *action.motion_list):
                if unit.robot not in aliases:
                    raise NativeValidationError(
                        f"robot {unit.robot!r} does not resolve to the single scene robot",
                        code="ROBOT_SCOPE_UNSUPPORTED",
                        path=f"$.{node_id}.action",
                    )
        admitted = admit_blueprint(blueprint, base_path=base_path)
    except BlueprintCompileError as error:
        raise NativeValidationError(error.message, code=f"MISSION_{error.code}", path=error.path) from error
    if {entry.node_id for entry in admitted.entries} != set(action_nodes):
        raise NativeValidationError("native admission did not cover every Action", code="MISSION_ADMISSION_INCOMPLETE")

    resources = []
    manifests = []
    for component in plan.components:
        manifests.append(
            {
                "identity": component.identity,
                "version": component.version,
                "variant": component.variant,
                "uri": component.manifest_source,
                "sha256": component.manifest_sha256,
            }
        )
        for resource in component.resources:
            resources.append(
                {
                    **resource.to_dict(),
                    "uri": resource.requested_uri,
                    "component": component.identity,
                    "component_version": component.version,
                    "variant": component.variant,
                }
            )
    # The public lock projection also includes manifest-declared plugin
    # artifacts, which are separate from a component's ordinary resources.
    for location in compiled.lock_dict()["resource_locations"]:
        if location["name"].startswith("plugin/"):
            resources.append(
                {
                    **location,
                    "uri": location["resolved_uri"],
                    "role": "plugin_artifact",
                    "component_version": location["version"],
                }
            )
    config_paths = [project_path, *(context.root / entry["path"] for entry in registries)]
    try:
        config_dependencies = [
            {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in dict.fromkeys(config_paths)
        ]
    except OSError as error:
        raise NativeValidationError(
            "local config dependency cannot be read", code="CONFIG_DEPENDENCY_UNREADABLE"
        ) from error
    return {
        "status": "passed",
        "checks": {
            "fastsim_compile": "passed",
            "mission_compile": "passed",
            "mission_admission_inline_only": "passed",
            "single_robot_sequential_scope": "passed",
            "resource_closure": "not_checked",
            "oss_integrity": "not_checked",
            "mission_runtime_contracts": "not_checked",
            "native_source_consistency": "not_checked",
            "simulation": "not_run",
        },
        "native_versions": {name: _package_version(name) for name in ("fastsim", "fastsim-plugin-mission")},
        "native_modules": {
            module.__name__: module.__file__
            for module in (fastsim, fastsim_plugin_mission, blueprint_module, admission_module)
        },
        "native_version_note": (
            "Installed distribution versions do not certify that imported modules originate from one source checkout."
        ),
        "fastsim_plan_sha256": plan.digest,
        "mission_blueprint_sha256": blueprint.digest,
        "action_nodes": list(action_nodes),
        "action_count": len(action_nodes),
        "motion_count": sum(len(entry.unit.motion_list) for entry in admitted.entries),
        "resources": resources,
        "entities": plan.to_dict()["entities"],
        "component_manifests": manifests,
        "config_dependencies": config_dependencies,
    }


__all__ = ("NativeValidationError", "validate_native")
