# tsc_python_iaas_info 操作记录

> 日期：2026-12-12
> 模块目录：`files/modules/tsc_python_iaas_info/`
> 进度与问题清单见同目录 `implementation_status.md`；本文只记录实际改动的文件。

## 1. 源码改动（`src/tsc_iaas_info/`）

| 文件 | 改动 |
|---|---|
| `raid/parsers.py` | storcli 改为按空白切列，Size 合并值与单位；修正 GB→TB 换算方向；SAS 按设备拆分记录并解析 IR volume 编号、serial、GUID、size、protocol；Adaptec 补 enc/slot、serial、size、interface，兼容 `857,375 MB`；HiRAID 表格遇分隔线结束、过滤垃圾行，并支持块输出中的 VD |
| `raid/collector.py` | 重写：枚举多控制器，支持 `storcli64`，统一降级标识 `raid_tool_not_found/timeout/parse_failed`，输出无法识别时写降级 |
| `services/storage.py` | lsblk 加 `-b` 并修正单位；跳过 `LOGICAL VOLUME`；`DISK_FIELDS` 补 `type`；新增 sysfs/PCI class 判定 `classify_system_disks`；未匹配候选盘的合并规则 |
| `services/warnings.py` | 无历史基线时跳过 CPU、内存、盘数量变化告警 |
| `services/runtime_collector.py` | `free` 失败回退 `/proc/meminfo`；`ansible_mounts` 缺失回退 `findmnt`+`statvfs`；可写性探测加超时；捕获 `CommandError` |
| `services/static_collector.py` | 系统字段先回退（DMI、os-release）再判断降级；`manufacturer` 优先 `ansible_system_vendor`；虚拟化 role 为 host 判为物理机；`cpu_cnt` 优先 `ansible_processor_count` |
| `services/collector_app.py` | PD 输出为 `enc:slot`；接入 PCI 分类；RAID 盘缺 `ctl_no` 写降级；`release-note.md` 增加模块根目录查找 |
| `cli.py` | 捕获 `ValueError`，stderr 输出 `error: ...`，退出码 2 |
| `etc/config.toml` | 新增 VD `normal`、PD `Missing` 状态映射 |
| `release-note.md`（新，模块根目录） | `Version=0.1.0` |

## 2. 测试改动（`tests/`）

- 修改：`unit/test_raid_parsers.py`、`unit/test_warnings.py`、`unit/test_static_collector.py`、`unit/test_runtime_collector.py`
- 新增：`unit/_fakes.py`、`unit/test_storage.py`、`unit/test_raid_collector.py`、`unit/test_persist_static.py`、`unit/test_cli.py`、`unit/test_collector_app.py`、`integration/test_cli_end_to_end.py`

## 3. 文档

- `docs/tsc_python_iaas_info/implementation_status.md`：完成度评估与各轮修复进度
- `docs/tsc_python_iaas_info/operation_log.md`：本文

## 4. 验证状态

- 解析器、PCI 分类与合并逻辑用仓库 fixture 和模拟数据在沙箱里手工验证过。
- 新增、修改的测试文件已确认语法可解析。
- 2026-12-12 收尾：在 Linux + CPython 3.13.16 环境实际运行了全部质量门禁。
  - `pytest -ra --cov`：95 passed，覆盖率 84.20%（阈值 80）。
  - `mypy`（strict，src + tests）：无问题。
  - `pylint src tests`：10.00/10。
  - `black --check src tests`：通过。

## 5. 2026-12-12 收尾改动

| 文件 | 改动 |
|---|---|
| `raid/collector.py` | 输出识别从 3 个关键字改为 RAID 表标记集合，合法的精简 storcli 输出不再被误判为解析失败 |
| `raid/parsers.py` | `storcli show all` 解析 `Drive /cN/eN/sN Device attributes` 块，按 enc/slot 回填 serial、wwn |
| `services/persistence.py` | 新增 `_target_for`：同一秒内不同内容顺延到下一个可用 epoch，不再覆盖硬件基线文件 |
| `services/static_collector.py` | SN 自动探测增加 DMI/sysfs 回退（product/board/chassis serial），黑名单命中跳过 |
| `release-note.md` | 第三行改为 `## Version=0.1.0`，与 `pyproject.toml` 一致 |
| 测试 | 新增 persist 同秒用例 2 个、LSI 身份字段用例 2 个、SN DMI 回退用例 2 个；修正测试对真实 `/sys`、`/proc/meminfo` 的隐式依赖；按 pylint 规范整理测试代码 |

## 6. 2026-12-12 requirements/GLOSSARY 复核改动

| 文件 | 改动 |
|---|---|
| `services/static_collector.py` | 新增 `apply_history_fallback`：2.2 通用优先级第 4 级“历史 JSON”落地；标量字段逐项回填，memory/storage 仅在本次为空时整体回填，并过滤不满足 schema 的历史记录；`os_distribution_file_path` 因必须写本次实际读取路径而不参与回填 |
| `services/collector_app.py` | 静态模式在必选字段检查之后、生成 `meta` 之前调用历史回填 |
| `raid/parsers.py` | storcli VD 首列 `DG/VD` 只取 `/` 后的 VD 编号，与需求示例 `"vd": "0"` 对齐 |
| `services/runtime_collector.py` | `_inode_block` 区分“文件系统不支持”（total 为 null/0，不降级）与“支持但采集/计算失败”（total 为正但 available 缺失或大于 total，写 `required_field_collection_failed`） |
| `services/persistence.py` | 落盘去重读取上一份文件失败时按不存在处理，损坏的历史文件不再导致 persist 抛异常 |
| 测试 | `test_collector_app.py` 新增历史回填、当前值优先、非法历史记录过滤 3 个用例；`test_runtime_collector.py` 新增 inode 不支持/缺失/不一致 3 个用例；`test_persist_static.py` 新增上一份文件损坏用例，并移除已废弃的 `history_document` 及其用例；`test_raid_parsers.py` 的 storcli VD 断言改为 `"0"` |

复核后质量门禁：118 passed，覆盖率 88.72%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过，`git diff --check` 无空白错误。

复核结论：`requirements.md` 与 `GLOSSARY.md` 的功能条款均已实现，无代码待办。

## 7. 2026-12-12 验收标准核对改动

| 文件 | 改动 |
|---|---|
| `raid/collector.py` | 硬件证据检测过滤 VMware/PVSCSI/virtio/qemu/xen/hyper-v/virtual 描述，虚拟机不再被误判为存在 RAID 卡并产生 `raid_tool_not_found` |
| `raid/parsers.py` | SAS VD 状态同时识别 `Status of volume`（SAS2/旧 SAS3）和 `Volume State`（新 SAS3 固件） |
| `etc/config.toml` | 新增 VD `Okay`、PD `Online,Spun Up` 的 info 映射，避免健康 SAS3/Adaptec 盘误报 |
| `services/facts.py` | fact 轮转只处理 `facts_<数字>.json`，日志目录中的其他 `facts_*.json` 不再导致轮转异常 |
| 测试 | 新增验收用例：静态 RAID 类型、runtime 健康/异常 RAID 告警边界、RAID 工具缺失/超时/解析失败投影、SAS3 独占通道与缺工具、虚拟 SAS 控制器不算证据、SAS2/SAS3 健康样例、SAS3 `Volume State`、健康状态映射、runtime 损坏历史、可写性探测超时、挂载点字段完整性、`generated_at` 时区、fact 轮转忽略非 epoch 文件、落盘去重容忍损坏的上一份文件 |

验收方式：逐条核对 requirements 6.1–6.5，并在当前 Linux 主机用真实 `ansible`、`lsblk`、`lspci`、`lsmod`、`free`、`findmnt` 做静态 + runtime 冒烟（临时日志目录）。冒烟发现并修复了 PVSCSI 误报；修复后静态与 runtime 的 `meta.degraded` 均为空，RAID 为空且无告警。

验收后质量门禁：135 passed，覆盖率 89.90%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过，`git diff --check` 无空白错误。

## 8. 待办

- 待现场验证：真实 LSI/Adaptec/SAS3/SAS2/HiRAID 卡与厂商工具输出；当前验证基于仓库 fixture 和模拟 runner。
- 已确认：`manufacturer` 优先标准 fact `ansible_system_vendor`；内存 MB 按 1024 换算。
- 已记录、暂不处理：HiRAID `show all` 不含 PD serial/WWN；按需求可选字段写 `null`，未增加逐盘查询。
- 运维提示：旧版本落盘的静态历史文件没有 `type` 字段，不会被历史回填采用；首次运行前清理 `/var/log/tsc/tsc_iaas_info/` 下旧文件或重新采集。
- 运维提示：只读 ISO 挂载点使用率天然为 100%，按需求会触发 `storage_usage` 和 `storage_unwritable`，可在 Zabbix 侧按挂载点过滤。
