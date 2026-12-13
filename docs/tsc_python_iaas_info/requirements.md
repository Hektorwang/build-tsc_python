# tsc_python_iaas_info 需求文档

## 1. 概述

### 1.1 文档目的

本文档定义 `tsc_python_iaas_info` 的目标功能、数据来源、输出数据契约、告警规则、运行机制、非功能需求和验收标准。

本文档用于指导 IaaS 信息采集工具的开发与审核。文档只描述工具应该实现的行为、输出和数据处理规则。

### 1.2 工具定位

`tsc_python_iaas_info` 是一个用于 Linux 服务器的 IaaS 信息采集与运行时监控工具。

它通过命令行调用，支持两类核心能力：

- 静态资产采集：采集服务器硬件、操作系统、SN、厂商、CPU、内存、存储等信息，以 JSON 格式输出到 stdout，并保存最新结果。
- 运行时监控：采集 CPU、内存、挂载点使用率，根据阈值生成告警；采集 RAID 健康状态，并生成 RAID 告警。

该工具主要服务于：

- 资产管理
- 运维巡检
- Zabbix 等监控系统取数
- 硬件故障研判
- RAID 状态告警
- 服务器硬件变更识别

### 1.3 使用场景

#### 1.3.1 默认资产采集

```bash
source /home/tsc/tsc_profile
tsc --iaas_info
```

工具应输出当前服务器的静态资产信息，并保存最新结果。

#### 1.3.2 指定合同号和位置

```bash
tsc --iaas_info --contract_no contract-2026-cz-3 --location roomA-rack01-12u_13u
```

工具应在输出中包含：

- `contract_no: "contract-2026-cz-3"`
- `location: "roomA-rack01-12u_13u"`

若未指定，则从历史结果继承；历史结果也不存在时为 `null`。

#### 1.3.3 运行时监控

```bash
tsc --iaas_info --runtime
```

工具应只输出运行时 JSON，不执行静态资产落盘。

#### 1.3.4 带阈值的运行时监控

```bash
tsc --iaas_info --runtime --cpu_threshold 50 --memory_threshold 60 --storage_threshold 70
```

工具应按传入阈值生成告警；不传入阈值时使用 `etc/config.toml` 中的默认阈值。

- CPU 使用率严格大于阈值（默认 90%）：`cpu_usage`
- 内存使用率严格大于阈值（默认 90%）：`memory_usage`
- 挂载点容量或 inode 使用率严格大于阈值（默认 90%）：`storage_usage` / `inode_usage`

---

## 2. 数据来源与采集规范

### 2.1 数据来源总览

本工具包含 Ansible，应优先使用 Ansible fact 采集系统信息。采集策略如下：

1. **每次执行先采集 Ansible fact**：无论默认模式还是 `--runtime`，工具启动时都先运行一次本机 Ansible fact 采集，作为本次执行的统一基础数据源。
2. **fact 归档**：每次采集成功后，将完整 fact 结果按 Unix 秒级时间戳归档到 `/var/log/tsc/tsc_iaas_info/facts_<epoch>.json`。
3. **历史 fact 轮转**：fact 归档保留最近 180 份；超过 180 份时按文件名中的 epoch 数字删除最旧归档。不做内容变化判断、不做指纹去重；即使本次 fact 与上次完全相同，也新增一份归档。
4. **本地缓存路径**：fact 归档目录为 `/var/log/tsc/tsc_iaas_info/`；不设置固定 `current.json`。
5. **降级处理**：如果 Ansible fact 采集失败，允许回退到系统命令、DMI、sysfs、`/proc` 等来源；回退行为按各字段来源表执行。fact 采集失败不得静默处理，必须写 `meta.degraded`，runtime 模式同时通过 `warning.collection_degraded` 告警。
6. **不替代专用采集**：Ansible fact 不能替代 RAID 厂商工具输出，也不能替代 CPU/内存运行时两次采样；这些字段仍按各自规则采集。

**Ansible fact 优势**：

- 经过 Ansible 验证，比直接调用命令更可靠。
- 提供更全面的信息，包括硬件信息、系统配置等。
- 统一数据源，与其他工具保持一致。
- 减少直接调用系统命令，简化实现。

**Ansible fact 采集范围**：

- CPU 静态信息：型号取 fact 中的 CPU 条目；物理插槽数取 `lscpu` 的 `Socket(s)`，物理机与虚拟机使用同一项，只统计主板上插了几块 CPU，不等同于核心数、线程数或逻辑 CPU 数，也不关心超线程等配置属性。
- 内存静态信息：内存设备条目、插槽位置、类型、容量；一次性总内存/可用内存快照不作为运行时使用率结果。
- 挂载点信息：挂载点路径、源设备、文件系统类型、挂载选项、块设备统计、inode 统计和容量统计。
- 系统信息：制造商、产品型号、序列号、发行版、内核、包管理器、服务管理器等。
- 不使用普通 Ansible fact 替代的内容：RAID 厂商工具输出、CPU/内存运行时两次采样结果、挂载点实际可写性测试。

**历史 fact 用途**：

- 排查某次输出对应的原始 fact 数据。
- 在当前 fact 采集失败时提供审计线索。
- 不直接作为当前输出的主数据源；当前字段值仍按各字段来源表规定的优先级处理。

所有输出字段必须来自以下来源之一：

- 命令行参数
- 历史 JSON 文件
- 操作系统文件
- 系统命令
- RAID 厂商工具
- Python 标准库计算
- 固定配置或工具自身状态
- Ansible fact（优先）

每个字段必须在其来源表中明确回答：

- 从哪里采集
- 是否需要加工归一化
- 是否必选
- 采集失败或无值时如何处理
- 是否写入 `meta.degraded`

全局降级原则：

- `null` 表示当前输出没有可用值，不自动等价于采集失败。
- 字符串字段采集值经 `strip()` 后为空时统一归一化为 `null`。
- 必选或条件必选采集项失败时写 `meta.degraded`。
- 可选字段缺失、字段不适用、当前模式不需要采集的字段，不写 `meta.degraded`。
- 本应采集到但未采集到的失败必须告警：runtime 模式下所有 `meta.degraded` 事件同时投影到 `warning.collection_degraded`。
- `collection_degraded` 只告警采集失败，不代替其他专用告警。

### 2.2 静态数据项来源

静态数据优先使用 Ansible 的本机 fact 采集能力。`tsc_python` 已内置 ansible，可通过本机 fact 获取大部分系统事实字段。

除 `sn`、`contract_no`、`location` 外，其他静态字段的采集优先级统一为：

1. Ansible fact
2. Python 标准库或系统命令补充
3. DMI / sysfs / 操作系统文件
4. 历史 JSON
5. 空值

每个字段独立判断降级：若本次 Ansible fact 归档中无法取得该字段，则按来源表自行使用系统命令或文件补充；仍失败时按必选性决定是否写 `meta.degraded`。

`sn`、`contract_no`、`location` 不适用于上述通用顺序，必须使用 `2.2.5 合同号、位置、SN 来源` 中定义的专用优先级。

RAID 厂商工具输出不能由普通 Ansible fact 完全替代，RAID 物理盘、虚拟磁盘和盘数量健康状态仍须通过对应厂商工具和系统侧信息采集。

#### 2.2.1 系统与产品信息来源

| 字段                            | 数据来源                                               | 处理规则                                              | 必选性/降级规则                       |
| ------------------------------- | ------------------------------------------------------ | ----------------------------------------------------- | ------------------------------------- |
| `machine_type`                  | Ansible fact `ansible_virtualization_type`             | 归一化为 `pm` 或 `vm`                                 | 必选；失败写 `meta.degraded`         |
| `machine_architecture`          | Ansible fact `ansible_architecture`                    | 原样输出                                              | 必选；失败写 `meta.degraded`         |
| `product_name`                  | Ansible fact `ansible_product_name`                    | 原样输出                                              | 必选；失败写 `meta.degraded`         |
| `manufacturer`                  | Ansible fact `ansible_system_vendor`                   | 优先取标准 fact，缺失时回退 `ansible_distribution_vendor` | 必选；失败写 `meta.degraded`     |
| `sn`                            | 命令行 `--sn` / 历史 JSON / Ansible fact / DMI / sysfs | 按 `2.2.5` 专用优先级处理                             | 可选；显式传入后不得被自动探测覆盖    |
| `os_distribution`               | Ansible fact `ansible_distribution`                    | 取发行版名称                                          | 必选；失败写 `meta.degraded`         |
| `os_distribution_file_path`     | 实际读取的 os-release 路径                             | 固定为实际路径                                        | 条件必选；读取成功时应有值            |
| `os_distribution_file_variety`  | Ansible fact `ansible_distribution_file_variety`       | 取 RedHat/Debian 等发行族                             | 可选；无值写 `null`                   |
| `os_distribution_major_version` | Ansible fact `ansible_distribution_major_version`      | 取主版本号                                            | 可选；无值写 `null`                   |
| `os_distribution_version`       | Ansible fact `ansible_distribution_version`            | 取完整版本号                                          | 可选；无值写 `null`                   |
| `os_distribution_release`       | Ansible fact `ansible_distribution_release`            | 取可读发行版描述                                      | 可选；无值写 `null`                   |
| `os_kernel`                     | Ansible fact `ansible_kernel`                          | 原样输出                                              | 必选；失败写 `meta.degraded`         |
| `os_pkg_mgr`                    | Ansible fact `ansible_pkg_mgr`                         | 如 `dnf`、`yum`、`apt`                                | 可选；无值写 `null`                   |
| `os_service_mgr`                | Ansible fact `ansible_service_mgr`                     | 通常为 `systemd`                                      | 可选；无值写 `null`                   |

#### 2.2.2 CPU 数据来源

| 字段            | 数据来源                                             | 处理规则                                                                                             | 必选性/降级规则               |
| --------------- | ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------- | ----------------------------- |
| `cpu.cpu_model` | Ansible fact `ansible_processor`                     | 取 CPU 型号第一行或规范化后的型号                                                                    | 必选；失败写 `meta.degraded` |
| `cpu.cpu_cnt`   | `lscpu` 的 `Socket(s)`                               | 物理 CPU 插槽数；物理机与虚拟机取同一项；不统计核心数、线程数或逻辑 CPU 数 | 必选；失败写 `meta.degraded` |

#### 2.2.3 内存数据来源

| 字段               | 数据来源                                        | 处理规则       | 必选性/降级规则                                               |
| ------------------ | ----------------------------------------------- | -------------- | ------------------------------------------------------------- |
| `memory[].locator` | Ansible fact `ansible_memory_devices[].locator` | 内存插槽位置，保留原始值 | 条件必选；有内存条目时应有值，失败写 `meta.degraded` |
| `memory[].type`    | Ansible fact `ansible_memory_devices[].type`    | 内存类型       | 必选；失败写 `meta.degraded`                         |
| `memory[].size`    | Ansible fact `ansible_memory_devices[].size`    | MB 按 1024 换算为 GB 数值（16384 MB = 16 G） | 必选；失败写 `meta.degraded` |
| `memory[].unit`    | 容量单位                                        | 固定为 `G`     | 必选；由换算规则生成                                          |

#### 2.2.4 存储数据来源

存储数据来自普通块设备信息和 RAID 厂商工具信息。最终统一投影到静态 `storage[]` 数组。

静态 `storage[]` 只描述物理盘资产事实，不承载配置态或运行态信息。

| 对象                  | 数据来源                                                     | 处理规则                                     |
| --------------------- | ------------------------------------------------------------ | -------------------------------------------- |
| 系统直通盘 / 虚拟磁盘 | `lsblk`、sysfs、`lspci`                                      | 主板直连物理盘或虚拟机虚拟磁盘               |
| RAID 管理物理盘       | `storcli`、`arcconf`、`sas3ircu`、`sas2ircu`、`hiraidadm` 等 | 从 RAID 或 HBA 控制器 PD 列表采集物理盘身份和位置，包括 JBOD 盘 |
| RAID 控制器           | RAID 厂商工具                                                | 用于确定控制器编号和采集上下文，不输出控制器健康状态对象 |

明确排除：

- VD 信息不属于静态资产数据。
- JBOD 模式不单独输出为资产类型；JBOD 盘属于 RAID 管理盘。
- PD-VD 归属关系不属于静态资产数据。
- `state` / `state_desc` / `state_level` 等运行状态不属于静态资产数据。
- 以上信息应放入独立的配置数据或运行时健康数据中。

##### 静态资产字段来源

| 字段                  | 系统盘来源      | RAID 管理盘来源         | 处理规则                | 必选性/降级规则                              |
| --------------------- | --------------- | ----------------------- | ----------------------- | -------------------------------------------- |
| `storage[].type`      | 判定为 `direct` | 判定为 `raid`           | 仅取 `direct` 或 `raid` | 必选；失败写 `meta.degraded`                 |
| `storage[].model`     | `lsblk` MODEL   | RAID 工具 Model         | 保留厂商原始型号        | 必选；缺失时尝试互补，仍缺失写 degraded      |
| `storage[].serial`    | `lsblk` SERIAL  | RAID 工具 Serial Number | 无值统一为 `null`       | 可选；不写 degraded                          |
| `storage[].wwn`       | `lsblk` WWN     | RAID 工具 WWN           | 无值统一为 `null`       | 可选；不写 degraded                          |
| `storage[].size`      | `lsblk` SIZE    | RAID 工具 Size          | 十进制统一换算为 TB 数值 | 必选；失败写 degraded                       |
| `storage[].unit`      | 容量单位        | 容量单位                | 固定为 `T`              | 必选；由换算规则生成                         |
| `storage[].ctl_no`    | 不适用          | RAID 工具控制器编号     | 系统盘为 `null`         | 条件必选；RAID 管理盘缺失写 degraded         |
| `storage[].enc`       | 不适用          | RAID 工具 Enclosure     | 系统盘为 `null`         | 条件必选；工具未提供写 `null`，不写 degraded |
| `storage[].slot`      | 不适用          | RAID 工具 Slot          | 系统盘为 `null`         | 条件必选；工具未提供写 `null`，不写 degraded |
| `storage[].interface` | `lsblk` TRAN    | RAID 工具 Interface     | 无值为 `null`           | 可选；不写 degraded                          |

`storage[]` 对象中所有定义字段必须恒在，缺值使用 `null`。

##### 实施方法

静态存储采集按以下顺序执行。

###### 第一步：采集 RAID 工具结果

- 仅在物理机或明确检测到 RAID/HBA 硬件证据时调用厂商工具。
- 检测到 SAS3 IR 卡时，应优先使用 SAS3 工具通道，避免重复走 LSI 通道。
- 支持 `storcli`、`arcconf`、`sas3ircu`、`sas2ircu`、`hiraidadm` 等。
- 从 RAID 工具中采集物理盘身份和位置：
  - `model`
  - `serial`
  - `wwn`
  - `size`
  - `ctl_no`
  - `enc`
  - `slot`
  - `interface`
- RAID 工具结果先进入候选磁盘列表，标记为 RAID 管理盘候选。
- 检测到 RAID/HBA 硬件证据但工具缺失、超时或解析失败时写 `meta.degraded`；runtime 模式同时通过 `warning.collection_degraded` 告警。
- 未检测到 RAID/HBA 硬件证据时不告警；很多机器本来没有 RAID 卡。

###### 第二步：采集 lsblk 结果

- 使用 `lsblk -Pdo NAME,MODEL,SERIAL,SIZE,TYPE,VENDOR,TRAN,WWN` 获取系统可见磁盘。
- 仅处理 `TYPE="disk"` 且有名称和大小的记录。
- 十进制统一换算容量为 TB，单位固定为 `T`。

###### 第三步：判断 lsblk 条目是否为系统直通盘

按以下顺序判断：

1. 虚拟机虚拟磁盘
   - `Virtual disk`、`VMware`、常见 virtio/xen 虚拟磁盘特征命中时，判为 `direct`。
2. 与 RAID 工具结果强匹配
   - `wwn` 一致或 `serial` 一致时，认为是同一块盘。
   - 进入合并流程，不再新增 direct 条目。
3. sysfs 拓扑判断
   - 从 `/sys/block/<name>` 解析真实设备路径。
   - 不依赖固定路径段号，应向上查找 PCI 设备目录。
   - 优先读取 `/sys/bus/pci/devices/<pci_addr>/class` 判断 PCI class。
   - 结合 `lspci -D -s <pci_addr>` 获取设备描述。
4. PCI class 判断
   - RAID bus controller，例如 PCI class `0104xx`。
   - SATA controller in RAID mode，例如 PCI class `0106xx`。
   - 或明确识别为 SAS/SATA HBA/RAID 控制器。
   - 命中时视为 RAID/HBA 管理盘候选。
5. 字符串兜底
   - vendor/model 命中已知 RAID/HBA/整机 OEM 关键字，或 model 含 `LOGICAL` 时，视为非普通 direct。
   - 该规则只作兜底，不作为唯一主判据。
6. 其他情况
   - 判为 `direct`。

###### 第四步：合并同一块盘

- 若同一块物理盘同时出现在 RAID 工具结果和 lsblk 结果中，必须合并为一条 `storage[]` 记录。
- 同一性判断优先级：
  - `wwn` 一致：强匹配。
  - `serial` 一致：强匹配。
  - 无法可靠匹配：不合并。
- 不得仅凭 `model + size` 判断为同一块盘。
- 合并字段来源：
  - `model`、`serial`、`wwn`、`size`：RAID 工具优先，lsblk 补充；所有 RAID 卡与 lsblk 都采集到的信息均以 RAID 卡优先。
  - `ctl_no`、`enc`、`slot`：RAID 工具。
  - `interface`：lsblk 优先，RAID 工具补充。

###### 第五步：确定 type

- `direct`：主板直连物理盘、虚拟磁盘。
- `raid`：RAID 或 HBA 控制器管理的物理盘，包括 JBOD 盘和系统侧未作为独立物理盘暴露的 RAID 管理盘。
- 静态 `storage[]` 只允许 `direct` 或 `raid`。
- 不输出 `jbod`、`vd`、`layout`。
- VD、JBOD 模式、PD-VD 归属、PD 状态均属于配置态或运行态，不写入静态 `storage[]`。

###### 第六步：缺值与降级约束

- `null` 表示当前字段没有可用值，不自动等价于采集失败。
- 字符串字段 `strip()` 后为空统一归 `null`。
- 是否写入 `meta.degraded` 按各字段来源表中的“必选性/降级规则”执行。
- 若 RAID 工具未被检测到或本机无 RAID 卡，不写 `meta.degraded`，不告警。
- 若明确检测到 RAID/HBA 硬件证据且工具可用，但 RAID 工具缺失、超时或解析失败，按字段来源表和统一降级告警规则处理。
- 输出中禁止使用空字符串 `""` 表示缺值。
- 后端不得仅凭某个字段为 `null` 判断失败原因。

#### 2.2.5 合同号、位置、SN 来源

这三个字段是管理元数据，不按 `2.2` 开头的通用采集顺序处理。它们的优先级必须固定为：

1. 命令行参数
2. 历史 JSON 文件中的非空结果
3. Ansible fact / 自动探测，仅适用于 `sn`
4. `null`

逐字段规则：

- `--contract_no` 只影响 `contract_no`
  - 优先级：命令行参数 > 历史 JSON 非空值 > `null`
  - 不从 Ansible fact 或自动探测中推断合同号
  - 无需提供重置机制
- `--location` 只影响 `location`
  - 优先级：命令行参数 > 历史 JSON 非空值 > `null`
  - 不从 Ansible fact 或自动探测中推断位置
  - 无需提供重置机制
- `--sn` 只影响 `sn`
  - 优先级：命令行参数 > 历史 JSON 非空值 > Ansible fact / DMI / sysfs 自动探测 > `null`
  - 历史 JSON 中的非空 `sn` 是持久化管理值，优先级高于系统自动探测值
  - 历史 JSON 中的 `null` 或空字符串视为无效值，触发系统自动探测
  - 若用户曾显式传入 `--sn`，后续未再次传参时应继续从历史 JSON 继承该值，不得被系统探测结果覆盖
  - 只有在命令行未指定且历史 JSON 无有效值时，才使用 Ansible fact / DMI / sysfs 自动探测
  - 显式传入的 SN 不进行格式转换，落盘保留原值
  - SN 黑名单从 `etc/config.toml` 读取，比较时先 `strip()` 再转小写进行精确匹配；命中黑名单时：
    - 用户显式传入：非零退出
    - 自动探测或历史继承：归一化为 `null`

### 2.3 运行时数据项来源

#### 2.3.1 CPU 运行时来源

CPU 运行时使用率不是 Ansible fact 直接提供的数据。`ansible_processor` 等 fact 只描述 CPU 型号、核心数等静态事实，不能替代 `/proc/stat` 的两次采样差值。CPU 使用率、iowait 使用率必须通过两次采样差值自行计算。

| 字段                 | 数据来源     | 处理规则                | 必选性/降级规则              |
| -------------------- | ------------ | ----------------------- | ---------------------------- |
| `cpu.used_percent`   | `/proc/stat` | 两次采样间隔 1 秒后计算 | 必选；失败写 `meta.degraded` |
| `cpu.iowait_percent` | `/proc/stat` | 两次采样间隔 1 秒后计算 | 必选；失败写 `meta.degraded` |

计算规则：

- 第一次读取 `/proc/stat` 的 CPU 总时间片。
- 间隔 1 秒。
- 第二次读取。
- 根据差值计算使用率和 iowait 百分比。
- 保留两位小数。

#### 2.3.2 内存运行时来源

内存使用率也不是 Ansible fact 直接提供的运行时状态。`ansible_memtotal_mb`、`ansible_memfree_mb`、`ansible_swaptotal_mb` 等 fact 只能作为一次性快照，不能表达运行时使用率计算口径。内存运行时状态必须从 `free -b` 或 `/proc/meminfo` 实时采集；Ansible fact 不用于覆盖该运行时值。

| 字段                      | 数据来源                     | 处理规则             | 必选性/降级规则                    |
| ------------------------- | ---------------------------- | -------------------- | ---------------------------------- |
| `memory.ram.total`        | `free -b` 或 `/proc/meminfo` | 十进制字节换算为 GB  | 必选；失败写 `meta.degraded`       |
| `memory.ram.used`         | `free -b` 或 `/proc/meminfo` | 十进制字节换算为 GB  | 必选；失败写 `meta.degraded`       |
| `memory.ram.used_percent` | 计算结果                     | `used / total * 100` | 必选；失败写 `meta.degraded`       |
| `memory.ram.unit`         | 换算规则                     | 固定为 `G`           | 必选；由换算规则生成               |
| `memory.swap.*`           | 同 RAM                       | 同样规则计算 swap    | 可选；无值写 `null`，不写 degraded |

#### 2.3.3 挂载点来源

挂载点是 `--runtime` 的核心采集项，整体不得视为可选。下表只把“文件系统不支持某项统计”作为条件缺失处理；不把告警判定所需字段设计成可选字段。

本工具包含 Ansible，应优先使用 Ansible fact `ansible_mounts` 采集挂载点信息。`ansible_mounts` 提供挂载点路径、源设备、文件系统类型、挂载选项、块设备统计、inode 统计和容量统计。

挂载点按来源属性分类，不维护文件系统类型黑名单：仅采集源设备为本地块设备（`/dev/*`，排除 `/dev/loop*`、`/dev/sr*`）的挂载点。网络存储的 `server:/path`、`//server/share`、`user@host:/path` 等来源，伪文件系统的 `tmpfs`、`overlay`、`proc` 等来源，以及光盘和回环设备因此天然被排除，未知或新增的网络文件系统类型也不会漏过。ZFS 的源为数据集名而非 `/dev` 路径，按本地文件系统例外保留。网络存储、光盘和伪文件系统挂载点不采集，也不参与 `storage_usage`、`inode_usage` 和 `storage_unwritable` 告警。

Linux VFS 层有 inode 概念，但不同文件系统对 inode 统计的支持程度不同。Ansible fact `ansible_mounts` 中的 `inode_available`/`inode_total`/`inode_used` 字段会根据底层文件系统自动提供或留空。对不支持 inode 统计的文件系统，这些字段可能为 `null` 或 0，此时 `inodes.total`、`inodes.used`、`inodes.used_percent` 写 `null`，不写 `meta.degraded`；对支持 inode 统计的文件系统，采集或计算失败才写 `meta.degraded`。

| 字段                           | 数据来源                                                                       | 处理规则                                                        | 必选性/降级规则                                                                                                           |
| ------------------------------ | ------------------------------------------------------------------------------ | --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `storage.mountpoint[].target`  | Ansible fact `ansible_mounts[].mount`                                          | 挂载点路径                                                      | 必选；失败写 `meta.degraded`                                                                                             |
| `source`                       | Ansible fact `ansible_mounts[].device`                                         | 源设备路径；`none` 视为有效值                                   | 必选；失败写 `null` 并写 `meta.degraded`                                                                                 |
| `filesystem`                   | Ansible fact `ansible_mounts[].fstype`                                         | 文件系统类型                                                    | 必选；失败写 `null` 并写 `meta.degraded`                                                                                 |
| `size.total` / `size.used`     | Ansible fact `ansible_mounts[].size_total`/`ansible_mounts[].size_available`   | `size_total - size_available = size_used`                       | 必选；失败写 `null` 并写 `meta.degraded`                                                                                 |
| `size.used_percent`            | 计算结果                                                                       | `used / total * 100`，用于 `storage_usage`                      | 必选；失败写 `null` 并写 `meta.degraded`，不得用 `0` 伪造无数据                                                           |
| `size.unit`                    | 换算规则                                                                       | 固定为 `G`                                                      | 必选；由换算规则生成                                                                                                      |
| `inodes.total` / `inodes.used` | Ansible fact `ansible_mounts[].inode_total`/`ansible_mounts[].inode_available` | inode 原始数量                                                  | 条件必选；文件系统不支持时写 `null` 且不写 `meta.degraded`，支持但采集失败时写 `meta.degraded`                            |
| `inodes.used_percent`          | 计算结果                                                                       | `used / total * 100`，用于 `inode_usage`                        | 条件必选；文件系统不支持时写 `null` 且不写 `meta.degraded`，支持但计算失败时写 `meta.degraded`                            |
| `writable`                     | mount options + 临时文件写入测试                                               | options 含 `rw` 且能创建并删除临时文件为 `true`，否则为 `false` | 必选；`false` 是有效检测结果并触发 `storage_unwritable`，不写 `meta.degraded`；仅检测流程本身无法完成时写 `meta.degraded` |

挂载点可写性测试必须实际写入一个小文件，文件内容为 `date +'%F %T'` 的输出；测试必须有单步操作超时。若挂载点空间连这个小文件都无法写入，则视为不可写，是正常业务检测结果，不是降级。

#### 2.3.4 RAID 健康状态来源

RAID 运行时采集必须明确回答三个问题：

1. **哪个 VD 异常**
2. **哪个 PD 异常**
3. **PD 是不是少了**

RAID 状态中的 `信息(xx)`、`告警(xx)`、`严重(xx)` 前缀是告警级别判断信号，不是普通描述文本。结构必须保留“级别”和“具体状态描述”两层语义。

采集结果字段：

- `state`：厂商原始状态字符串。
- `state_desc`：括号中具体状态的英文归一表达，例如 `normal`、`online`、`rebuild`、`degraded`、`offline`。

告警级别字段 `state_level` 只出现在告警分析结果 `warning.raid_status` 中，不属于采集结果字段：

- `info`：正常信息，不进入告警结果。
- `warning`：告警。
- `critical`：严重。

不使用额外的 `alert` 字段；告警分析时通过状态映射规则判断是否进入 `warning.raid_status`，并写入对应 `state_level`。

运行时 RAID 数据分为“采集结果”和“告警分析结果”两层。本节描述采集结果，告警分析结果在 `2.4 warning 数据来源` 中定义。

采集结果必须同时包含：

- VD 状态明细：用于识别哪个虚拟磁盘异常。
- PD 状态明细：用于识别哪个物理盘异常。
- 当前 RAID 盘数量：用于与历史静态采集结果对比。
- 当前直通盘数量：用于与历史静态采集结果对比。

三类信息不得互相替代：

- VD 异常说明某个虚拟磁盘处于异常状态，但不能替代 PD 数量变化判断。
- PD 异常说明某个物理盘状态异常，但不能替代整体 PD 数量是否减少的判断。
- PD 数量减少说明盘从系统视角消失，可能是掉盘、JBOD 盘被移除或单块 RAID0 盘故障；即使没有可解析的 VD 状态，也必须单独告警。
- 当前未检测到 RAID 卡不得直接生成 RAID 状态告警；很多机器本来就没有 RAID 卡。
- 不输出独立的控制器健康状态对象；控制器或背板变化只能通过硬件基线的盘数量变化间接发现。

VD 状态明细来源：

| 字段         | 数据来源       | 处理规则                   | 必选性/降级规则                                     |
| ------------ | -------------- | -------------------------- | --------------------------------------------------- |
| `controller` | RAID 厂商工具  | 阵列卡号                   | 条件必选；检测到 VD 时应有值                        |
| `vd`         | RAID 厂商工具  | 虚拟磁盘号                 | 必选；VD 明细必须有值                               |
| `state`      | RAID 厂商工具  | 厂商原始状态字符串         | 条件必选；厂商工具提供状态时保留原文，无值写 `null` |
| `state_desc` | 状态归一化规则 | 中文括号内容的英文归一表达 | 条件必选；有原始状态时应生成，无值写 `null`         |

PD 状态明细来源：

| 字段         | 数据来源       | 处理规则                   | 必选性/降级规则                                     |
| ------------ | -------------- | -------------------------- | --------------------------------------------------- |
| `controller` | RAID 厂商工具  | 阵列卡号                   | 条件必选；检测到 RAID PD 时应有值                   |
| `pd`         | RAID 厂商工具  | 物理磁盘号，例如 `252:0`   | 必选；PD 明细必须有值                               |
| `state`      | RAID 厂商工具  | 厂商原始状态字符串         | 条件必选；厂商工具提供状态时保留原文，无值写 `null` |
| `state_desc` | 状态归一化规则 | 中文括号内容的英文归一表达 | 条件必选；有原始状态时应生成，无值写 `null`         |

盘数量采集结果：

| 字段           | 数据来源         | 处理规则                       | 必选性/降级规则                              |
| -------------- | ---------------- | ------------------------------ | -------------------------------------------- |
| `count.raid`   | 当前静态采集结果 | 统计 `type == "raid"` 的盘数   | 必选；当前模式应采集时失败写 `meta.degraded` |
| `count.direct` | 当前静态采集结果 | 统计 `type == "direct"` 的盘数 | 必选；当前模式应采集时失败写 `meta.degraded` |

JBOD、单块 RAID0、无 VD 层级场景必须遵守：

- 不得因为没有 VD 就跳过 PD。
- 不得只依赖 VD 状态判断故障。
- 必须把 RAID 卡枚举出的 PD 计入 `count.raid`。
- 必须把由 `lsblk` 判定为直通的盘计入 `count.direct`。
- 若某块盘从历史结果中消失，即使没有 VD 状态异常，也必须在告警分析层通过 `pd_cnt_diffrent` 或 `direct_disk_cnt_diffrent` 反映出来。

##### RAID 状态映射规则

状态映射配置保存在模块目录 `etc/config.toml`，不得硬编码在 Python 模块中。映射按严重级别从高到低匹配；运行时告警通过状态级别判断告警级别：

- `信息` → `state_level = info`
- `告警` → `state_level = warning`
- `严重` → `state_level = critical`

VD 状态映射默认规则：

| 原始状态          | 中文状态             | `state_level` | `state_desc`       |
| ----------------- | -------------------- | ------------- | ------------------ |
| `Offline`         | `严重(离线)`         | `critical`    | `offline`          |
| `OfLn`            | `严重(离线)`         | `critical`    | `offline`          |
| `Impacted`        | `告警(条带化错误)`   | `warning`     | `stripe_error`     |
| `InterimRecovery` | `告警(尝试临时恢复)` | `warning`     | `interim_recovery` |
| `Rebuild`         | `告警(正在重建)`     | `warning`     | `rebuild`          |
| `Degraded`        | `告警(被降级)`       | `warning`     | `degraded`         |
| `Pdgd`            | `告警(部分降级)`     | `warning`     | `partial_degraded` |
| `Dgrd`            | `告警(被降级)`       | `warning`     | `degraded`         |
| `Optimal`         | `信息(正常)`         | `info`        | `normal`           |
| `OK`              | `信息(正常)`         | `info`        | `normal`           |
| `Optl`            | `信息(正常)`         | `info`        | `normal`           |
| `Online`          | `信息(在线)`         | `info`        | `online`           |

PD 状态映射默认规则：

| 原始状态             | 中文状态                   | `state_level` | `state_desc`        |
| -------------------- | -------------------------- | ------------- | ------------------- |
| `Offln`              | `严重(离线)`               | `critical`    | `offline`           |
| `Failed`             | `严重(损坏)`               | `critical`    | `failed`            |
| `Offline`            | `严重(离线)`               | `critical`    | `offline`           |
| `Unconfigured(bad)`  | `告警(已坏未使用)`         | `warning`     | `bad_unconfigured`  |
| `Rebuild`            | `告警(正在重建)`           | `warning`     | `rebuild`           |
| `Foreign`            | `告警(含阵列配置的待用盘)` | `warning`     | `foreign`           |
| `Rbld`               | `告警(正在重建)`           | `warning`     | `rebuild`           |
| `UBad`               | `告警(已坏未使用)`         | `warning`     | `bad_unconfigured`  |
| `DHS`                | `信息(热备盘)`             | `info`        | `hot_spare`         |
| `GHS`                | `信息(全局热备盘)`         | `info`        | `global_hot_spare`  |
| `Hot Spare`          | `信息(热备盘)`             | `info`        | `hot_spare`         |
| `Hotspare,Spundown`  | `信息(热备盘)`             | `info`        | `hot_spare`         |
| `JBOD`               | `信息(正常)`               | `info`        | `normal`            |
| `OK`                 | `信息(正常)`               | `info`        | `normal`            |
| `Online,SpunUp`      | `信息(在线)`               | `info`        | `online`            |
| `Online`             | `信息(在线)`               | `info`        | `online`            |
| `Onln`               | `信息(在线)`               | `info`        | `online`            |
| `Optimal`            | `信息(正常)`               | `info`        | `normal`            |
| `Raw`                | `信息(直通盘)`             | `info`        | `passthrough`       |
| `Ready`              | `信息(未配置Raid)`         | `info`        | `unconfigured`      |
| `Sntze`              | `信息(清洁状态)`           | `info`        | `clean`             |
| `UGood`              | `信息(未格式化待用)`       | `info`        | `unconfigured_good` |
| `Unconfigured(good)` | `信息(未格式化待用)`       | `info`        | `unconfigured_good` |

未命中的原始状态写：

```json
"state_level": "warning",
"state_desc": "unknown"
```

不得把未识别状态写成 `info`，避免 Zabbix 将未知状态误判为正常。

### 2.4 warning 数据来源

warning 是供 Zabbix 拆分并触发 trigger 的稳定结构化数据，不是自由文本。除 `raid_status` 和 `collection_degraded` 为数组外，其他已触发 warning 均为对象；未触发时为 `null`。

| 告警字段                   | 数据来源                                                      | 触发规则                                   | 触发值结构 |
| -------------------------- | ------------------------------------------------------------- | ------------------------------------------ | ---------- |
| `cpu_usage`                | `cpu.used_percent` 与阈值                                     | 使用率严格大于 `cpu_threshold`             | `{"value": number, "threshold": number, "targets": []}` |
| `memory_usage`             | `memory.ram.used_percent` 与阈值                              | 使用率严格大于 `memory_threshold`          | `{"value": number, "threshold": number, "targets": []}` |
| `storage_usage`            | 挂载点 `size.used_percent` 与阈值                             | 任一挂载点严格大于阈值                     | `{"value": number, "threshold": number, "targets": [string]}` |
| `inode_usage`              | 挂载点 `inodes.used_percent` 与阈值                           | 任一挂载点严格大于阈值                     | `{"value": number, "threshold": number, "targets": [string]}` |
| `storage_unwritable`       | 挂载点 `writable`                                             | 任一挂载点不可写                           | `{"targets": [string]}` |
| `pd_cnt_diffrent`          | 当前 RAID 盘数量与历史文件                                    | 数量不一致                                 | `{"original": number, "current": number}` |
| `direct_disk_cnt_diffrent` | 当前直通盘数量与历史文件                                      | 数量不一致                                 | `{"original": number, "current": number}` |
| `raid_status`              | VD/PD 采集结果中的 `state` / `state_desc`，按状态映射规则分析 | 映射结果为 `warning` 或 `critical`         | 异常 VD/PD 对象数组 |
| `cpu_model_changed`        | 当前 CPU 型号与历史文件                                       | 型号不一致                                 | `{"original": string, "current": string}` |
| `cpu_cnt_changed`          | 当前 CPU 插槽数与历史文件                                     | 数量不一致                                 | `{"original": number, "current": number}` |
| `memory_slot_cnt_changed`  | 当前内存条数与历史文件                                        | 数量不一致                                 | `{"original": number, "current": number}` |
| `memory_total_changed`     | 当前内存总容量与历史文件                                      | 总容量不一致                               | `{"original": number, "current": number, "unit": "G"}` |
| `collection_degraded`      | `meta.degraded`                                               | `meta.degraded` 非空                       | `[string]` |

`collection_degraded` 是 `meta.degraded` 的告警投影，两者内容一致：

- 无失败时：`meta.degraded = []`，`warning.collection_degraded = null`。
- 有失败时：`warning.collection_degraded` 为同一组稳定机器可读字符串数组。
- 可选字段缺失、字段不适用、当前模式不需要采集的字段，不进入 degraded，也不进入 `collection_degraded`。
- 静态模式没有 `warning` 字段，降级只在 `meta.degraded` 中暴露；runtime 模式同时写入 `warning.collection_degraded`。

### 2.5 meta 数据来源

| 字段             | 数据来源               | 处理规则                     |
| ---------------- | ---------------------- | ---------------------------- |
| `schema_version` | 固定配置               | 当前固定为 `3`               |
| `tool_version`   | 工具版本文件或构建信息 | 模块目录自身 release-note.md |
| `generated_at`   | 当前系统时间           | ISO 8601 格式，带时区        |
| `degraded`       | 采集失败事件汇总       | 去重后输出；不要求保持出现顺序 |

`meta.degraded` 元素必须使用稳定机器可读字符串。需求应至少覆盖以下主要项，允许实现扩展：

- `ansible_facts_collection_failed`
- `history_file_corrupted`
- `raid_tool_not_found`
- `raid_tool_timeout`
- `raid_tool_parse_failed`
- `required_field_collection_failed`

### 2.6 采集失败处理规则

- 单个字段采集失败不应导致整体退出。
- 采集失败字段应按字段语义置为 `null`；数组类型字段可置为空数组 `[]`。
- 必选或条件必选字段采集失败时写入 `meta.degraded`。
- 可选字段缺失、字段不适用、当前模式不需要采集的字段，不写 `meta.degraded`。
- 字段值为 `null` 不自动等价于采集失败；是否 degraded 只看该字段在来源表中的必选性。
- 所有 degraded 事件都是采集失败告警事件；runtime 模式必须通过 `warning.collection_degraded` 暴露。
- 正常业务检测结果不写入 `meta.degraded`，例如 `writable: false`、RAID 状态归一化为 `degraded`/`failed`、盘数量变化告警、未检测到 RAID 卡。
- 致命错误，例如参数非法、配置文件缺失或解析失败、无法写 stdout、Python 环境缺失，应非零退出。
- RAID 工具缺失、超时、解析失败属于采集失败，必须写 degraded，并通过 runtime 的 `collection_degraded` 告警；不属于致命错误。
- 命令超时属于采集失败，必须写 degraded，并通过 runtime 的 `collection_degraded` 告警；不得无限阻塞。
- 历史文件不存在不是采集失败；历史文件损坏按历史文件不存在处理，不崩溃。

---

## 3. 输出数据契约

### 3.1 通用输出约定

- stdout 必须是纯 JSON。
- 所有模式默认包含 `meta`。
- 字段缺失时按 schema 补 `null`；数组类型字段可补为空数组 `[]`。输出中禁止用空字符串 `""` 表示缺值。
- runtime warning 下所有已定义键恒在，未触发时值为 `null`。
- 落盘文件和 stdout 输出结构保持一致。
- dict 和 list 都排序后落盘和输出：dict 按 key 使用 Python 默认排序，list 元素按 canonical JSON 字符串排序，保证元素顺序不影响业务语义和比较结果。
- 去重时忽略 `meta.generated_at`。

### 3.2 `meta` 字段结构

```json
"meta": {
  "schema_version": 3,
  "tool_version": "1.2.3",
  "generated_at": "2026-12-12T10:00:00+08:00",
  "degraded": []
}
```

字段含义：

- `schema_version`：后端据此选择解析规则。
- `tool_version`：用于版本升级和故障排查。
- `generated_at`：用于判断数据新鲜度。
- `degraded`：用于标识采集失败项；非空时后端不能把空结果理解为“无异常”。

### 3.3 静态模式输出结构

静态模式输出包含：

- `meta`
- 系统与产品信息字段
- `cpu`
- `memory`
- `storage`
- `contract_no`
- `location`

静态模式不包含 `warning`。

#### 3.3.1 默认静态输出：无 RAID 卡 / 虚拟机

```json
{
  "contract_no": "V-3",
  "cpu": {
    "cpu_cnt": 1,
    "cpu_model": "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz"
  },
  "location": null,
  "machine_architecture": "x86_64",
  "machine_type": "vm",
  "manufacturer": "VMware, Inc.",
  "memory": [
    {
      "locator": "RAM slot #0",
      "size": 16,
      "type": "DDR4",
      "unit": "G"
    },
    {
      "locator": "RAM slot #1",
      "size": 16,
      "type": "DDR4",
      "unit": "G"
    }
  ],
  "meta": {
    "degraded": [],
    "generated_at": "2026-12-12T09:00:00+08:00",
    "schema_version": 3,
    "tool_version": "1.2.3"
  },
  "os_distribution": "AlmaLinux",
  "os_distribution_file_path": "/etc/os-release",
  "os_distribution_file_variety": "RedHat",
  "os_distribution_major_version": "8",
  "os_distribution_release": "8.10 (Cerulean Leopard)",
  "os_distribution_version": "8.10",
  "os_kernel": "4.18.0-553.el8_10.x86_64",
  "os_pkg_mgr": "dnf",
  "os_service_mgr": "systemd",
  "product_name": "VMware Virtual Platform",
  "sn": "VMware-42 1b 4a 43 16 92 e6 5b-e9 1e 6b cb 64 35 9e 91",
  "storage": [
    {
      "ctl_no": null,
      "enc": null,
      "interface": "SCSI",
      "model": "Virtual disk",
      "serial": null,
      "size": 0.12,
      "slot": null,
      "type": "direct",
      "unit": "T",
      "wwn": null
    },
    {
      "ctl_no": null,
      "enc": null,
      "interface": "SCSI",
      "model": "Virtual disk",
      "serial": null,
      "size": 1,
      "slot": null,
      "type": "direct",
      "unit": "T",
      "wwn": null
    }
  ]
}
```

#### 3.3.2 默认静态输出：物理机 + LSI/MegaRAID

```json
{
  "contract_no": "C-1001",
  "cpu": {
    "cpu_cnt": 2,
    "cpu_model": "Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz"
  },
  "location": "rack01-u12",
  "machine_architecture": "x86_64",
  "machine_type": "pm",
  "manufacturer": "Dell Inc.",
  "memory": [
    {
      "locator": "DIMM_A1",
      "size": 32,
      "type": "DDR4",
      "unit": "G"
    },
    {
      "locator": "DIMM_B1",
      "size": 32,
      "type": "DDR4",
      "unit": "G"
    }
  ],
  "meta": {
    "degraded": [],
    "generated_at": "2026-12-12T09:30:00+08:00",
    "schema_version": 3,
    "tool_version": "1.2.3"
  },
  "os_distribution": "RedHatEnterpriseLinux",
  "os_distribution_file_path": "/etc/os-release",
  "os_distribution_file_variety": "RedHat",
  "os_distribution_major_version": "8",
  "os_distribution_release": "8.6 (Ootpa)",
  "os_distribution_version": "8.6",
  "os_kernel": "4.18.0-425.el8.x86_64",
  "os_pkg_mgr": "dnf",
  "os_service_mgr": "systemd",
  "product_name": "PowerEdge R740",
  "sn": "ABCDEFG2",
  "storage": [
    {
      "ctl_no": null,
      "enc": null,
      "interface": "SATA",
      "model": "INTEL SSDSC2BB",
      "serial": "SERIAL_X",
      "size": 0.45,
      "slot": null,
      "type": "direct",
      "unit": "T",
      "wwn": null
    },
    {
      "ctl_no": 0,
      "enc": 252,
      "interface": "SAS",
      "model": "ST600MM0088",
      "serial": "PD_SERIAL_0",
      "size": 0.55,
      "slot": 0,
      "type": "raid",
      "unit": "T",
      "wwn": "5000C500XXXXXXX0"
    },
    {
      "ctl_no": 0,
      "enc": 252,
      "interface": "SAS",
      "model": "ST600MM0088",
      "serial": "PD_SERIAL_1",
      "size": 0.55,
      "slot": 1,
      "type": "raid",
      "unit": "T",
      "wwn": "5000C500XXXXXXX1"
    }
  ]
}
```

### 3.4 runtime 模式输出结构

runtime 输出包含：

- `meta`
- `cpu`
- `memory`
- `storage`
- `warning`

#### 3.4.1 runtime 输出：无告警

```json
{
  "cpu": {
    "iowait_percent": 0.56,
    "used_percent": 12.34
  },
  "memory": {
    "ram": {
      "total": 32.0,
      "unit": "G",
      "used": 8.4,
      "used_percent": 26.25
    },
    "swap": {
      "total": 4.0,
      "unit": "G",
      "used": 0.0,
      "used_percent": 0.0
    }
  },
  "meta": {
    "degraded": [],
    "generated_at": "2026-12-12T10:00:00+08:00",
    "schema_version": 3,
    "tool_version": "1.2.3"
  },
  "storage": {
    "mountpoint": [
      {
        "filesystem": "xfs",
        "inodes": {
          "total": 51200000,
          "used": 123456,
          "used_percent": 0.24
        },
        "size": {
          "total": 100.0,
          "unit": "G",
          "used": 42.3,
          "used_percent": 42.3
        },
        "source": "/dev/mapper/rl-root",
        "target": "/",
        "writable": true
      }
    ],
    "raid": [],
    "count": {
      "direct": 1,
      "raid": 0
    }
  },
  "warning": {
    "collection_degraded": null,
    "cpu_cnt_changed": null,
    "cpu_model_changed": null,
    "cpu_usage": null,
    "direct_disk_cnt_diffrent": null,
    "inode_usage": null,
    "memory_slot_cnt_changed": null,
    "memory_total_changed": null,
    "memory_usage": null,
    "pd_cnt_diffrent": null,
    "raid_status": null,
    "storage_unwritable": null,
    "storage_usage": null
  }
}
```

#### 3.4.2 runtime 输出：带 RAID 卡且存在异常

```json
{
  "cpu": {
    "iowait_percent": 1.23,
    "used_percent": 68.42
  },
  "memory": {
    "ram": {
      "total": 128.0,
      "unit": "G",
      "used": 70.25,
      "used_percent": 54.88
    },
    "swap": {
      "total": 4.0,
      "unit": "G",
      "used": 0.0,
      "used_percent": 0.0
    }
  },
  "meta": {
    "degraded": [],
    "generated_at": "2026-12-12T10:05:00+08:00",
    "schema_version": 3,
    "tool_version": "1.2.3"
  },
  "storage": {
    "mountpoint": [
      {
        "filesystem": "xfs",
        "inodes": {
          "total": 104857600,
          "used": 234567,
          "used_percent": 0.22
        },
        "size": {
          "total": 200.0,
          "unit": "G",
          "used": 80.5,
          "used_percent": 40.25
        },
        "source": "/dev/sda2",
        "target": "/",
        "writable": true
      }
    ],
    "raid": [
      {
        "controller": 0,
        "pd": "252:1",
        "state": "Rbld",
        "state_desc": "rebuild"
      },
      {
        "controller": 0,
        "vd": "0",
        "state": "Degraded",
        "state_desc": "degraded"
      }
    ],
    "count": {
      "direct": 1,
      "raid": 1
    }
  },
  "warning": {
    "collection_degraded": null,
    "cpu_cnt_changed": null,
    "cpu_model_changed": null,
    "cpu_usage": null,
    "direct_disk_cnt_diffrent": null,
    "inode_usage": null,
    "memory_slot_cnt_changed": null,
    "memory_total_changed": null,
    "memory_usage": null,
    "pd_cnt_diffrent": null,
    "raid_status": [
      {
        "controller": 0,
        "pd": "252:1",
        "state": "Rbld",
        "state_desc": "rebuild",
        "state_level": "warning"
      },
      {
        "controller": 0,
        "vd": "0",
        "state": "Degraded",
        "state_desc": "degraded",
        "state_level": "warning"
      }
    ],
    "storage_unwritable": null,
    "storage_usage": null
  }
}
```

#### 3.4.3 runtime 输出：告警对象示例

```json
{
  "warning": {
    "collection_degraded": [
      "raid_tool_not_found"
    ],
    "cpu_cnt_changed": {
      "original": 2,
      "current": 1
    },
    "cpu_model_changed": {
      "original": "Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz",
      "current": "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz"
    },
    "cpu_usage": {
      "value": 92.5,
      "threshold": 90,
      "targets": []
    },
    "direct_disk_cnt_diffrent": {
      "original": 1,
      "current": 0
    },
    "inode_usage": {
      "value": 95.0,
      "threshold": 90,
      "targets": ["/"]
    },
    "memory_slot_cnt_changed": {
      "original": 8,
      "current": 6
    },
    "memory_total_changed": {
      "original": 128,
      "current": 96,
      "unit": "G"
    },
    "memory_usage": {
      "value": 91.2,
      "threshold": 90,
      "targets": []
    },
    "pd_cnt_diffrent": {
      "original": 3,
      "current": 2
    },
    "raid_status": [
      {
        "controller": 0,
        "pd": "252:1",
        "state": "Rbld",
        "state_desc": "rebuild",
        "state_level": "warning"
      },
      {
        "controller": 0,
        "vd": "0",
        "state": "Degraded",
        "state_desc": "degraded",
        "state_level": "warning"
      }
    ],
    "storage_unwritable": {
      "targets": ["/var", "/data"]
    },
    "storage_usage": {
      "value": 95.0,
      "threshold": 90,
      "targets": ["/", "/var"]
    }
  }
}
```

### 3.5 warning 字段结构

warning 下的所有已定义键必须恒在，未触发时值为 `null`。不得按触发情况增删键，以保证输出 schema 稳定，便于 Zabbix 建立固定 JSON 采集项并拆分字段。

必须恒在的键包括：

- `cpu_usage`
- `memory_usage`
- `storage_usage`
- `inode_usage`
- `storage_unwritable`
- `pd_cnt_diffrent`
- `direct_disk_cnt_diffrent`
- `raid_status`
- `cpu_model_changed`
- `cpu_cnt_changed`
- `memory_slot_cnt_changed`
- `memory_total_changed`
- `collection_degraded`

---

## 4. 功能需求

### 4.1 命令行参数

工具必须支持：

| 参数                          | 含义                              | 默认值                               |
| ----------------------------- | --------------------------------- | ------------------------------------ |
| `--contract_no <v>`           | 指定合同号                        | 空；未指定时从历史结果继承           |
| `--location <v>`              | 指定机器位置                      | 空；未指定时从历史结果继承           |
| `--sn <v>`                    | 手动指定序列号                    | 空；未指定时自动探测或从历史结果继承 |
| `--runtime`                   | 进入运行时监控模式                | 关闭                                 |
| `--cpu_threshold <0-100>`     | CPU 使用率告警阈值                | 配置文件默认值                       |
| `--memory_threshold <0-100>`  | 内存使用率告警阈值                | 配置文件默认值                       |
| `--storage_threshold <0-100>` | 挂载点容量 / inode 使用率告警阈值 | 配置文件默认值                       |
| `--help`                      | 显示帮助信息并退出                | 无                                   |

阈值要求：

- 必须是整数。
- 范围为 `0-100`。
- 非法值应非零退出。
- `--contract_no`、`--location`、`--sn` 不能与 `--runtime` 同时使用。
- 阈值参数只能与 `--runtime` 同时使用；静态模式使用阈值参数应非零退出。
- 参数组合校验由命令行解析器统一处理。

CLI 使用 Python 标准库 `argparse`，结合已有 `argcomplete` 和自定义参数类型校验实现；不新增第三方 CLI 依赖。

### 4.2 静态资产采集

工具必须采集并输出：

- 系统与产品信息
- CPU 信息
- 内存信息
- 存储信息
- 合同号
- 位置

静态采集失败时：

- 单字段失败不能导致整体失败。
- 失败项写入 `meta.degraded`。
- 静态模式不输出 `warning`。

### 4.3 运行时监控

`--runtime` 模式必须采集：

- CPU 使用率
- 内存使用率
- 挂载点使用率
- 挂载点可写性
- RAID 健康状态

约束：

- runtime 模式必须读取 `/var/log/tsc/tsc_iaas_info/tsc_iaas_info.json` 作为硬件变化对比基线。
- 历史文件不存在时跳过硬件变化告警，不报错。
- 历史文件损坏时按历史文件不存在处理。
- runtime 模式不应执行静态资产落盘。
- runtime 输出必须是纯 JSON。
- runtime 模式必须将 `meta.degraded` 投影到 `warning.collection_degraded`。

### 4.4 RAID 检测与健康采集

工具必须支持以下 RAID 类型：

- LSI / MegaRAID
- Adaptec
- SAS3
- SAS2
- HiRAID
- 直通盘 / direct

要求：

- 检测 RAID 卡时应同时检查硬件证据和管理工具是否存在。
- 检测到 SAS3 IR 卡时，应优先使用 SAS3 通道，避免重复走 LSI 通道。
- 未检测到 RAID 卡时不告警。
- 有明确 RAID/HBA 硬件证据但工具缺失、超时或解析失败时，写 degraded，并通过 runtime 的 `collection_degraded` 告警。
- RAID 健康对象只区分 VD、PD；不输出独立 CTL/控制器健康对象。
- 正常对象只进入 `storage.raid`。
- 异常对象进入 `storage.raid` 和 `warning.raid_status`。
- RAID 工具失败不进入 `warning.raid_status`，进入 degraded 和 `collection_degraded`。
- 控制器或背板变化只能通过历史盘数量变化 `pd_cnt_diffrent` 间接反映。

### 4.5 告警生成规则

工具必须生成以下告警：

- CPU 使用率超阈值告警
- 内存使用率超阈值告警
- 挂载点容量超阈值告警
- inode 使用率超阈值告警
- 挂载点不可写告警
- RAID 状态异常告警
- 硬件变化告警
- 采集降级告警

告警规则：

- warning 下所有已定义键恒在。
- 未触发时为 `null`。
- 异常 VD/PD 对象放入 `warning.raid_status`。
- 所有 degraded 事件放入 `warning.collection_degraded`。
- 严格大于阈值才触发阈值类告警。

### 4.6 落盘与历史数据管理

静态模式必须：

- 向 stdout 输出 JSON。
- 写入 Unix 秒级时间戳文件：

```text
/var/log/tsc/tsc_iaas_info/tsc_iaas_info-${timestamp}.json
```

- 更新软链接：

```text
/var/log/tsc/tsc_iaas_info/tsc_iaas_info.json
```

- 使用等价语义去重：
  - 将当前文件与上一份静态 JSON 文件分别解析为 Python `dict`。
  - 深拷贝两份对象，并删除两份对象中的 `meta.generated_at`。
  - 递归排序 dict 和 list：dict 按 key 使用 Python 默认排序，list 元素按 canonical JSON 字符串排序，保证元素顺序不影响业务语义和比较结果。
  - 以 `json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))` 生成规范化 JSON 字符串。
  - 比较两个规范化字符串：
    - 字符串相同：判定为语义相同，最终只保留一份等价内容。
    - 字符串不同：判定为语义不同，保留两份时间戳文件；旧文件继续作为 runtime 硬件变化对比基线。
  - `null`、`true`、`false`、整数、浮点数和字符串必须按 JSON 类型区分；例如 `1`、`1.0`、`"1"` 不得视为相同。

runtime 模式必须：

- 读取 `/var/log/tsc/tsc_iaas_info/tsc_iaas_info.json` 作为历史基线。
- 历史文件不存在时不报错，只跳过硬件变化告警。
- 历史文件损坏时按历史文件不存在处理。
- 不覆盖静态资产历史文件。

Ansible fact 管理：

- fact 归档路径为 `/var/log/tsc/tsc_iaas_info/facts_<epoch>.json`。
- `<epoch>` 为 Unix 秒级时间戳。
- 每次 fact 采集成功新增一份归档。
- 不设置固定 `current.json`。
- 保留最近 180 份；超过时按文件名中的 epoch 数字删除最旧归档。
- fact 采集失败不写归档，写 degraded，并通过 runtime 的 `collection_degraded` 告警。

RAID 命令输出归档：

- 每次 RAID 采集（检测到 RAID 卡且厂商工具可用时）新增一份 `raid_<epoch>.txt`，与 fact 归档同目录。
- `<epoch>` 为 Unix 秒级时间戳；同一秒内多次采集顺延到下一个可用 epoch，不覆盖已有归档。
- 文件为纯文本，按执行顺序记录每条厂商命令（控制器枚举命令与各控制器的详情命令）及其原始输出。
- 输出无法识别或解析失败时，保留原始输出并追加 `ERROR:` 行。
- 命令执行失败（超时、非零退出、工具不可用）时，该命令只记录 `ERROR:` 行。
- 静态模式和 runtime 模式均归档；RAID 归档与静态资产 JSON 的落盘方式无关。
- 不做内容变化判断、不做去重；即使本次输出与上次完全相同，也新增一份归档。
- 保留最近 180 份，与 fact 归档共用保留份数；超过时按文件名中的 epoch 数字删除最旧归档。
- 未检测到 RAID 卡或没有执行任何厂商命令时不写归档。
- 归档写入失败只记日志，不写 degraded，不影响采集结果。

---

## 5. 非功能需求

### 5.1 异常与降级处理

- 单字段采集失败不能导致整体失败。
- 必选或条件必选字段采集失败必须写入 `meta.degraded`。
- runtime 模式所有 degraded 事件必须写入 `warning.collection_degraded`。
- 参数错误必须非零退出。
- 配置文件缺失或解析失败必须非零退出。
- RAID 工具缺失、超时、解析失败必须写 degraded，并通过 runtime 的 `collection_degraded` 告警；不崩溃。
- 命令超时必须写 degraded，并通过 runtime 的 `collection_degraded` 告警；不无限阻塞。
- 历史文件损坏按历史文件不存在处理，不崩溃。
- 当前未检测到 RAID 卡不是降级，也不是告警。

### 5.2 兼容性要求

- 操作系统：Linux，包括但不限于 CentOS / RHEL / AlmaLinux / Ubuntu。
- 架构：x86_64。
- Python：通过 `source /home/tsc/tsc_profile` 激活的 Python 环境。
- 依赖库：`jsonschema`、`tomlkit` 等现有依赖；不新增 CLI 第三方依赖。
- 外部命令：
  - `lspci`
  - `lsmod`
  - `lsblk`
  - `free`
  - `df`
  - `findmnt`
  - `arcconf`
  - `sas3ircu`
  - `sas2ircu`
  - `storcli` / `storcli64`

### 5.3 性能与超时

- CPU 使用率必须采用 1 秒间隔的两次采样。
- 同一次 runtime 采集中，不应重复采集相同数据。
- 配置文件 `timeouts.command_seconds` 表示单步操作超时时间，不是全流程总超时。
- 单步操作默认超时为 30 秒。
- 所有外部命令和 RAID 厂商工具必须设置单步超时。
- 单次采集不得无限阻塞。

### 5.4 安全与输出稳定性

- stdout 必须是纯 JSON。
- 日志、错误和调试信息必须写 stderr。
- 不输出密码、密钥等敏感信息。
- JSON 字段类型必须稳定。
- 输出结构升级时必须更新 `schema_version`。
- warning 值必须是 Zabbix 可拆分的稳定结构化数据，不使用自由文本。

---

## 6. 验收标准

### 6.1 静态模式验收

- 输出必须包含 `meta`。
- 输出必须包含 CPU、内存、OS、SN、厂商、机器类型、存储字段。
- 虚拟机场景 `machine_type` 应为 `vm`。
- 虚拟磁盘应标记为 `type: "direct"`。
- JBOD 盘应标记为 `type: "raid"`。
- 物理机 RAID 盘应标记为 `type: "raid"`。
- 合同号和位置参数必须生效。
- 输出 JSON 必须落盘并更新软链接。
- 内容无变化时旧文件应被清理。
- 内容变化时旧文件应保留。
- 静态模式不输出 warning。

### 6.2 runtime 模式验收

- 输出必须包含 `meta`、`cpu`、`memory`、`storage`、`warning`。
- `cpu.used_percent` 与 `cpu.iowait_percent` 必须为数值。
- `storage.mountpoint` 字段必须完整。
- warning 下所有 13 个已定义键必须恒在。
- 未触发的 warning 值必须为 `null`。
- 严格超阈值时必须生成对应告警。
- 挂载点不可写时必须生成 `storage_unwritable`。
- `meta.degraded` 非空时 `warning.collection_degraded` 必须包含相同字符串数组。

### 6.3 RAID 场景验收

- 带 LSI/MegaRAID 卡时，可识别 PD、VD 状态。
- 带 Adaptec 卡时，可识别 PD、VD 状态。
- 带 SAS3 卡时，可识别 PD、IR Volume 状态；检测到 SAS3 IR 卡时不重复采集 LSI 通道。
- 带 SAS2 卡时，可识别 PD 健康状态。
- 无 RAID 卡时，`storage.raid` 为空数组，且不生成 RAID 告警。
- 正常 VD/PD 对象不得进入 `warning.raid_status`。
- 异常 VD/PD 对象必须进入 `storage.raid` 和 `warning.raid_status`。
- RAID 工具缺失、超时、解析失败必须进入 `meta.degraded` 和 `warning.collection_degraded`。
- 当前未检测到 RAID 卡不得推断控制器故障。

### 6.4 降级场景验收

- 采集失败必须写入 `meta.degraded`。
- runtime 模式采集失败必须写入 `warning.collection_degraded`。
- 历史文件不存在时 runtime 不报错。
- 历史文件损坏时 runtime 不崩溃。
- RAID 工具缺失时 runtime 不崩溃，但必须产生 `collection_degraded`。
- 命令超时不无限阻塞，并通过 runtime 告警暴露。
- 未检测到 RAID 卡不是降级。

### 6.5 落盘与历史数据验收

- 静态模式必须生成 Unix 秒级时间戳文件。
- 静态模式必须更新 `/var/log/tsc/tsc_iaas_info/tsc_iaas_info.json` 软链接。
- 去重时必须忽略 `meta.generated_at`。
- dict 和 list 都必须排序后落盘。
- 数组元素顺序变化不应导致语义去重判定为不同。
- 历史文件保留时可用于 runtime 硬件变化对比。
- runtime 不应覆盖静态资产历史文件。
- fact 归档写入 `/var/log/tsc/tsc_iaas_info/facts_<epoch>.json`。
- fact 归档保留最近 180 份，按 epoch 轮转。
- RAID 厂商命令输出归档写入 `/var/log/tsc/tsc_iaas_info/raid_<epoch>.txt`，纯文本、不去重，保留最近 180 份。
