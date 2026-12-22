# FastSim-ConfigGen

将成功的 LayoutGen 结果绑定到经审定的完整 FastSim Run 模板。

[English](README.md)

## 当前状态

首版已实现实验性命令行转换器。它为每个 IK 条件选择一对相容抓放候选，回填既有场景
位姿和具名 world-frame Motion 目标，在直连 OSS、本地依赖及原生静态检查通过后生成
一份 Run 和验证报告。

当前没有真实动态任务验收证据。静态生成不认证运行时求解器配置、物理模型兼容性、
运动轨迹或任务成功。完整信息补齐目标保留在
[需要补充的信息](docs/information-completion.zh-CN.md)；首版支持范围和准确输入要求见
[首版使用说明](docs/first-version.zh-CN.md)。

## 运行

使用工作区已有的 `isaac6` 环境。启动脚本会选择该环境并直接加载当前源码，无需安装
本包或新增依赖。宿主环境须已提供 FastSim、Mission，以及检查 USD 时需要的 OpenUSD。

```bash
./configgen --help
./configgen job.json --output runs/new-run.json
```

输出必须是 job 中模板同目录下新的 `.json` 文件，相邻的 `new-run.report.json` 也必须
不存在。命令不启动仿真器、不上传对象。成功返回 `generated_static`；转换输入被拒绝时
以状态码 `2` 退出。

[`examples/job.example.json`](examples/job.example.json) 展示实验性的部署本地
`fastsim-configgen-job/0` 结构。输入、桶对象、摘要和绑定身份均为占位值，示例
**不可直接运行**，也不包含已核验资产。复制为本地 job 后，须替换成权威输入及其完整
依赖清单。这份本地约定不是稳定的 TaskGen/LayoutGen 公共协议。

## 输入与检查

job 显式给出 `layout_config`、`results`、`template`、`project` 四个文件。`objects`
清单将这四个文件及所引用的配置、组件清单、注册表、USD 子层和纹理，逐项映射到完整
本地副本、明确的 OSS 桶名/key、文件字节 SHA-256 和可选对象版本。job 本身是部署本地
描述。凭据保留在开发机已有的 `0600` s3cfg 文件中，不进入 job 或输出。

转换器对每个声明的桶对象发起直连签名 HTTPS GET，忽略代理、拒绝重定向，并将实际
字节与清单摘要和本地副本比较。随后检查受支持的本地引用、组装 Run，通过公开
FastSim/Mission 接口静态编译及 inline pose 准入，将原生资源与已核验清单对应后再写出。
原生 project 必须使用 `offline: true`、`installed_packages: false` 及显式本地注册表。
其中 `offline` 只约束原生解析，不会跳过前面的直连 OSS 检查。

## 范围与职责

首版只面向 `backend: isaaclab`，模板顶层 `plugins` 须显式启用
`plugin://fastsim/mission`。要求单机器人、顺序 Mission Blueprint `/3`、全部摆放对象和配对 IK 条件的显式
绑定、预先准备好的 Z-up 资产，以及一致的有效缩放。完整模板中的行为、夹爪命令、
附着、solver 设置和完成政策沿用原定义，不猜补动作，也不把导出的 IK 关节转成播放。
分支、并发图、checkpoint、外部 pose 来源、任意目标变换（包括非零 `world_offset_m`）及自动资产修复不属于首版。
绑定的 custom Motion recipe 必须是 `name` 唯一的有序数组；`motion` 按名称匹配，不是
字典 key。绑定的 LayoutGen `usd_path` 字节摘要须与原生实体唯一的 simulation USD 一致。
模板环境须已引用 LayoutGen 最后替换的或 canonical 场景 USD，并使用恒等实例位姿和
单位缩放；preview 场景及场景 root scale 重复应用会被拒绝。

| 所有者 | 职责 |
| --- | --- |
| TaskGen / 任务作者 / 审定模板 | 完整任务行为和执行政策 |
| 资产与机器人目录 | 资产身份、单位、物理、标注、工具与模型 |
| LayoutGen | 布局采样、相容候选及其实际产生的可行性证据 |
| ConfigGen | 显式关联、有界位姿回填、资源完整性及原生静态检查 |
| FastSim / Mission / 后端 | 原生执行生命周期、规划控制、物理观测和任务评测 |

LayoutGen 的来源关联由 job 声明，没有生产者签证的结果身份。信息缺失或冲突会拒绝。
ConfigGen 使用公开接口，不修改受保护底层仓库。

## 开发

```bash
conda run -n isaac6 python -m pytest
conda run -n isaac6 ruff check src tests
conda run -n isaac6 python -m mypy
```

测试使用 synthetic 输入和模拟 OSS 响应，不证明真实桶可访问或动态任务成功。本地 job、
凭据、生成的 Run/报告、缓存和资产本体不得提交。生成结果为本地未发布产物，生成完成
不代表已与 OSS 同步。


Project code is licensed under the MIT License. Third party content and dependencies remain subject to their own licenses.
