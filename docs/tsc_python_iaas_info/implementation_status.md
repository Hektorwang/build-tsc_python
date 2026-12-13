# tsc_python_iaas_info 模块完成情况评估

> 评估日期：2026-12-12（初始评估）；后续进展以第 5 节各日期记录为准
> 评估方式：将 `requirements.md` 与 `files/modules/tsc_python_iaas_info/src/tsc_iaas_info/` 源码逐条对照，并用仓库 `fixtures/vendor` 下的样例输出实际运行 RAID 解析器。
> 说明：pytest 未能在评估环境中运行（执行环境禁止启动子进程），测试结论来自代码阅读。

## 0. 模块边界声明

- 本模块是**独立的 Linux IaaS 信息采集工具**，位于 `files/modules/tsc_python_iaas_info`，不属于 `tsc_cmdb`，也不依赖 CMDB 的数据模型、数据库或服务。
- 用户入口是 `tsc --iaas_info`；命令名不带 `tsc_` 前缀（见 `docs/adr/0003`）。模块名仍是 `tsc_python_iaas_info`。
- 采集结果输出为纯 JSON；静态模式自行落盘到 `/var/log/tsc/tsc_iaas_info/`。本模块不向任何远端服务上报，后续由 CMDB 侧把该 JSON 作为数据源读取。
- 第 2 节的表格是 2026-12-12 初始评估快照，其中标记为未完成或偏离的条目，多数已在第 5 节后续轮次修复；以第 5 节为准。

## 1. 总体结论

整体框架已基本搭完：CLI、配置、fact 归档、输出结构、落盘去重、告警骨架均已实现。但 **RAID 解析与硬件变化告警存在若干严重缺陷**，目前达不到 `requirements.md` 第 6 章的验收标准。粗略估计完成度约 **60–70%**。

## 2. 各模块完成情况

| 模块 | 状态 | 说明 |
|---|---|---|
| CLI 参数（4.1） | ✅ 完成 | 阈值为 0–100 整数；`--runtime` 与 `--contract_no/--location/--sn` 互斥；阈值仅能与 `--runtime` 同用。额外多了 `--pretty`、`--stdout`（需求中没有） |
| 配置 `etc/config.toml` | ✅ 完成 | 阈值、30 秒超时、180 份保留、SN 黑名单、VD/PD 状态映射均与需求一致；配置缺失时非零退出 |
| Ansible fact 归档/轮转（2.1、4.6） | ✅ 基本完成 | 写 `facts_<epoch>.json`，保留最近 180 份 |
| meta | ⚠️ 部分 | schema_version=3、带时区时间、degraded 去重均正确；模块目录下无 `release-note.md`，`tool_version` 会是 `unknown`；代码优先读取全局路径 `/home/tsc/tsc_tools/release-note.md` |
| 输出规范化/落盘去重（3.1、4.6） | ✅ 完成 | dict/list 均排序；去重忽略 `generated_at`；区分 `1`/`1.0`/`"1"`；软链接更新已实现 |
| 系统/产品字段（2.2.1） | ⚠️ 部分 | 仅架构、内核、包管理器有降级回退；machine_type、product_name、manufacturer、os_distribution 无 DMI/os-release 回退 |
| CPU 静态 | ⚠️ 偏离 | `cpu_cnt` 使用 `lscpu Socket(s)`，未按需求从 `ansible_processor` 识别 |
| 内存静态 | ⚠️ 部分 | `ansible_memory_devices` 非标准 fact，实际基本走 dmidecode 回退；MB 按 1024 换算，需求要求十进制 |
| SN / 合同号 / 位置（2.2.5） | ✅ 基本完成 | 优先级、黑名单正确；缺 sysfs 回退；黑名单命中时直接抛异常退出，缺少友好提示 |
| 静态存储 `storage[]`（2.2.4） | ❌ 缺关键步骤 | 第三～五步（sysfs 拓扑、PCI class、关键字兜底）未实现 |
| RAID 采集（4.4） | ❌ 问题较多 | 见第 3 节 |
| runtime CPU / 内存 / 挂载点 | ⚠️ 部分 | CPU 1 秒两次采样已实现；内存只用 `free`，无 `/proc/meminfo` 回退；挂载点仅依赖 `ansible_mounts`，无 findmnt/df 回退 |
| warning 13 个键（3.5） | ✅ 结构完成 | 键恒在、未触发为 null、严格大于阈值、`collection_degraded` 投影均已实现 |
| 测试 | ⚠️ 薄弱 | 仅 6 个单测文件，integration 目录为空；collector_app、storage merge、persist_static、CLI、runtime 均无测试；覆盖率预计达不到 `fail_under = 80` |

## 3. 关键问题（按优先级）

### P0：会直接造成误报或数据错误（2026-12-12 已修复，见第 5 节）

1. **storcli（LSI/MegaRAID）解析基本不可用。** 解析器按 2 个以上空格切列，而 storcli 多数列之间只有 1 个空格。用 fixture 实测：
   - PD 的 state 被解析成 `'0'` 或 `'0 744.687 GB SAS'`；
   - VD 的 state 被解析成 `'RW'`（应为 `Optl`）；
   - size、model 均为 null。

   后果：所有 LSI 机器都会被映射为 `unknown/warning`，**整批误报 `raid_status`**。现有测试只断言 state 非空，因此未发现。
2. **lsblk 盘一律判为 `direct`。** fixture 中 `LSI LOGICAL VOLUME`（即 VD）会作为直通盘进入 `storage[]` 与 `count.direct`，违反"VD 不属于静态资产"。另外 lsblk 未加 `-b`，`10.9T` 这类二进制单位被当作十进制换算。
3. **无历史文件时硬件变化告警误报。** 代码使用 `history.get("storage", [])` 和 `len([])`，原始值变成 0，导致 `pd_cnt_diffrent`、`direct_disk_cnt_diffrent`、`memory_slot_cnt_changed`、`memory_total_changed` 误触发。需求 4.3 要求历史文件不存在时跳过。当次内存采集失败（current 为空）时也会误报。
4. **`free` 命令失败或超时导致 runtime 崩溃。** 仅捕获了 `ValueError`、`IndexError`，未捕获 `CommandError`。

### P1：功能缺口

- RAID 只查控制器 0（`/c0`、`0 display`、`GETCONFIG 0`），不支持多控制器；工具列表缺少 `storcli64`。
- RAID PD 的 `pd` 字段输出的是 slot 整数，需求要求 `"252:0"` 格式；SAS 的 VD 编号为 null。
- 降级标识不统一：
  - 代码产生 `raid_tool_sas3_timeout` 之类的标识，需求要求 `raid_tool_timeout`、`raid_tool_parse_failed`；
  - 命令执行失败也被归为 `parse_failed`；
  - 工具输出不含关键字时直接 return，既不写 degraded 也不告警。
- 各厂商解析字段不全：
  - SAS、Adaptec 的 size 为 null；
  - 几乎所有厂商的 serial、wwn 为 null，导致 RAID 盘与 lsblk 合并不了，JBOD 盘会重复统计；
  - HiRAID 表格会解析出垃圾行（state 为 `SecSz`、`512B`）；
  - HiRAID VD 状态 `normal`、SAS PD 状态 `Missing` 不在映射表中，会被判成 unknown。
- 挂载点可写性测试没有单步超时，NFS 等挂死时会无限阻塞，违反 5.3。
- 系统字段降级判断有逻辑错误：回退之前就写了 `required_field_collection_failed`，即使回退成功也会记为降级。

### P2：需与需求方确认

- `manufacturer` 来源 `ansible_distribution_vendor` 不是标准 Ansible fact，从示例值（`Dell Inc.`、`VMware, Inc.`）看更像 `ansible_system_vendor`，需求文档本身可能有误。
- `machine_type` 仅看 `ansible_virtualization_type`，物理 KVM 宿主机可能被误判为 vm，建议结合 `ansible_virtualization_role`。
- `pyproject.toml` 要求 Python ≥ 3.13，需确认 `tsc_profile` 中的 Python 版本满足。

## 4. 建议的修复顺序

1. 修复 4 个 P0：storcli 解析（改用定宽/按表头切列）、lsblk 分类（`-b` + VD 识别 + PCI class）、无历史文件时跳过变化告警、`free` 异常捕获。
2. 补测试：解析器断言具体值（state、size、model）；补 collector_app、storage merge、persist_static、runtime、CLI 的测试及 integration 用例。
3. 处理 P1：多控制器、`pd` 格式、降级标识统一、可写性超时、字段回退。
4. 与需求方确认 P2 的三项。

## 5. 修复进度记录

### 2026-12-12：P0 修复

| # | 问题 | 状态 | 改动 |
|---|---|---|---|
| 1 | storcli 解析错误 | ✅ 已修复 | `raid/parsers.py`：改为按空白切分，Size 合并 `值+单位`，Model 取 `SeSz` 之后到末列 `Sp` 之前；顺带修正 `_parse_size_tb` 单位换算方向（GB→TB 原先乘 1000，应除以 1000）。用 `lsi/` 三份 fixture 验证：PD state 为 `Onln/Offln/Rbld`，VD state 为 `Dgrd/Optl`，size、model、interface 均有值 |
| 2 | lsblk 把 VD 当 direct | ✅ 已修复（部分） | `services/storage.py`：跳过 model 含 `LOGICAL VOLUME` 的盘；lsblk 增加 `-b` 并按十进制字节换算为 TB（同样修正了单位方向）。**尚未实现**需求 2.2.4 第三～五步的 sysfs/PCI class 判定，仍属 P1 |
| 3 | 无历史文件时硬件变化告警误报 | ✅ 已修复 | `services/warnings.py`：历史为空时跳过 CPU/内存变化告警；历史无 `storage` 列表时跳过盘数量告警；历史或当前内存列表为空时跳过内存变化告警 |
| 4 | `free` 失败导致 runtime 崩溃 | ✅ 已修复 | `services/runtime_collector.py`：捕获 `CommandError`、`OSError`，写入 `required_field_collection_failed` 并返回空内存块 |

### 新增/加强的测试

- `test_raid_parsers.py`：新增 storcli degraded / rebuilding 用例，断言具体 state、size、model、interface 与 VD 对象
- `test_storage.py`（新）：VD 不进入 direct；字节换算为十进制 TB
- `test_warnings.py`：新增无历史基线时相关告警为 null 的用例
- `test_runtime_collector.py`（新）：`free` 超时不崩溃且记录降级

### 验证说明

- 解析器改动已用仓库 fixture 手工执行验证。
- **pytest、mypy、pylint 尚未运行**（评估环境无法启动子进程），请在本地执行 `pytest` 确认。

### 2026-12-12：P1 修复

| 问题 | 状态 | 改动 |
|---|---|---|
| 多控制器 / `storcli64` | ✅ 已修复 | `raid/collector.py` 重写：按工具枚举控制器（storcli `show`、sas `list`、arcconf `list`、hiraidadm `show allctrl`），逐个采集；`storcli` 与 `storcli64` 同时存在时只用前者；arcconf 编号从 1 开始 |
| `pd` 格式 | ✅ 已修复 | `collector_app.py`：PD 输出为 `enc:slot`（如 `252:0`），无 enclosure 时只输出 slot |
| SAS VD 编号为 null | ✅ 已修复 | 解析 `IR volume N`。同时修掉一个更严重的 bug：SAS 解析原先把所有物理盘合并成一条，只剩最后一块，现在每块盘独立成记录 |
| 降级标识不统一 | ✅ 已修复 | 统一为 `raid_tool_not_found` / `raid_tool_timeout` / `raid_tool_parse_failed`；命令执行失败归入 parse_failed；输出无法识别时不再静默返回，而是写降级 |
| 厂商字段补全 | ✅ 部分 | SAS：serial、wwn(GUID)、size、interface；Adaptec：enc/slot（取自 Reported Location）、serial、size、interface，并支持 `857,375 MB` 带逗号的容量。LSI 与 HiRAID 的 serial/wwn 厂商输出本身不在 `show all` 里，未补 |
| HiRAID 垃圾行 | ✅ 已修复 | 表格遇到分隔线即结束，行 token 数少于表头则停止；行和块解析不再重复叠加；新增从块输出解析 VD |
| 状态映射缺失 | ✅ 已修复 | `config.toml` 新增 VD `normal`、PD `Missing`（critical） |
| 可写性无超时 | ✅ 已修复 | `runtime_collector.py`：探测放到守护线程，按 `timeouts.command_seconds` 等待；超时写 `required_field_collection_failed` 并视为不可写；`rw` 判断改为按逗号分隔的完整选项，避免匹配到 `errors=remount-ro` 之类的子串 |
| 系统字段降级逻辑 | ✅ 已修复 | `static_collector.py`：先回退再判断，回退成功不再写降级；新增 DMI（`/sys/class/dmi/id`）和 os-release 回退 |
| P2 提前处理 | ✅ | `manufacturer` 优先取 `ansible_system_vendor`（标准 fact），再取 `ansible_distribution_vendor`；虚拟化 role 为 `host` 时判为物理机 |

### 新增测试（P1）

- `test_raid_parsers.py`：SAS 多盘与 VD 编号、Adaptec 字段、HiRAID 无垃圾行
- `test_raid_collector.py`（新）：多控制器、超时标识、无法识别输出、无 RAID 硬件静默
- `test_static_collector.py`：回退成功不降级、虚拟化宿主机判为 pm
- `test_runtime_collector.py`：只读挂载直接判不可写

### 验证说明

- 所有解析器改动已用仓库 fixture 手工执行验证（SAS3/SAS2/Adaptec/HiRAID 输出符合预期）。
- **pytest、mypy、pylint 仍未运行**（评估环境无法启动子进程），请在本地执行。`raid/collector.py` 中有一行 arcconf 的返回语句较长，可能触发 black/pylint 的行宽检查。

### 2026-12-12：P1 剩余采集差异

| 项 | 状态 | 改动 |
|---|---|---|
| `cpu_cnt` | ✅ | 优先用 `ansible_processor_count`（物理插槽数），缺失时才用 `lscpu Socket(s)`。`ansible_processor` 按逻辑 CPU 重复出现，不能直接计数，因此用该 fact 识别插槽 |
| runtime 内存回退 | ✅ | `free -b` 失败时改读 `/proc/meminfo`（used = MemTotal − MemAvailable）；两者都失败才写降级 |
| 挂载点回退 | ✅ | `ansible_mounts` 缺失时用 `findmnt` + `os.statvfs` 重建同结构数据；都失败才写降级 |
| `tool_version` | ✅ | 新增模块根目录 `release-note.md`（`Version=0.1.0`），读取顺序：全局路径、包目录、模块根目录 |
| 内存 MB 换算 | ⏸ 维持 1024 | 重新核对示例：16384 MB 条目对应示例中的 16G，按 1024 换算才吻合；改成十进制会得到 16.38，因此保留现状，之前将其列为偏离有误 |

新增测试：meminfo 回退、无 findmnt 时降级、`ansible_processor_count` 优先。

### 验证说明

- **pytest、mypy、pylint 仍未运行**。本环境只能在沙箱里执行 Python，不能启动子进程，因此无法使用 `C:\ProgramData\chocolatey\bin\python3.14.exe`。请在本地执行：`python3.14.exe -m pytest`（需 `PYTHONPATH=src`）。

### 2026-12-12：静态存储 sysfs/PCI class 判定（2.2.4 第三～五步）

| 步骤 | 状态 | 实现（`services/storage.py::classify_system_disks`） |
|---|---|---|
| 1 虚拟磁盘 | ✅ | model/vendor 含 `virtual disk`、`vmware`、`virtio`、`qemu`、`xen`，或设备名为 `vd*`/`xvd*` → direct，不再查 sysfs |
| 3 sysfs 拓扑 | ✅ | `/sys/block/<name>` 解析真实路径，向上查找 PCI 地址，不依赖固定层级，取最深一层，读取其 `class` |
| 4 PCI class | ✅ | `0104xx`、`0107xx` → RAID/HBA 管理盘候选；`0106xx` 仅当 `lspci -D -s <addr>` 描述含 `RAID` 时为候选（普通 AHCI 仍是 direct） |
| 5 字符串兜底 | ✅ | 仅在无法取得 PCI class 时生效：vendor/model 含 `megaraid`、`adaptec`、`perc`、`smartarray`、`hiraid`、`raid`、`logical` |
| 合并 | ✅ | 候选盘与 RAID 工具结果按 wwn/serial 合并；未匹配的候选盘：有 serial 或 wwn 记为 `raid`，否则视为虚拟盘丢弃 |
| 降级 | ✅ | `raid` 盘缺 `ctl_no` 时写 `required_field_collection_failed`（`collector_app._check_raid_identity`） |

`parse_lsblk` 中对 `LOGICAL VOLUME` 的过滤保留。

### 2026-12-12：发现并修复的既有严重 bug

| 问题 | 状态 | 说明 |
|---|---|---|
| `storage[]` 缺少 `type` 字段 | ✅ 已修复 | `services/storage.py` 的 `DISK_FIELDS` 漏了 `type`，`merge_disks` 输出的每条记录都没有 `type`（direct/raid）。后果：输出违反 2.2.4 契约；runtime 的 `pd_cnt_diffrent`、`direct_disk_cnt_diffrent` 对现在与历史都按 0 计数，永远不触发。已补 `type`，并用测试固定 |

新增测试（`test_storage.py`）：最深 PCI 层级、0104 候选、0106 AHCI 与 RAID 模式区分、虚拟盘优先、关键字兜底、未匹配候选的合并规则、合并输出恒含 `type` 且不泄漏内部字段。测试用 `PurePosixPath` + monkeypatch 模拟 sysfs，不创建真实目录（PCI 地址含 `:`，Windows 不能作目录名），因此在 Windows 上也能运行。上述逻辑已在沙箱里用同样方式冒烟验证。

### 验证说明

- **pytest、mypy、pylint 仍未运行**：本环境只能在沙箱内执行 Python，不能启动子进程，无法调用 `C:\ProgramData\chocolatey\bin\python3.14.exe`。请本地执行（`PYTHONPATH=src`）。
- 修复 `type` 后，已有历史文件（旧版本落盘、没有 `type`）作为基线时盘数量会按 0 计，首次运行前建议删除 `/var/log/tsc/tsc_iaas_info/` 下旧的静态文件，或重新执行一次静态采集。

### 2026-12-12：补剩余测试

| 文件 | 覆盖内容 |
|---|---|
| `tests/unit/_fakes.py`（新） | 共用测试替身：按命令名返回固定输出的 `MapRunner`、静态 fact 样例、fact/历史替换函数 |
| `tests/unit/test_persist_static.py`（新） | 首次落盘（时间戳文件+软链接+列表排序）、内容等价时只留最新一份、内容变化时两份都留、`1` 与 `1.0` 不等价、历史文件缺失/损坏/非对象均视为不存在 |
| `tests/unit/test_cli.py`（新） | 合法参数组合；互斥与阈值限制、0–100 整数、空串等非法输入均非零退出；`--help` 退出 0；`main` 的阈值覆盖、`--stdout`、`--pretty`、输出为纯 JSON |
| `tests/unit/test_collector_app.py`（新） | 静态：文档结构且无 `warning`、仅在 `persist=True` 时落盘、命令行值优先于历史且缺省继承历史、显式黑名单 SN 致命、探测到的黑名单 SN 置 null、ansible 失败/必选字段缺失/lsblk 失败均降级而不中断。runtime：无告警时 13 个键恒在且为 null、阈值告警（严格大于）、只读挂载触发 `storage_unwritable`、`meta.degraded` 与 `collection_degraded` 一致、硬件变化告警、runtime 不落盘 |
| `tests/integration/test_cli_end_to_end.py`（新） | 经 `cli.main` 的端到端：静态与 runtime 的 stdout 均为纯 JSON、合同号/位置生效、非法参数非零退出且 stdout 为空 |

要点：
- 测试全部用替身命令和 fact，不依赖 Linux、ansible 或 root；挂载点可写性探测用 pytest 的 `tmp_path`。
- `persist_static` 的测试需要创建软链接，Windows 无权限时会 skip，请在 Linux 或有软链接权限的环境运行。
- 测试里固定 `time.time`，因为同一秒内连续落盘会使用同一个文件名。

### 验证说明

- **这批测试我没有运行过**：本环境不能启动子进程，也无法调用 `C:\\ProgramData\\chocolatey\\bin\\python3.14.exe`，因此期望值是按代码推算的，可能有个别断言需要根据真实运行结果微调。
- 请本地执行：`set PYTHONPATH=src` 后 `python3.14.exe -m pytest -ra`，并带 `--cov` 检查 `fail_under = 80`。

### 已知问题（测试发现或写测试时注意到，未修）

- ~~显式传入黑名单 SN 时 CLI 打印 traceback~~ ✅ 已修复：`cli.main` 捕获 `ValueError`，向 stderr 输出 `error: <原因>`，退出码 2，stdout 为空；新增测试 `test_fatal_value_error_exits_nonzero_with_stderr_message`（尚未运行）。
- `persist_static` 以秒级时间戳命名，同一秒内两次不同内容的落盘会覆盖同一个文件。正常按分钟/小时执行不受影响。

### 2026-12-12：质量门禁与收尾

| 项 | 状态 | 说明 |
|---|---|---|
| Python 版本 | ✅ 已确认 | `tsc_python` 环境为 CPython 3.13.16，满足 `requires-python >= 3.13` |
| pytest | ✅ 已运行 | 95 passed；覆盖率 84.20%，高于 `fail_under = 80` |
| mypy strict | ✅ 已运行 | `src` 与 `tests` 共 42 个文件，无问题 |
| pylint | ✅ 已运行 | 10.00/10；仅对测试代码做了少量带说明的抑制 |
| black | ✅ 已运行 | `src` 与 `tests` 全部符合格式 |
| `persist_static` 同一秒覆盖 | ✅ 已修复 | 新增 `_target_for`：等价内容复用同一文件；不同内容顺延到下一个可用 epoch，保持 `tsc_iaas_info-<epoch>.json` 格式；新增 2 个测试 |
| LSI serial/WWN | ✅ 已补齐 | `storcli show all` 的 `Drive /cN/eN/sN Device attributes` 块按 enc/slot 回填 serial、wwn；新增 2 个测试 |
| SN DMI/sysfs 回退 | ✅ 已补齐 | 需求 2.2.5 的自动探测链：Ansible fact → `/sys/class/dmi/id` 的 product/board/chassis serial；黑名单命中则跳过；新增 2 个测试 |
| `release-note.md` | ✅ 已修正 | 第三行改为 `## Version=0.1.0`，与 `pyproject.toml` 的 0.1.0 一致，符合构建脚本的锚定解析 |
| storcli 输出识别 | ✅ 已修复 | 原先只认 `controller/total/status` 三个词，合法的精简 `show all` 输出（如 degraded fixture）会被误判为 `raid_tool_parse_failed`；改为按 RAID 表标记集合判断 |

### 2026-12-12：requirements.md / GLOSSARY.md 全量复核

复核方式：逐条对照 `requirements.md` 第 1–6 章与 `GLOSSARY.md`，并重新运行全部质量门禁。

本轮补齐的差异：

| 需求条目 | 状态 | 改动 |
|---|---|---|
| 2.2 通用采集优先级第 4 级“历史 JSON” | ✅ 已补齐 | `static_collector.apply_history_fallback`：fact/命令/DMI 都取不到的标量字段从历史 JSON 回填；memory/storage 仅在本次采集结果为空时整体回填，部分成功时不合并历史盘，避免掩盖真实变化；历史记录不满足 schema（storage 缺 `type`/`model`/`size`，memory 缺 `size`）时丢弃 |
| 2.2.1 `os_distribution_file_path` | ✅ 按专用规则处理 | 该字段必须写“本次实际读取的路径”，因此不参与历史回填 |
| 2.3.3 inode“支持但采集/计算失败写 degraded” | ✅ 已补齐 | `_inode_block`：`inode_total` 为正数但 `inode_available` 缺失，或 available > total 时写 `required_field_collection_failed` 并输出 null；total 为 null/0 视为文件系统不支持，输出 null 且不降级 |
| RAID 运行时 `vd` 为“虚拟磁盘号” | ✅ 已对齐 | storcli VD LIST 首列为 `DG/VD`，`_storcli_vd` 取 `/` 后的 VD 编号，与需求示例 `"vd": "0"` 及其他厂商输出一致 |
| 2.2.4 第 2 步“有名称和大小” | ✅ 已对齐 | `parse_lsblk` 跳过 NAME/SIZE 为空的记录 |
| 2.2.4 合并字段来源 `interface` lsblk 优先 | ✅ 已对齐 | `merge_disks` 保留 lsblk 的 interface，RAID 仅在 lsblk 无值时补充 |
| 2.2.4 第六步必选字段降级 | ✅ 已对齐 | storage 记录缺 model 或 size 写 `required_field_collection_failed` |
| 2.3.3 挂载点必选字段 | ✅ 已对齐 | source/filesystem 缺失、options 缺失（无法判断可写性）均写降级 |
| 4.3 历史文件损坏 | ✅ 已对齐 | `load_history` 区分“不存在”与“损坏”；损坏时写 `history_file_corrupted` 并按无历史处理；落盘去重遇到损坏的上一份文件时按不存在处理，不再抛异常 |
| 4.3/4.4 盘数量变化告警 | ✅ 已对齐 | 本次 storage 采集为空时跳过盘数量变化告警，避免把采集失败误报为盘全部消失 |
| 4.4 VD/PD 健康明细 | ✅ 已对齐 | VD 缺 `vd`、PD 缺 `enc/slot` 写降级；状态缺失时 `state_desc/state_level` 为 null 且不告警；未知状态按映射规则告警 |

复核确认的既有实现（无需改动）：

- GLOSSARY 的“虚拟磁盘不进入静态资产”“不输出控制器健康对象”“RAID 工具失败才降级”“未检测到 RAID 卡不告警”均与实现一致。
- 2.2.5 历史 SN 命中黑名单时视为无效值并继续自动探测：符合“历史 JSON 无有效值时才自动探测”的表述；只有所有来源都无有效值才输出 null。
- 5.2 外部命令清单中的 `df` 未被任何数据来源条款引用；挂载点回退使用 `findmnt` + `statvfs`（同样在清单中），可提供相同的容量/inode 数据，不构成功能缺口。
- 历史回填后仍保留本次采集的 `required_field_collection_failed`：该字段本次确实未从 primary source 取得，runtime 仍需通过 `collection_degraded` 暴露 fact/命令失败。

复核后质量门禁（模块目录，CPython 3.13.16）：

| 门禁 | 结果 |
| --- | --- |
| pytest | 118 passed |
| coverage | 88.72%（阈值 80） |
| mypy strict | 43 个文件，无问题 |
| pylint | 10.00/10 |
| black | 43 个文件无需改动 |
| `git diff --check` | 无空白错误 |

结论：`requirements.md` 与 `GLOSSARY.md` 的功能条款均已落地；剩余事项只有外部确认和已记录的 HiRAID 厂商输出限制，没有代码待办。

### 2026-12-12：验收标准核对（requirements 第 6 章）

核对方式：逐条检查 6.1–6.5，补齐验收测试，并在当前 Linux 主机上用真实 `ansible`、`lsblk`、`lspci`、`lsmod`、`free`、`findmnt` 做静态 + runtime 冒烟（日志目录使用临时目录，不写生产 `/var/log`）。

| 验收组 | 结论 | 证据 |
|---|---|---|
| 6.1 静态模式 | ✅ 全部满足 | 文档结构、虚拟机 `vm`、虚拟磁盘 `direct`、RAID 物理盘 `raid`、合同号/位置、时间戳文件 + 软链接、等价内容清理旧文件、内容变化保留旧文件、静态无 `warning` 均有测试；`generated_at` 验证为带时区 ISO 8601 |
| 6.2 runtime 模式 | ✅ 全部满足 | `meta/cpu/memory/storage/warning` 齐全；CPU 数值；挂载点字段完整（target/source/filesystem/size/inodes/writable）；13 个 warning 键恒在；未触发为 null；严格大于阈值；不可写告警；`collection_degraded` 与 `meta.degraded` 相同 |
| 6.3 RAID 场景 | ✅ 全部满足 | LSI/Adaptec/SAS3/SAS2 样例解析；SAS3 只走 `sas3ircu`，不重复 LSI 通道；无 RAID 卡时 `storage.raid` 为空且无 RAID 告警；正常 VD/PD 不进入 `warning.raid_status`；异常 VD/PD 同时进入 `storage.raid` 和 `warning.raid_status`；工具缺失/超时/解析失败进入 `meta.degraded` 与 `collection_degraded` |
| 6.4 降级场景 | ✅ 全部满足 | 采集失败写 degraded；runtime 投影一致；历史缺失/损坏不崩溃；RAID 工具失败不崩溃；可写性探测超时有界并降级；未检测到 RAID 卡不降级 |
| 6.5 落盘与历史 | ✅ 全部满足 | `tsc_iaas_info-<epoch>.json` + 软链接；去重忽略 `generated_at`；dict/list 排序；数组顺序不影响去重；历史作为 runtime 基线；runtime 不落盘；`facts_<epoch>.json` 保留 180 份按 epoch 轮转 |

验收过程中发现并修复的问题：

| 问题 | 影响 | 修复 |
|---|---|---|
| VMware `PVSCSI SCSI Controller` 命中 `serial attached scsi controller` | 虚拟机被误判为存在 RAID 证据，产生 `raid_tool_not_found` 降级和 `collection_degraded` 告警 | `raid/collector.py` 的硬件证据检测过滤含 vmware/pvscsi/virtio/qemu/xen/hyper-v/virtual 的虚拟控制器描述 |
| SAS3 新固件使用 `Volume State` 而非 `Status of volume` | SAS3 健康 VD 不进入 `storage.raid` | `raid/parsers.py` 同时识别两种标签 |
| 配置缺少 `Okay`、`Online,Spun Up` 状态 | 健康的 SAS3 VD 和 Adaptec PD 被归一化为 unknown/warning，产生误报 | `etc/config.toml` 增加两个 info 映射 |
| 日志目录存在非 epoch 的 `facts_*.json` 时轮转抛异常 | fact 采集被误记为失败且不再归档 | `services/facts.py` 只轮转文件名后缀为数字的归档 |
| 上一份静态文件损坏时落盘去重抛异常 | 静态模式可能非零退出 | `services/persistence.py` 按历史文件不存在处理 |

新增验收测试：

- 静态 RAID 物理盘 `type=raid`；runtime 健康 RAID 不入告警、异常 RAID 入告警、RAID 工具缺失/超时/解析失败投影到 `collection_degraded`。
- SAS3 独占通道、SAS3 工具缺失不回落 storcli、无工具时降级、虚拟 SAS 控制器不算 RAID 证据。
- SAS2/SAS3 健康样例解析、SAS3 `Volume State` 标签、健康状态映射为 info。
- runtime 损坏历史不崩溃、可写性探测超时降级、挂载点字段完整性、`generated_at` 时区。
- fact 轮转忽略非 epoch 文件；落盘去重容忍损坏的上一份文件。

真实主机冒烟结果（VMware 虚拟机，临时日志目录）：

- 静态：`meta.degraded=[]`；2 块 `direct` 虚拟磁盘；CPU/内存/OS/SN/厂商/机器类型齐全；时间戳文件与软链接均生成。
- runtime：`meta.degraded=[]`、`collection_degraded=null`、`storage.raid=[]`、`raid_status=null`；CPU/内存为数值；5 个挂载点字段完整。
- 冒烟前发现 PVSCSI 误报，修复后降级为空。

验收后质量门禁：135 passed，覆盖率 89.90%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过，`git diff --check` 无空白错误。

### 质量门禁运行方式

```bash
# 在 tsc_python 3.13 环境旁创建带 system-site-packages 的临时 venv
uv venv --python /home/tsc/tsc_python/envs/tsc_python/bin/python \
  --system-site-packages /tmp/iaas-venv
uv pip install --python /tmp/iaas-venv/bin/python \
  pytest pytest-cov mypy pylint black
cd files/modules/tsc_python_iaas_info
/tmp/iaas-venv/bin/python -m pytest -ra --cov
/tmp/iaas-venv/bin/python -m mypy
/tmp/iaas-venv/bin/python -m pylint src tests
/tmp/iaas-venv/bin/python -m black --check src tests
```

### 剩余待办

- 无代码待办；requirements 第 6 章验收项已全部有测试或真实冒烟证据。
- 待现场验证（无法在当前环境完成）：真实 LSI/Adaptec/SAS3/SAS2/HiRAID 卡与厂商工具的输出。当前验证基于仓库 fixture 和模拟 runner；建议在目标机型上各跑一次静态 + runtime，确认实际固件输出能被解析。
- 已确认事项（2026-12-12）：
  - `manufacturer` 优先使用标准 fact `ansible_system_vendor`，`ansible_distribution_vendor` 作为次选。
  - 内存 MB → GB 按 1024 换算（与需求示例 16384 MB → 16G 吻合）。
- 已记录、暂不处理：HiRAID 的 `show all` 输出本身不含 PD serial/WWN（仅在逐盘 `c0/eN/sN show` 中提供）。按需求这两个字段可选、无值写 `null`，因此未增加逐盘查询；若现场要求 RAID 盘与 lsblk 必须合并，需要再评估逐盘查询成本。
- 运维提示：旧版本落盘的静态历史文件没有 `type` 字段，不会被历史回填采用；首次运行前建议清理 `/var/log/tsc/tsc_iaas_info/` 下旧文件或重新执行一次静态采集。
- 已调整（2026-12-12）：挂载点按来源属性分类，只采集 `/dev/*` 本地块设备（排除 `/dev/loop*`、`/dev/sr*`），ZFS 数据集来源作为本地例外；网络存储、光盘、伪文件系统挂载点不采集、不告警，`storage.mountpoint` 只保留本地存储。
- 已修复（2026-12-12）：历史基线读取跟随 `CollectorApp.log_dir`，不再固定读取 `/var/log/tsc/tsc_iaas_info`。

### 2026-12-12 参数验证

- CLI 全部参数已逐项实跑：`--contract_no`、`--location`、`--sn`、`--runtime`、`--pretty`、`--stdout`、三个阈值参数。
- 非法组合与非法值均以退出码 2 拒绝：runtime 混用元数据、非 runtime 使用阈值、阈值越界/非整数、空串/纯空白元数据、黑名单 SN。
- 过滤后当前主机 runtime 仅采集 `/boot`、`/`、`/home`，`storage_usage`、`inode_usage`、`storage_unwritable` 均为 `null`。
- 质量门禁：139 passed，覆盖率 89.97%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过。

### 2026-12-13 RAID 命令输出归档

- `RaidCollector` 每次采集记录厂商命令的原始输出（控制器枚举 + 各控制器详情，含 `ERROR:` 行），经 `CollectorApp.raid_archive` 落盘为 `raid_<epoch>.txt`，与 `facts_*.json` 同目录。
- 纯文本、不去重；同一秒多次采集顺延 epoch；轮转保留最近 180 份，与 fact 归档共用 `facts.retention`。
- 无 RAID 卡或无厂商命令输出时不写文件；归档写失败只记日志，不写 `meta.degraded`，不影响采集结果。
- requirements 6.5 与"Ansible fact 管理"节后新增 RAID 归档验收条款。
- 质量门禁：161 passed，覆盖率 90.51%，mypy strict 45 文件无问题，pylint 10.00/10，black 45 文件通过。真机冒烟：非 RAID 虚机静态 + runtime 均正常，不产生 `raid_*.txt`，`meta.degraded` 为空。

### 2026-12-13 ADR 复核与 Python 侧落地

- ADR-0001 复核：架构决策 2 被 ADR-0002 取代（保留手写解析器，状态归一改为穷举别名表，移除 jsonschema）；决策 4 被 ADR-0003 修订（name 强制、去 tsc_ 前缀、不保留旧命令）。
- 状态归一：`[[raid.state_rules]]` 穷举别名 + `normalize_state`，VD/PD 共用；补齐旧 state_map 覆盖；重复别名 fatal；未命中 unknown/warning。
- 版本：模块与 build-tsc_python 均为 1.0.0；依赖下限待 tsc_tools 2.2.0 发布时抬升。
- 新增：README-zh_CN、parity-checklist、synthetic SAS3 真实格式 fixture、GLOSSARY 挂载点术语。
- 质量门禁：152 passed，覆盖率 89.86%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过。
- 待办：真实 SAS3 回显替换 synthetic fixture；parity 清单剩余项（RAG 去重、回迁机制）清零；tsc_tools 2.2.0 发布后抬升本包依赖下限。
- 已完成（2026-12-13）：tsc_tools 2.2.0（name 强制、存量模块补 name、删除旧 v1/v2）实现并通过沙箱验证；RAID 厂商命令原始输出归档（`raid_<epoch>.txt`，不去重、180 份、纯文本）。

### 2026-12-14 需求裁决落地与边界确认

依据本轮逐条裁决，实现与文档已对齐：

- 命令名为 `tsc --iaas_info`，不保留旧命令名；删除 `--pretty` / `--stdout`，静态 JSON 始终紧凑输出并落盘。
- `cpu_cnt` 取 `lscpu Socket(s)` 物理插槽数，物理机与虚拟机同一口径；历史 SN 黑名单判断不变。
- `manufacturer` 优先 `ansible_system_vendor`，`ansible_distribution_vendor` 为次选；内存 MB→GB 按 1024；磁盘容量按十进制。
- RAID 枚举命令失败写降级；无标识候选盘不再静默丢弃，输出为 `type=raid`；`Foreign` 独立映射为 `state_desc: foreign`。
- 历史回退路径统一走 `normalize_text`；历史回填成功后清除对应字段降级；空内存插槽不降级；`source="none"` 视为本地有效值。
- runtime 输出增加 `storage.count`（`raid` / `direct`）。
- 文档新增 `docs/adr/0001`～`0003`；GLOSSARY 增补“模块名/命令名”“容量换算口径”；parity 清单已按真实回显与同步发布口径清零；RPM 依赖下限抬到 `tsc_tools >= 2.2.0`。
- 本模块边界：独立采集工具，非 CMDB 内部模块；输出 JSON 供后续 CMDB 侧消费。

质量门禁：161 passed，覆盖率 91.09%，mypy strict 45 文件无问题，pylint 10.00/10，black 45 文件通过，`git diff --check` 通过。
