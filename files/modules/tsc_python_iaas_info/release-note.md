# Release Note

## Version=1.0.0

1. feat(mount): 挂载点按来源属性分类，仅采集 `/dev/*` 本地块设备（排除 `/dev/loop*`、`/dev/sr*`），ZFS 数据集来源视为本地；网络存储、光盘、伪文件系统挂载点不采集、不告警，全部被过滤时不写降级。
2. refactor(raid): 状态归一改为 `[[raid.state_rules]]` 穷举别名表，VD/PD 共用 `normalize_state`（strip + casefold 精确匹配）；补齐旧 state_map 覆盖的 Critical/Removed/Absent/Dead/Fault/Error/Block/Bad/Copyback/Reconstruct 等状态；重复别名加载时报错；未命中仍为 unknown/warning。
3. chore(deps): 移除未使用的 jsonschema 依赖（模块 pyproject 与 requirements.in/txt）。
4. fix(persistence): 历史基线读取跟随 `CollectorApp.log_dir`，不再固定读取生产默认路径。
5. docs: 新增 README-zh_CN；README usage 改为 `tsc --iaas_info`（name 强制属性，去 tsc_ 前缀，随 tsc_tools 2.2.0 生效）；GLOSSARY 新增本地存储/网络存储/光盘挂载点术语；新增 parity-checklist 与 ADR-0002/0003。
6. test: 新增真实格式 SAS3 fixture（`Size (in MB)` + `2:0`，synthetic，待真实回显替换）、lsblk 人类单位/乱序用例、状态归一覆盖与重复别名用例。
7. feat(raid): RAID 厂商命令原始输出按次归档为 `raid_<epoch>.txt`（与 `facts_*.json` 同目录，纯文本、不去重），与 facts 共用 retention=180；命令失败或解析失败也保留原始输出与错误信息，归档写失败只告警、不中断采集。
8. fix(cpu): `cpu_cnt` 改用 `lscpu Socket(s)` 物理插槽数，物理机与虚拟机取同一项；不再使用逻辑 CPU 计数，也不再依赖 `ansible_processor_count`。
9. fix(static): `manufacturer` 优先 `ansible_system_vendor`；内存 MB→GB 明确按 1024 换算；历史回退的 locator/type/model/serial/wwn/interface 统一走 `normalize_text`；历史回填成功后清除对应字段降级；空内存插槽不再写降级。
10. fix(raid): 控制器枚举命令失败写入降级标识；无 SN/WWN 的 RAID 候选盘不再静默丢弃，输出 `type=raid`；`Foreign` 从 `bad_unconfigured` 移出，独立映射 `state_desc: foreign`（warning）。
11. fix(runtime): `source="none"` 视为本地有效挂载源；runtime 输出新增 `storage.count`（`raid` / `direct`）。
12. feat(cli): 删除 `--pretty` / `--stdout`；静态 JSON 始终紧凑输出并落盘。
13. docs: 新增 `docs/adr/0001`（手写 RAID 解析器）、`0002`（穷举状态别名表，不引入 jsonschema）、`0003`（命令名去前缀、不保留旧命令）；GLOSSARY 增补“模块名/命令名”“容量换算口径”；parity 清单按真实回显与同步发布口径清零；implementation_status 增加模块边界声明。
14. note: breaking changes——命令名 `--iaas_info`、删除 `--pretty`/`--stdout`、`cpu_cnt` 改为物理插槽数；需 tsc_tools >= 2.2.0 与 tsc_python 1.0.0 同步发布。

## Version=0.1.0

1. feat(static): 完成 Linux 静态资产采集——以 Ansible fact 为主（归档 `facts_<epoch>.json`，保留最近 180 份），DMI/sysfs/os-release 回退；输出 CPU、内存、OS、厂商、机器类型、SN 与存储字段；SN 按命令行、历史 JSON、Ansible fact、DMI 优先级处理并支持黑名单；合同号/位置支持命令行与历史继承。
2. feat(storage): 实现 lsblk + sysfs + lspci 的直通盘/RAID 管理盘判定（虚拟机虚拟盘、PCI class 0104/0107、0106 RAID 模式、关键字兜底），按 WWN/serial 与 RAID 工具结果合并；`storage[]` 恒含 `type`、`unit` 等定义字段，RAID 物理盘（含 JBOD）统一为 `raid`，VD 不进入静态资产。
3. feat(raid): 支持 storcli/storcli64、arcconf、sas3ircu、sas2ircu、hiraidadm 多控制器采集；解析 LSI/Adaptec/SAS2/SAS3/HiRAID 的 PD/VD 状态与身份字段；SAS3 通道独占避免重复采集 LSI 通道；工具缺失/超时/解析失败使用稳定降级标识；过滤 VMware PVSCSI 等虚拟控制器，避免把虚拟机误判为 RAID 硬件。
4. feat(runtime): `/proc/stat` 间隔 1 秒两次采样计算 CPU/iowait；`free -b` 失败回退 `/proc/meminfo`；`ansible_mounts` 失败回退 `findmnt` + `statvfs`；挂载点可写性探测带单步超时；区分 inode 不支持与支持但采集失败；输出 13 个稳定 warning 键；RAID VD/PD 健康映射与告警级别；硬件基线变化和盘数量变化告警；`meta.degraded` 投影到 `warning.collection_degraded`。
5. fix(persistence): 静态结果写入时间戳文件并更新稳定软链接；语义去重忽略 `meta.generated_at`；同一秒内不同内容顺延到下一个可用 epoch，不覆盖硬件基线；损坏的历史文件按不存在处理；fact 归档同秒唯一，按 epoch 轮转 180 份并忽略非 epoch 文件。
6. docs(test): 新增 requirements、GLOSSARY、README 与实现状态/操作记录；135 项测试、覆盖率 89.90%，mypy strict、pylint、black 全部通过；在真实 Linux 主机完成静态 + runtime 冒烟（真实 ansible/lsblk/lspci/free/findmnt）。
7. note: 内存 MB→GB 按 1024 换算（与需求示例 16384 MB → 16G 吻合）；HiRAID `show all` 不包含 PD serial/WWN（仅逐盘命令提供），按可选字段写 `null`，暂不增加逐盘查询。
