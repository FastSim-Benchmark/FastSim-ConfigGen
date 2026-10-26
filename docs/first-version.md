# First-version guide

[简体中文](first-version.zh-CN.md) | [Repository overview](../README.md)

## What this version produces

The converter replaces explicitly bound poses in an approved complete
`fastsim/2` Run template. It produces one new JSON Run and an adjacent
`fastsim-configgen-report/0` report with status `generated_static`. The template
must already supply the complete task, robot, tools, grippers, solver settings,
attachments, transitions, device effects, runtime policies, and completion rules.
The converter does not create missing behavior or replay LayoutGen IK joints.
The template must use `backend: isaaclab` and explicitly enable
`plugin://fastsim/mission` in its top-level `plugins` mapping.

The supported Mission task is `mission-blueprint/3` with one robot and a fixed
sequential path. Native sequence containers and a success terminal are allowed.
Branches, parallel continuations/joins, cycles, checkpoints, subgraphs, graph
inputs/outputs, and dynamic node bindings/lifecycle dependencies are rejected.
All pose sources in admitted Actions must be inline.

## Invocation and local context

Use the checkout's launcher in the existing workspace environment:

```bash
./configgen job.json --output runs/new-run.json
```

`configgen` runs `conda run -n isaac6` and loads this checkout; installation is not
required. FastSim, Mission, and OpenUSD must already be available in that host.
The new output must be in the input template's directory so relative resource
references preserve their context. Both the output and its `.report.json` sibling
must not exist. Files are created exclusively. On write failure, cleanup is
restricted to files created by this invocation whose inode still matches;
replacement files created by another process are preserved.

Successful stdout is a JSON object naming the Run, report, and output digest.
Conversion rejection is reported on stderr and returns exit code `2`; its
diagnostics are experimental and not stable public error contracts. The command
never starts a simulator or uploads, overwrites, or deletes bucket objects.

## Deployment-local job

[`job.example.json`](../examples/job.example.json) is a syntactically valid shape
example containing placeholders. It cannot run as supplied: none of its objects,
digests, or bindings is evidence of a real asset. Replace all placeholders and
complete the dependency inventory before invoking the converter.

`schema: fastsim-configgen-job/0` identifies an experimental, deployment-local
specification. It does not establish a public cross-repository TaskGen/LayoutGen
protocol. The job has exactly `schema`, `inputs`, `objects`, and `bindings`.
Job-relative paths resolve from the job's directory. The job itself holds local
deployment choices; it is not an input object to be uploaded or a place for keys.

`inputs` requires all four references:

| Field | Content |
| --- | --- |
| `layout_config` | Original LayoutGen configuration, including all stages, object definitions, and source action identities |
| `results` | One complete successful LayoutGen result list, including placement, stage-scoped IK evidence, and compatible world-frame EE pose pairs |
| `template` | Approved complete Run template, with every destination entity, Action, Motion, and named target already present |
| `project` | FastSim project with `offline: true`, `installed_packages: false`, and explicit local registry paths |

For the usual `.fastsim/project.json` location, native registry `path` values
resolve from the project root (`project.parent.parent`), not from `.fastsim`.

JSON, YAML, and TOML configurations use the existing host parsers; result exports
are JSON lists. Job and JSON inputs reject duplicate keys and nonfinite constants,
and each JSON document is limited to 16 MiB. A result list has at most 100,000
records. Paths must resolve to explicit local files. Custom remote resource
resolvers are unsupported in this version.

Each `objects` entry requires `local_path`, `bucket`, `key`, and a 64-digit hex
`sha256`; `version_id` is optional. The SHA is the file-byte digest, not an ETag or
the native compiler's canonical manifest digest. Every local file maps to exactly
one object. Include the four inputs, registry indexes, selected component
manifests, solver/robot configuration, every USD dependency, and textures. A
matching filename never substitutes for a matching digest and authoritative
object identity. Bucket names and keys must be supplied explicitly.

## Bindings

`bindings` requires `expected_stages`, `conventions`, `entities`, and `pairs`.
`robot_start` is optional. Unrecognized binding fields are rejected.

```json
{
  "expected_stages": ["layout-stage-name"],
  "conventions": {"length_unit": "m", "up_axis": "Z", "pose_frame": "sim_world"},
  "entities": [
    {"object_id": "layout-object-id", "stage_name": "layout-stage-name", "group": "objects", "entity": "run-object-id"}
  ],
  "robot_start": {"stage_name": "initial", "entity": "run-robot-id"},
  "pairs": [
    {
      "condition_name": "paired-condition-name",
      "stage_name": "layout-stage-name",
      "pair_index": 0,
      "pick": {"node": "pick-node", "motion": "pick-motion", "source_action_name": "source-pick-action"},
      "place": {"node": "place-node", "motion": "place-motion", "source_action_name": "source-place-action"}
    }
  ]
}
```

Names above are illustrative, not built-in task identifiers. `group` is `objects`
for a LayoutGen `rigid` object or `articulations` for `articulated`. Every placed
object must map once to an existing scene entity, and no destination may be used
twice. Initialization uses only an object's first placement stage; a later
placement cannot silently replace its initial state. The converter preserves
authored articulation/robot initial joints and does not apply offline IK solutions
as initial or executed joint state.

`robot_start`, when present, selects exactly one `robot_base_pose` record with
`stage_name: initial` and `pose_frame: sim_world`. `initial` is LayoutGen's reserved
robot-start label; it is not inferred from the first configured stage name. Without
this binding, the template's robot root pose remains unchanged.

Each `pairs` entry selects exactly one zero-based `pair_index` from one
`pick_and_place_pose_pairs` record. Its condition must have action type
`pick_then_place` or `pick_and_place`. Every configured IK condition needs one such
binding. The pair record must declare `pose_frame: sim_world` and
`pose_semantics: ee_world`. Its object identities and source action identities must
agree with the LayoutGen condition; pick/place `source_action_name` must also agree
with the job bindings. Conditions must have globally unique names because pair
records do not carry a stage identity.

Both phase destinations must already exist in
`scenario.behavior.task.<node>.action.motions`, an ordered array of Motion recipes.
The binding's `motion` selects the entry with that unique `name`; it is not a map
key or numeric array index. Custom Action recipes use this native array form;
legacy Demo dictionary-shaped `motions` are rejected. The selected entry's `target` must
contain exactly one named inline pose in `frame: world`, without additional
`trans` transforms. Only that entry's `position` and `quaternion` are replaced.
No two bindings can overwrite the same target. The converter selects a compatible
pair together, does not independently combine pick and place candidates, and
does not expand a Cartesian product into multiple Runs.

For example, an existing custom Action can expose this destination shape:

```json
{
  "type": "custom",
  "robot": "run-robot-id",
  "ee": "existing-tool-frame",
  "solver_profile": "existing-solver-profile",
  "motions": [
    {
      "name": "pick-motion",
      "kind": "pose",
      "target": {
        "name": "world_to_ee",
        "pose": {
          "source": "inline",
          "frame": "world",
          "data": [{"name": "authored-target", "position": [0, 0, 0], "quaternion": [1, 0, 0, 0]}]
        },
        "trans": []
      }
    }
  ]
}
```

The names and coordinates are placeholders, not an executable Run or a generated
target. Other authored Motion entries remain in their original order.

## Complete stage evidence

`expected_stages` must equal every configured stage name in source order; a
successful prefix is insufficient. Each configured stage object needs exactly
one matching `placement` record. Each configured IK condition needs exactly one
matching `ik_joint_state` record scoped by stage and condition.

These evidence records must explicitly carry `success: true`,
`stage_success: true`, the correct zero-based `stage_idx`, and a nonnegative
integer `retry`. All required placement/IK evidence must come from the same retry.
IK action types must agree with the source configuration. Failure records,
approximate IK evidence, unknown stages, duplicate evidence, extra unmatched
placement/IK evidence, and stages with no provable object or IK evidence are
rejected. Successful exported IK evidence is checked for coverage; the converter
does not rerun IK or certify the exported joint values.

Source association between configuration and results remains **job-declared**.
Hashing both files freezes the supplied bytes; it does not prove LayoutGen
produced them together or validate the robot/tool/model baseline.

## Coordinates, units, and assets

This version accepts metre, Z-up, `sim_world` poses only. Source
`quaternion_wxyz` must be finite and unit length within `1e-3`; it is not silently
normalized. Scene roots are written as `xyz_m` and `quat_xyzw`. Mission targets
retain WXYZ `quaternion` order.

Every bound LayoutGen object must explicitly declare `unit_scale` and `scale`.
The effective source scale is componentwise:

```text
effective_scale = unit_scale * (placement_record.scale if present else object_config.scale)
```

A record scale replaces the configuration scale before unit conversion. For
example, `unit_scale = 0.001` and record scale `3` give effective scale `0.003`;
do not multiply the configuration scale again. Scalars expand to three axes.
Effective values must be positive and already match the template's entity scale
(default `[1, 1, 1]`); the converter does not rescale the template. Y-up conversion
flags are rejected. Prepare the same Z-up asset baseline before LayoutGen and
FastSim; post-layout origin, axis, collision, or unit repair would require explicit
annotation/frame transformation and renewed feasibility evidence.

Each bound object's LayoutGen `usd_path` must resolve to an inventoried file. Its
byte SHA must match the target native entity's single simulation resource with
format `model/vnd.usd`. Relative LayoutGen paths resolve from the layout
configuration directory; `root_dir://` uses its explicit `base.root_dir`.
`report.asset_identity` records these object/entity/digest associations. Equal
USD bytes support this limited identity check; they do not certify the full
robot/tool/solver model baseline or runtime compatibility.

The converter checks the existing template environment reference without changing
it. It chooses the unique latest `scene_usd` record with
`scene_kind: replacement_environment` by `stage_idx`, when available. Otherwise
it requires one canonical `source_unit_scale` or `layoutgen_root_scaled` record.
`layoutgen_final_preview` is never an execution-scene source. A selected record
must be in `sim_world`; its `scene_usd_path` resolves from the results directory.
If no scene records exist, only unit `base.root_scale` is accepted and the source
comes from `layout.base.scene_usd`. A scaled/replaced scene cannot fall back to
the unscaled source.

The native environment must have the same simulation USD byte SHA as that verified
source, identity instance pose (`xyz_m: [0, 0, 0]`, `quat_xyzw: [0, 0, 0, 1]`), and
`scale: [1, 1, 1]`. Canonical scene root scaling is already authored by LayoutGen;
applying it again in the template is rejected. `report.scene_identity` records
the check. When neither the LayoutGen input nor the template has an environment,
this check is `not_applicable`. These checks still do not certify physics or
solver compatibility.

## Verification and its limits

The write path requires these gates, in order:

1. Read the existing local `0600` s3cfg securely; issue signed HTTPS GETs directly
   to the configured JDcloud S3 endpoint, ignoring all proxy settings and rejecting
   redirects. Stream every declared object and compare its actual SHA/byte count
   with the local copy and expected digest. A requested version must match the
   response version ID. No object is downloaded into a replacement file.
2. Check the declared local dependency closure. Supported configuration file
   references and USD composition/asset fields must resolve to inventoried files.
   OpenUSD inspects one layer at a time. External/custom resolvers, UDIM/UVTILE
   patterns, packages, and dependency-bearing formats such as URDF, OBJ/MTL, GLTF,
   XML, DAE, and MDL require preprocessing and are rejected here.
3. Assemble the allowed fields, compile through public FastSim and Mission APIs,
   admit inline pose sources, and require the supported single-robot sequential
   scope. Native resource/configuration selections must match the verified
   inventory; bound source/native USD and canonical scene identities must match. All inventoried
   inputs are hashed again after native checks to reject mid-conversion changes.
   Native `offline` mode only prevents unverified remote discovery;
   it does not enable offline asset execution or bypass gate 1.
4. Exclusively create the Run and report only after all gates pass.

The report records input/job/output digests, modifications, pair selections,
declared source bindings, OSS and local closure evidence, native package versions,
and compiler digests. Inspect each check's scope: native compilation alone does
not validate every Motion runtime contract, solver asset, joint/TCP calibration,
physics capability, collision-free path, carried navigation, or dynamic outcome.
`simulation: not_run` and physical compatibility limitations remain explicit.
`native.native_modules` records actual imported module sources, while
`native.checks.native_source_consistency` remains `not_checked`: installed package
versions do not certify that all imports originate from one matching checkout.

Generated Run/report files are local derived artifacts with
`publication: not_uploaded`. This command does not publish them or claim that
the outputs already have authoritative bucket counterparts. Real integration and
physical acceptance require a separately selected task and authorized deployment
workflow; synthetic tests and placeholders provide no such evidence.
