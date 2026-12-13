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
- 已修复：网络存储、光盘、伪文件系统和 `/dev/loop*` 挂载点不再采集，也不再参与 `storage_usage`、`inode_usage`、`storage_unwritable` 告警。

## 9. 2026-12-12 参数验证与挂载点过滤

| 文件 | 改动 |
|---|---|
| `services/runtime_collector.py` | 新增 `_is_local_mount`：按挂载点来源属性分类，只保留 `/dev/*` 本地块设备（排除 `/dev/loop*`、`/dev/sr*`），ZFS 数据集来源作为本地例外保留；网络存储的 `server:/path`、`//server/share`、`user@host:/path` 等来源，伪文件系统的 `tmpfs`、`overlay`、`proc` 等来源均天然排除，不依赖文件系统类型黑名单。被排除的挂载点不进入 `storage.mountpoint`，也不产生容量、inode、可写性告警；全部挂载点都被过滤时视为正常空结果，不写 `meta.degraded` |
| `services/persistence.py` | 新增 `static_link(log_dir)`，`persist_static` 统一使用该函数生成稳定软链接路径 |
| `services/collector_app.py` | `_history` 改为读取 `static_link(self.log_dir)`，不再固定读取生产默认路径，历史基线可随 `log_dir` 注入 |
| `tests/unit/test_runtime_collector.py` | 新增网络/光盘/伪文件系统/loop 过滤用例，以及“全部过滤不算降级”用例 |
| `tests/unit/test_collector_app.py` | 新增端到端过滤用例（nfs4、iso9660、loop 挂载点既不采集也不告警）；新增历史基线跟随 `app.log_dir` 的回归用例 |
| `docs/tsc_python_iaas_info/requirements.md` | 2.3.3 明确网络存储、光盘、伪文件系统、loop 挂载点不采集、不告警 |

CLI 参数逐项验证结果：

- `--help`、默认静态落盘、`--stdout` 不落盘、`--pretty` 格式化均正常。
- `--contract_no`、`--location`、`--sn` 覆盖生效；空串和纯空白参数以退出码 2 拒绝。
- 黑名单 SN（含前后空格）以退出码 2 拒绝并输出 `error: sn is in blacklist`。
- `--runtime` 正常输出；三个阈值参数生效，`0/30/15` 产生 CPU/内存/存储告警，`100/100/100` 不产生阈值告警。
- `--runtime` 与元数据参数组合、非 runtime 使用阈值、阈值越界或非整数均以退出码 2 拒绝。
- 过滤后在当前主机实测：`storage.mountpoint` 仅保留 `/boot`、`/`、`/home`；`storage_usage`、`inode_usage`、`storage_unwritable` 均为 `null`。

质量门禁：139 passed，覆盖率 89.97%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过。

## 10. 2026-12-13 ADR 复核与 Python 侧落地

| 文件 | 改动 |
|---|---|
| `etc/config.toml` | `[raid.vd_states.X]`/`[raid.pd_states.X]` 精确表改为 `[[raid.state_rules]]` 穷举别名表；补齐旧 state_map 覆盖的 Critical/Removed/Absent/Not Present/Dead/Fault/Error/Block/Bad/Copyback/Reconstruct/Foreign(VD) 等状态 |
| `config/settings.py` | `Config.state_rules` 单一索引；加载时展开别名、strip+lower、重复别名 fatal、level 校验 |
| `raid/models.py` | `map_state` 改为 `normalize_state`，VD/PD 共用；未命中 unknown/warning |
| `services/collector_app.py` | PD/VD 健康对象统一调用 `normalize_state` |
| `pyproject.toml` / `files/requirements.in` / `files/requirements.txt` | 移除未使用的 jsonschema 及传递依赖；版本 1.0.0 |
| `README.md` / `README-zh_CN.md` | name 改为 `iaas_info`，usage 改为 `tsc --iaas_info`；新增中文 README |
| `fixtures/vendor/sas3/display_real_format.txt` | synthetic 真实格式 fixture（`Size (in MB)` + `2:0`），待真实回显替换 |
| `docs/.../parity-checklist.md` | 新增迁移 parity 清单，未清零不得删除旧模块 |
| `docs/.../GLOSSARY.md` | 新增本地存储/网络存储/光盘挂载点术语 |
| `build-tsc_tools/adr/ADR-0002`、`ADR-0003` | 记录 RAID 解析取舍与 name 强制/去前缀决策；ADR-0001 标注被修订 |

质量门禁：152 passed，覆盖率 89.86%，mypy strict 43 文件无问题，pylint 10.00/10，black 43 文件通过。真机冒烟：runtime 仅采集 `/boot`、`/`、`/home`，告警全 null，`tool_version=1.0.0`。
## 11. 2026-12-13 RAID 命令输出归档

| 文件 | 改动 |
|---|---|
| `services/raid_archive.py` | 新增：`RaidArchive.write` 每次写 `raid_<epoch>.txt`（纯文本、不去重），按 epoch 数字轮转保留 180 份，OSError 只告警 |
| `raid/collector.py` | `Sinks` 增加 `output` 记录与 `record()`；`_collect_command`/`_list_controllers` 记录命令与原始输出（失败记 `ERROR:` 行）；`RaidCollector.output_text` |
| `services/collector_app.py` | `CollectorApp` 构造支持 `log_dir` 注入并持有 `RaidArchive`；静态/runtime 均在采集后写入归档 |
| `tests/unit/test_raid_archive.py` | 新增：不去重、轮转、非 epoch 文件豁免、空输出不落盘、写失败隔离 |
| `tests/unit/test_raid_collector.py` | 记录内容、跨次重置、超时/解析失败记录断言 |
| `tests/unit/test_collector_app.py` | 静态/runtime 归档端到端用例；raid 失败用例改为注入 `log_dir` 避免写生产目录 |
| `README.md` / `README-zh_CN.md` | 补充 RAID 原始输出归档说明（同目录、纯文本、不去重、180 份） |
| `docs/.../requirements.md` | "Ansible fact 管理"节与 6.5 验收新增 RAID 归档条款 |

## 12. 2026-12-14 需求裁决落地与验收

| 文件 | 改动 |
|---|---|
| `services/degradation.py` | 降级跟踪区分全局与字段级：`add` / `add_field` / `clear_field`，历史回填成功后可清除字段降级 |
| `services/static_collector.py` | `cpu_cnt` 改用 `lscpu Socket(s)`；空内存插槽不降级；历史回退文本统一 `normalize_text`；回填成功清除字段降级 |
| `services/collector_app.py` | runtime 输出新增 `storage.count`（raid/direct）；历史回填调用传入 tracker |
| `services/runtime_collector.py` | `source="none"` 视为本地有效挂载源，不再过滤 |
| `services/storage.py` | 无SN/WWN的 RAID 候选盘不再丢弃，输出 `type=raid` |
| `raid/collector.py` | 控制器枚举命令失败写入降级标识并记录 `ERROR:` 输出 |
| `cli.py` | 删除 `--pretty` / `--stdout`，静态 JSON 始终紧凑输出并落盘 |
| `etc/config.toml` | `Foreign` 从 bad_unconfigured 移出，独立映射为 `foreign` / warning |
| `tests/unit/*`、`tests/integration/*` | 同步更新 cpu_cnt、count、source=none、RAID 失败降级、无标识盘、Foreign 等测试；删除已移除参数用例 |
| `docs/.../requirements.md` | 命令名改 `--iaas_info`；manufacturer/cpu_cnt/内存换算口径修正；`storage.count` 与示例对齐；删除 `--stdout` 残留 |
| `docs/.../GLOSSARY.md` | 新增“模块名/命令名”“容量换算口径”术语 |
| `docs/adr/0001`、`0002`、`0003` | 新增手写 RAID 解析器、穷举状态别名表（无 jsonschema）、命令名去前缀三项决策 |
| `docs/.../parity-checklist.md` | 6 项清零：真实回显（LSI/Adaptec/SAS3 真机，HiRAID 官网）、依赖下限、RAG 去重、回迁确认 |
| `docs/.../implementation_status.md` | 增加模块边界声明与本轮完成记录 |
| `packaging/rpm/nfpm.yaml.tmpl` / `README.md` | 依赖下限抬到 `tsc_tools >= 2.2.0`；删除已移除参数说明 |

验收：161 passed，覆盖率 91.09%，mypy strict 45 文件无问题，pylint 10.00/10，black 45 文件通过，`git diff --check` 通过。
