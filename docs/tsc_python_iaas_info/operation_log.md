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
- **pytest、mypy、pylint、black 未运行**：操作环境不能启动子进程，也无法调用 `C:\ProgramData\chocolatey\bin\python3.14.exe`。

## 5. 待办

- 本地运行：`set PYTHONPATH=src`，然后 `python3.14.exe -m pytest -ra --cov`，并修正失败项
- 旧版本落盘的静态历史文件没有 `type` 字段，首次运行前清理 `/var/log/tsc/tsc_iaas_info/` 下旧文件或重新采集
- `persist_static` 同一秒内两次不同内容会覆盖同一文件
- 需求方确认：`manufacturer` 来源、内存 MB 按 1024 换算、Python ≥ 3.13 与 tsc_profile 是否一致
