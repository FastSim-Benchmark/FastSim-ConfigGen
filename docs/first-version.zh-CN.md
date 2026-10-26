# 首版使用说明

[English](first-version.md) | [仓库说明](../README.zh-CN.md)

## 首版生成什么

转换器只回填经审定的完整 `fastsim/2` Run 模板中显式绑定的位姿，生成一份新的 JSON
Run 和相邻的 `fastsim-configgen-report/0` 报告，状态为 `generated_static`。模板须已
提供完整任务、机器人、工具、夹爪、solver 设置、附着、过渡动作、设备效果、运行政策
和完成规则。转换器不创建缺失行为，也不播放 LayoutGen IK 关节结果。
模板必须使用 `backend: isaaclab`，并在顶层 `plugins` 映射中显式启用
`plugin://fastsim/mission`。

支持的任务为单机器人、固定顺序路径的 `mission-blueprint/3`。允许原生 sequence 容器
和 success 终点。分支、并发 continuation/join、循环、checkpoint、子图、图输入输出、
动态节点绑定和生命周期依赖会被拒绝。准入的全部 Action 只能使用 inline pose 来源。

## 启动与本地上下文

在已有工作区环境中使用仓库启动脚本：

```bash
./configgen job.json --output runs/new-run.json
```

`configgen` 通过 `conda run -n isaac6` 加载当前源码，无需安装。宿主须已提供 FastSim、
Mission 和 OpenUSD。新输出必须与输入模板处于同一目录，以保留相对资源引用上下文。
输出及同名 `.report.json` 必须都不存在。文件以独占方式创建；写入失败时只清理本次
创建且 inode 仍然匹配的文件，保留其他进程替换写入的文件。

成功时 stdout 给出 Run、报告及输出摘要的 JSON。转换拒绝信息写入 stderr，并以状态码
`2` 退出；诊断为实验性约定，不是稳定公共错误契约。命令不启动仿真器，也不上传、
覆盖或删除桶对象。

## 部署本地 job

[`job.example.json`](../examples/job.example.json) 是语法有效的占位结构示例，不能直接
执行：其中的对象、摘要和绑定不构成任何真实资产证据。运行前须替换全部占位值，并
补全依赖清单。

`schema: fastsim-configgen-job/0` 表示实验性的部署本地约定，不确立跨仓库公开的
TaskGen/LayoutGen 协议。job 仅包含 `schema`、`inputs`、`objects`、`bindings`。
相对路径以 job 所在目录为基准。job 保存本地部署选择，本身不是待上传输入对象，也不
应保存任何密钥。

`inputs` 必须给出四项引用：

| 字段 | 内容 |
| --- | --- |
| `layout_config` | 原始 LayoutGen 配置，包含全部阶段、对象定义和源动作身份 |
| `results` | 一份完整成功的 LayoutGen 结果列表，包含 placement、按 stage 归属的 IK 证据和相容的世界坐标 EE 位姿对 |
| `template` | 经审定的完整 Run 模板，全部目标实体、Action、Motion 和具名目标均已存在 |
| `project` | 使用 `offline: true`、`installed_packages: false` 和显式本地注册表路径的 FastSim project |

在常规 `.fastsim/project.json` 位置下，原生注册表 `path` 相对 project root
（`project.parent.parent`）解析，不相对 `.fastsim` 目录解析。

JSON、YAML、TOML 配置复用宿主已有解析器；结果导出为 JSON 列表。job 和 JSON 输入
拒绝重复键及非有限常量，每份 JSON 文档最多 16 MiB，结果列表最多 100,000 条记录。
路径须指向明确的本地文件；首版不支持自定义远端资源解析器。

每个 `objects` 条目必须包含 `local_path`、`bucket`、`key` 和 64 位十六进制 `sha256`，
`version_id` 可选。SHA 是文件字节摘要，不是 ETag 或原生编译器的规范化清单摘要。
每个本地文件只能映射一个对象。必须列入四个输入、注册表索引、已选组件清单、
solver/robot 配置、全部 USD 依赖和纹理。文件同名不能代替摘要和权威对象身份一致。
桶名和 key 必须显式提供。

## 绑定

`bindings` 必须包含 `expected_stages`、`conventions`、`entities`、`pairs`，
`robot_start` 可选。未知绑定字段会被拒绝。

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

以上名称只是示意，不是内置任务身份。LayoutGen `rigid` 对象对应 `group: objects`，
`articulated` 对应 `articulations`。每个已摆放对象必须绑定到一个既有场景实体，目标
不能重复使用。初始化只使用该对象第一次 placement 所属的阶段，不能用后续放置覆盖
初态。机构和机器人的初始关节沿用模板，不把离线 IK 解当作初态或已执行状态。

`robot_start` 存在时，必须恰好匹配一条 `stage_name: initial`、
`pose_frame: sim_world` 的 `robot_base_pose` 记录。`initial` 是 LayoutGen 保留的
机器人起点标签，不能由配置的首阶段名称推断。不提供此绑定时，保留模板机器人根位姿。

每项 `pairs` 使用从零开始的 `pair_index`，从一条 `pick_and_place_pose_pairs` 记录中
选择一对候选。条件的 action type 必须为 `pick_then_place` 或 `pick_and_place`。
全部配置的 IK 条件都须有这样的绑定。配对记录必须声明 `pose_frame: sim_world`、
`pose_semantics: ee_world`，其对象身份和源动作身份须与 LayoutGen 条件一致；pick/place
的 `source_action_name` 还须与 job 绑定一致。由于配对记录没有 stage 身份，条件名称
必须在全部阶段中唯一。

两阶段的目标都须预先存在于 `scenario.behavior.task.<node>.action.motions` 的有序
Motion recipe 数组中。绑定的 `motion` 按唯一 `name` 选择条目，不是 map key 或数组
下标。custom Action recipe 使用这种原生数组形式，旧 Demo 的字典型 `motions` 会被
拒绝。已选条目的 `target` 只含一个具名 inline pose、`frame: world`，没有额外
`trans` 变换。只替换该条目的 `position` 和
`quaternion`；两项绑定不能覆盖同一个目标。转换器整体选择一对相容候选，不独立混搭
抓取和放置候选，也不展开笛卡尔积生成多份 Run。

例如，已有 custom Action 可提供以下目标形态：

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

名称和坐标仅为占位，不是可执行 Run 或生成目标。其他已有 Motion 条目保留原顺序。

## 完整阶段证据

`expected_stages` 必须按源顺序列出全部配置阶段；仅有成功前缀不能通过。每个阶段的
配置对象须恰好有一条匹配的 `placement` 记录；每个 IK 条件须恰好有一条按 stage 和
condition 匹配的 `ik_joint_state` 记录。

这些证据记录须显式包含 `success: true`、`stage_success: true`、正确的零基
`stage_idx` 及非负整数 `retry`，全部必需 placement/IK 证据须来自同一次 retry。
IK action type 须与源配置一致。失败记录、近似 IK、未知阶段、重复证据、没有对应配置
的额外 placement/IK，以及没有对象或 IK 完成证据的阶段均会被拒绝。转换器检查导出
成功 IK 证据的覆盖关系，不重新求解 IK，也不认证导出的关节数值。

配置与结果的来源关联仍为 **job 声明**。核验两份文件的摘要只能冻结所提供的字节，
不能证明它们由同一次 LayoutGen 运行配套产生，也不能验证机器人、工具和模型基线。

## 坐标、单位与资产

首版只接受米制、Z-up、`sim_world` 位姿。源 `quaternion_wxyz` 必须有限，单位长度误差
不超过 `1e-3`，不会静默归一化。场景根写为 `xyz_m` 和 `quat_xyzw`；Mission 目标的
`quaternion` 保留 WXYZ 顺序。

每个绑定的 LayoutGen 对象都须显式声明 `unit_scale` 和 `scale`，源有效缩放按轴计算：

```text
effective_scale = unit_scale * (placement_record.scale if present else object_config.scale)
```

记录中的 scale 会在单位转换前替换配置 scale。例如 `unit_scale = 0.001`、记录 scale
为 `3` 时，有效缩放为 `0.003`，不得再次乘以配置 scale。标量会展开为三个轴。有效值
必须为正，且已与模板实体 scale（缺省 `[1, 1, 1]`）一致；转换器不会重设模板缩放。
Y-up 转换标志会被拒绝。LayoutGen 与 FastSim 必须预先使用相同的 Z-up 资产基线；
布局后修复原点、轴向、碰撞或单位，需要显式转换标注/frame 并重新取得可行性证据。

每个绑定对象的 LayoutGen `usd_path` 必须解析到清单中的文件，其字节 SHA 须与目标
原生实体唯一的 simulation 资源一致，格式须为 `model/vnd.usd`。LayoutGen 相对路径
以配置所在目录为基准；`root_dir://` 使用显式 `base.root_dir`。`report.asset_identity`
记录对象/实体/摘要关联。USD 字节相同只证明这层身份检查，不认证完整机器人/工具/solver
模型基线或运行时兼容性。

转换器只检查模板已有的环境引用，不修改它。有 `scene_kind: replacement_environment`
的 `scene_usd` 记录时，按 `stage_idx` 选择最后阶段的唯一记录；否则要求唯一的
canonical `source_unit_scale` 或 `layoutgen_root_scaled` 记录。
`layoutgen_final_preview` 不会作为执行场景来源。已选记录须在 `sim_world`，其中
`scene_usd_path` 相对结果目录解析。没有 scene 记录时，只接受单位 `base.root_scale`，
并使用 `layout.base.scene_usd`。缩放或替换后的场景不能回退到未缩放源文件。

原生环境的 simulation USD 字节 SHA 须与该已核验来源一致，并使用恒等实例位姿
（`xyz_m: [0, 0, 0]`、`quat_xyzw: [0, 0, 0, 1]`）和 `scale: [1, 1, 1]`。
canonical 场景 root scaling 已由 LayoutGen 写入，模板再次应用会被拒绝。
`report.scene_identity` 记录该检查；LayoutGen 输入和模板都没有环境时，该检查为
`not_applicable`。这些检查仍不认证物理或 solver 兼容性。

## 核验顺序与限制

写出前依次通过以下门禁：

1. 安全读取已有 `0600` s3cfg，以签名 HTTPS GET 直连配置的京东云 S3 endpoint，忽略
   全部代理并拒绝重定向。流式读取每个声明对象，将实际 SHA/字节数与本地副本及预期
   摘要比较；指定版本时响应版本也须一致。不下载为替代本地文件。
2. 检查声明的本地依赖闭包。受支持的配置文件引用及 USD composition/asset 字段必须
   指向清单中的文件，OpenUSD 逐层检查。外部/自定义解析器、UDIM/UVTILE 模式、包及
   带依赖的 URDF、OBJ/MTL、GLTF、XML、DAE、MDL 等格式须先预处理，首版拒绝直接接入。
3. 组装允许字段，经公开 FastSim/Mission 接口编译及 inline pose 准入，要求单机器人
   顺序范围成立，并将原生资源/配置选择与已核验清单匹配；绑定的源/原生 USD 和 canonical
   场景身份须一致。
   原生检查后再次计算全部清单输入摘要，拒绝转换途中内容变化。原生 `offline` 仅阻止未核验
   的远端发现，不允许离线资产执行，也不跳过第 1 步。
4. 全部门禁通过后才独占创建 Run 和报告。

报告记录输入/job/输出摘要、修改、候选选择、声明的来源绑定、OSS 和本地闭包证据、
原生包版本及编译器摘要。必须逐项查看检查范围：原生编译本身不验证全部 Motion 运行时
契约、solver 资产、关节/TCP 标定、物理能力、无碰撞路径、携物导航或动态结果。
`simulation: not_run` 与物理兼容性限制会明确保留。
`native.native_modules` 记录实际导入模块来源；
`native.checks.native_source_consistency` 保持 `not_checked`，安装包版本不能证明全部
导入来自同一份匹配的源码 checkout。

生成的 Run/报告是 `publication: not_uploaded` 的本地派生产物。命令不发布它们，也
不宣称输出已具有桶端权威对应对象。真实集成和物理验收须另行选定任务并按授权部署流程
执行；synthetic 测试与占位示例不提供这类证据。
