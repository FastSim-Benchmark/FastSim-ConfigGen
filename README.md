# FastSim-ConfigGen

Bind successful LayoutGen results to an approved complete FastSim Run template.

[简体中文](README.zh-CN.md)

## Status

The first implementation provides an experimental command-line converter. It
selects one compatible pick/place pair per IK condition, fills existing scene
poses and named world-frame Motion targets, and writes one Run plus a verification
report after direct OSS, local dependency, and native static checks pass.

This version has no real dynamic-task acceptance evidence. Static generation does
not certify runtime solver setup, physical model compatibility, trajectories, or
task success. The broader information-completion design remains in
[Information completion](docs/information-completion.md); the supported subset
and exact input requirements are in [First-version guide](docs/first-version.md).

## Run

Use the existing workspace `isaac6` environment. The launcher selects it and loads
this checkout directly; no package installation or new dependencies are needed.
The host must already provide FastSim, Mission, and OpenUSD for USD inspection.

```bash
./configgen --help
./configgen job.json --output runs/new-run.json
```

The output must be a new `.json` file beside the template named in the job. The
adjacent `new-run.report.json` must also be new. The command does not start a
simulator or upload objects. It returns `generated_static` on success and exits
with status `2` for rejected conversion inputs.

[`examples/job.example.json`](examples/job.example.json) shows the experimental
`fastsim-configgen-job/0` deployment-local job shape. Every value identifying an
input, bucket object, digest, or binding is a placeholder: the example is
**not directly runnable** and contains no verified assets. Copy it to a local job
and replace it with authoritative inputs and their complete dependency inventory.
This local specification is not a stable TaskGen/LayoutGen public protocol.

## Inputs and checks

The job explicitly supplies four files: `layout_config`, `results`, `template`,
and `project`. Its `objects` inventory maps all four files and every referenced
configuration, manifest, registry, USD layer, and texture to a complete local copy
and an explicit OSS bucket/key, byte SHA-256, and optional version ID. The job
itself is deployment-local. Credentials remain in the workstation's existing
`0600` s3cfg file and never belong in the job or output.

The converter reads every declared bucket object directly with signed HTTPS GETs,
ignores proxies, rejects redirects, and compares actual bytes with the manifest
digest and local copy. It then checks supported local references, assembles the
Run, invokes public FastSim/Mission static compilation and inline-pose admission,
and reconciles native resources with the verified inventory before writing.
The native project must use `offline: true`, `installed_packages: false`, and
explicit local registries. `offline` constrains native resolution; it does not
skip the preceding direct OSS checks.

## Scope and ownership

This version targets `backend: isaaclab` and requires an explicitly enabled
`plugin://fastsim/mission` in the template's top-level `plugins`. It requires one
robot, a sequential Mission Blueprint `/3`, explicit
bindings for every placed object and every paired IK condition, prepared Z-up
assets, and matching effective scales. It preserves the complete template's
behavior, gripper commands, attachments, solver settings, and completion policy.
It does not infer missing actions or turn exported IK joints into playback.
Branches, parallel graphs, checkpoints, external pose sources, arbitrary target
transforms (including nonzero `world_offset_m`), and automatic asset repair are outside the first version.
Bound custom Motion recipes use ordered arrays with unique `name` values; binding
`motion` selects a name, not a dictionary key. Bound LayoutGen `usd_path` files
must have the same byte digest as the native entity's single simulation USD.
The template environment must already reference LayoutGen's final replacement or
canonical scene USD at identity pose and unit instance scale; preview scenes and
double application of scene root scale are rejected.

| Owner | Responsibility |
| --- | --- |
| TaskGen / task author / approved template | Full task behavior and execution policy |
| Asset and robot catalogs | Asset identity, units, physics, annotations, tools, and models |
| LayoutGen | Sampled layouts, compatible candidates, and its actual feasibility evidence |
| ConfigGen | Explicit joins, limited pose replacement, resource integrity, and native static checks |
| FastSim / Mission / backend | Native execution lifecycle, planning/control, physical observations, and task evaluation |

LayoutGen source association is declared by the job, without a producer-attested
result identity. Missing or conflicting evidence is rejected. ConfigGen consumes
public interfaces and does not modify protected lower-level repositories.

## Development

```bash
conda run -n isaac6 python -m pytest
conda run -n isaac6 ruff check src tests
conda run -n isaac6 python -m mypy
```

Tests use synthetic inputs and mock OSS responses. They do not establish real
bucket access or dynamic task success. Keep local jobs, credentials, generated
Runs/reports, caches, and asset payloads out of version control. Generated output
is local and unpublished; creating it does not establish OSS synchronization.


Project code is licensed under the MIT License. Third party content and dependencies remain subject to their own licenses.
