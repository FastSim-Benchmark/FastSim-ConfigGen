# Information completion

[简体中文](information-completion.zh-CN.md)

## Objective and scope

ConfigGen combines LayoutGen results with authoritative task, asset, robot, and
execution-template information to produce one or more complete FastSim Runs.
Each accepted output must require no manual completion of task or execution
information.

Completion includes inheriting existing facts, joining sources, binding generated
results, and assembling explicitly specified execution steps. It does not infer
task intent from a layout or ask users to re-enter information already available
from authoritative sources.

This document preserves the full information inventory and ownership agreement.
The first implementation covers the bounded subset described below and in the
[first-version guide](first-version.md). Its experimental deployment-local
`fastsim-configgen-job/0` specification is not a public TaskGen/LayoutGen input
schema. Producer handoff, broader coverage, and release compatibility still need
design and acceptance work; the full requirements here are not all implemented.

A complete Run may retain native GoalSets, live grasp-relation queries,
`hold_current`, state capture, and runtime planning. These are not missing input
when their sources, resources, constraints, and policies are declared. Offline
IK joints are neither observed execution state nor necessarily a trajectory to
play back.

## First implementation and remaining gaps

| Area | First version | Still outside its evidence or support |
| --- | --- | --- |
| Task and output | Preserve one approved complete Run template and generate one Run from explicit pair selections | Creating missing behavior, multiple-output expansion, and automatic task synthesis |
| Identity | Explicit object/entity and condition/Action/Motion bindings; source names and bound source/native USD digests checked; canonical/replacement scene identity required | Producer-attested result-to-input identity and certified model/tool/solver equivalence |
| LayoutGen completeness | Require all configured stages and placement/IK completion evidence from one retry | Re-running geometry/IK, proving exported joints or full trajectories |
| Poses and scale | Metre/Z-up/sim_world, first-placement initialization, compatible EE world pairs, matching effective scale | Arbitrary frames/transforms, automatic rescaling, Y-up conversion, asset repair |
| Resources | Direct signed OSS byte verification and supported local configuration/USD dependency closure; native inventory reconciliation | Remote/custom resolvers, tiled/package assets, and unprepared dependency-bearing formats |
| Native checks | Public Run/Blueprint compilation, inline pose admission, one robot and sequential scope; CLI requires Isaac Lab and explicit Mission enablement | Branches, concurrency, checkpoints, external poses, Motion runtime contracts, and physics compatibility |
| Traceability | Job/input/output digests, changes, selections, OSS/closure evidence, native versions and compiler digests | Claiming producer attestation, source/install equivalence, or physical acceptance from those digests |
| Acceptance | Synthetic regression and native static fixtures | Real bucket-backed integration and dynamic task acceptance |

The original behavior and execution policy must be complete in the template.
The converter does not infer missing gripper, attachment, device, navigation, or
completion behavior. Its `generated_static` report is scoped evidence, not a
claim that every requirement in the following design has been certified.

## Input sources that must survive

| Source | Information to retain |
| --- | --- |
| Original task or approved complete Run template | Full behavior, target objects, ordering, required branches and device effects, including steps LayoutGen never checks |
| LayoutGen input and successful results | Asset/robot/constraint baseline, successful stages, entity/action provenance, poses, compatible grasp/place pairs, and actual validation coverage |
| Asset, robot, and annotation catalogs | Component identity, exact versions, digests, dependencies, units, model/tool semantics, grasp and contact annotations |
| FastSim Project/Registry and execution template | URI context, component defaults, Run overrides, backend/plugins, solvers, and execution policies |

When a complete Run exists, inherit facts from its public resolved representation
instead of maintaining parallel configuration. Otherwise, the original task and
execution template must jointly supply all required semantics; LayoutGen output
cannot do that alone. A template is an information source, not permission for
ConfigGen to invent its execution behavior.

## Complete information for the capabilities actually used

Rows apply when a task uses that capability. Not every task needs fluids,
navigation, or attachment.

| Information | Authority | What ConfigGen completes or joins | If unresolved |
| --- | --- | --- | --- |
| Full task behavior | Task author / TaskGen / approved template | Preserve actions, dependencies, branches, and completion semantics; associate existing nodes and assemble supported task graphs | Do not infer tasks from stage names; reject missing behavior or unsupported graph semantics |
| Entity and action identity mapping | Original task and LayoutGen provenance | Explicitly join entities, nodes, stages, conditions, and grasp/place pairs; check object lifecycles | Require disambiguation for duplicate identities, missing mappings, or cross-stage conflicts; never guess by list order |
| Scene and asset closure | Catalogs, manifests, and Registry | Preserve component identity, version, resource digests, and dependencies, including USD layers, meshes, materials, textures, and configurations | Stop on missing objects/versions/local copies or digest mismatches; do not substitute same-named assets |
| Initial layout and articulation state | Successful LayoutGen layouts, asset defaults, allowed template overrides | Bind object/robot root poses, scales, and declared initial states; check support/relative-relation evidence | Do not treat final placements or IK terminal joints as initial state; never silently override conflicting sources |
| Robot and tool identity | Robot components, models, and tool calibration | Associate scene and Mission robots, full models, EE/links, joint units, and control grants | Do not infer a hand from a shared EE name; reject unknown joints/tools or incompatible control coverage |
| Solver and motion constraints | Robot/solver assets and execution template | Inherit solver, numeric motion limits, lock/free policy, interpolation and contact settings; check consistency with LayoutGen's validation baseline | Do not blindly overlay lock policies or relax constraints; unexplained differences invalidate reused feasibility claims |
| Grasp and gripper | Calibration/annotations, LayoutGen candidates, task template | Bind object, grasp frame, EE, gripper open/close joint targets, and selected candidates or candidate policy | Do not derive grasps from object roots or guess gripper values; reject missing calibration/identity |
| Place and grasp relation | Template target semantics, LayoutGen candidates, live Mission queries | Distinguish object goals from EE goals; express object-to-tool transforms, release goals, and required runtime queries | Do not use object goals directly as EE goals; reject unrepresentable grasp relations |
| Physical grasp and planning payload | Task/experiment template chooses mode; robot/solver assets declare payload capabilities | Assemble explicit physical attachment, planning payload, attach/detach timing, object, and link | Do not equate closed fingers with stable grasp, silently weld objects, or replace physical grasp with planning attachment |
| Lift, withdrawal, stow, and navigation entry | Template specifies required process/constraints; LayoutGen or another authoritative generator supplies candidates/evidence | Use existing move/joint/retreat or explicit withdrawal semantics at the correct action boundary | Do not hardcode lift distances, retreat axes, or stow poses; reject missing required transitions |
| Navigation and carried-object constraints | Task station semantics, LayoutGen stations, base description, execution template | Bind world goals, heading/regions, free base axes, carried state, posture constraints, and navigation solver | Do not assign world XY directly to physical base joints or omit payload collision/mapping |
| Buttons, doors, and devices | Device annotations/observable state and task template | Bind operated link/joint, contact direction, joint goals or explicit device commands, trigger and completion conditions | Do not infer physical effects from names or use arbitrary waits as completion evidence |
| Fluids and other task effects | Scene/asset declarations and task template | Reference supported emitters, sources, amount/rate/time/particle budgets, and phase ordering | Do not infer outlets from cup poses or treat emitted volume as received volume; reject missing required sources/budgets |
| Evaluation and task completion | Benchmark specification / task author / approved evaluation template | Bind supported observations, metrics, thresholds, deadlines, and scoring; distinguish task completion from action completion | Do not force scoring on an execution-only Run; report unsupported/missing evidence when evaluation is required and never claim task success |
| Runtime and resource context | FastSim Project/Registry, template, selected plugins/backend | Inherit runtime, cadence, seed, timeout, recording/output policies, and configuration dependencies | Accept documented native defaults; reject missing capabilities/resources instead of changing the experiment |
| Provenance and reproducibility | All upstream artifacts; ConfigGen records joins | Record input/template digests, component/package versions, LayoutGen seed/candidates, outputs, and modification mappings | Same filenames do not establish versions; never claim reproduction or validation without evidence |

## Sources and conflicts

1. Catalogs/components own asset and robot facts. Task authors own task and
   experiment policies. LayoutGen supplies evidence only for layouts and
   candidates it actually generated and checked.
2. Resolve defaults and overrides through FastSim's public compiler. Documented
   defaults are valid; optional fields are not automatically missing. Do not add
   new defaults that change physical semantics.
3. Every generated binding must trace to entities, task nodes, input records,
   and versions. Pass identities explicitly instead of relying on directory
   scans, equal names, array order, or dedicated type-1e node names.
4. Do not carry feasibility claims across unexplained model, tool, scale,
   frame, solver, or constraint differences between LayoutGen and execution.
   Explain differences and report required revalidation.
5. Diagnostics identify the task/entity/node, missing or conflicting location,
   authoritative provider, and required correction. First-version diagnostic
   codes are experimental, not a stable public error contract.

## Execution policies and runtime facts

Versioned templates or presets may supply policies, with explicit semantics
once selected. ConfigGen does not choose physical-contact versus welded grasp,
contact allowances, failure retry/recovery, relaxed completion conditions, or
whether an expert plugin or another control producer drives the robot.

Actual joints, object/link poses, physical attachment, current collision world,
live lock values, selected GoalSet candidates, and trajectories come from
FastSim public services/captures and Mission runtime. ConfigGen checks their
declarations, resources, and capability dependencies, without presenting offline
predictions as observations.

The broader design can expand compatible alternatives into several Runs or retain
an explicitly permitted native candidate policy. The first version selects one
explicit compatible pair per condition and writes one Run, leaving unrelated
template behavior intact. Broader output policies still need implementation.
Never blindly take the Cartesian product of incompatible grasp/place,
joint-state, or branch results.

## Coffee-delivery example

Even when LayoutGen provides initial cup placement, coffee-machine and desk
goals, and successful grasp/place pairs, task and execution sources still supply:

- Robot, tool, gripper open/close values, compatible solvers and constraints.
- Post-grasp lift/withdrawal, navigation-entry posture, stations, and cup-holding
  constraints.
- Physical grasp and planning-payload establishment/removal, including timing.
- Exact button identity/effect, dispensing operations, and observable completion.
- Final release/withdrawal and the task's required completion criteria.

Inherit information already present in a complete template. Return missing facts
to their owners; neither cup pose nor grasp/place IK determines them. Report a
capability gap when current public interfaces cannot express a required effect.

## Acceptance of a complete output

1. Accept successful, consistently sourced LayoutGen results only. Unvalidated
   candidates, failed stages, and results without provenance cannot enter an
   accepted output. State evidence limited to geometry or particular actions.
2. Pass native FastSim Run compilation, Mission Blueprint compilation, and
   applicable external pose-source admission. Blueprint compilation alone does
   not verify resources, models, or execution.
3. Check entity, node, robot, solver, EE, frame, joint, grasp-relation, and goal
   references. Record checks separately; do not claim a compiler checked facts
   outside its scope.
4. Apply defined conversions for scene XYZW, Mission WXYZ, metres/radians,
   root/link transforms, and scale. Avoid legacy rigid-unit defaults or double
   root scaling that change asset meaning.
5. Resolve all configuration/asset dependencies and record logical references,
   exact versions/digests, local mappings, and authoritative bucket objects.
   Runs may reference components/resources; assets need not be embedded in YAML.
6. Before asset-dependent work, directly verify bucket objects, versions,
   digests, and complete local copies under the workspace protocol. Stop on
   access failures or mismatches; do not hide problems with proxies, local
   substitutes, or unverified caches.
7. Record output policy, candidate bindings, input digests, decisions,
   modifications, and checks that actually ran. Incomplete artifacts may be
   retained as diagnostics but never delivered as successful configurations.
8. Record completeness, geometry, IK, carried-object paths, navigation, and
   dynamic-task acceptance separately. Completeness neither proves simulation
   or task success nor requires precomputed dynamic trajectories.

Uploading/publishing configurations or assets is outside static-generation
permission. Artifacts without corresponding authoritative bucket objects cannot
be reported as synchronized project assets. Deployment-specific paths remain
local; credentials, caches, and machine configuration must not be committed.

## Remaining design and acceptance decisions

| Decision | Suggested starting point |
| --- | --- |
| First complete task and execution template | Select a current sequential task and explicit version; do not inherit type-1e/G2 hardcoding from the old batch entry point |
| Provider of execution information without a complete Run | TaskGen/task author plus approved templates; do not add cross-repository public schemas before defining the handoff |
| Allowed modifications and candidate policy | First version limits changes to bound scene/world target poses and selects one pair per condition; design broader policies separately |
| Task-graph coverage | First version accepts one robot and sequential tasks; define branches, concurrency, recovery, and multiple robots before extending support |
| Validation beyond completeness | Report actual evidence by category; task requirements determine additional path, navigation, or native-physics acceptance |
| Packages, public APIs, and source baseline | Freeze versions/commits and relevant uncommitted changes; verify installed/source consistency before proposing production dependencies |
| Output storage and publication | Define local delivery and resource closure first; bucket publication follows separate authorization and consistency requirements |

These are remaining implementation-scope, real acceptance, and producer-handoff
decisions, not permission to leave unresolved fields in accepted outputs.

## Public capabilities and current references

These references inform the design, not a verified release-compatibility claim.
An integration baseline must also account for local uncommitted changes. Use
public interfaces, without copying internals or adding runtime monkey patches.

- [FastSim configuration API](https://github.com/FastSim-Benchmark/FastSim/blob/main/src/fastsim/config/__init__.py):
  `load_project(...).compiler().compile_file(...)` resolves effective input through
  the same Project/Registry context; first-version assembly uses public
  `compile_mapping(..., source_base=template_directory)`.
- [Mission Blueprint public API](https://github.com/FastSim-Benchmark/FastSim-Plugins/blob/main/packages/fastsim-plugin-mission/src/fastsim_plugin_mission/blueprint/__init__.py):
  reuse graph compilation; it performs no I/O and proves neither resource loading
  nor simulation success.
- [Mission external-source admission](https://github.com/FastSim-Benchmark/FastSim-Plugins/blob/main/packages/fastsim-plugin-mission/src/fastsim_plugin_mission/blueprint/admission.py):
  `admit_blueprint` handles external pose sources using an explicit `base_path`
  and resource-loading context. Verify the precise public entry point and version
  in the implementation baseline; do not resolve sources against process CWD.
  The first version restricts this admission to inline pose sources.
- [Mission Action semantics](https://github.com/FastSim-Benchmark/FastSim-Plugins/blob/main/packages/fastsim-plugin-mission/docs/reference/actions.md):
  pick adds no automatic lift, place adds no automatic withdrawal, and physical
  attachment and planning payload are separate; prefer existing public Actions
  and withdrawal capabilities.
- [Mission configuration](https://github.com/FastSim-Benchmark/FastSim-Plugins/blob/main/packages/fastsim-plugin-mission/docs/reference/configuration.md):
  ownership of full robot models, solvers, runtime capture, and device operations.
- [TaskGen ownership](https://github.com/FastSim-Benchmark/FastSim-TaskGen/blob/main/README.md):
  task definition and asset/annotation selection; its service and exporter are
  currently unimplemented.
- [LayoutGen generic entry point](https://github.com/FastSim-Benchmark/layoutgen/blob/main/run.py)
  and [dedicated batch entry point](https://github.com/FastSim-Benchmark/layoutgen/blob/main/layoutgen/fastsim_batch.py):
  generic results still need task/execution bindings; dedicated type-1e conversion
  is not a generic capability, and implementation reuse needs separate review.

Development checks use synthetic fixtures and mock OSS responses, including
native static compilation fixtures. No real asset-backed bucket verification or
dynamic task acceptance is established by this implementation. No dependency
installation or bucket publication is required by the launcher.
