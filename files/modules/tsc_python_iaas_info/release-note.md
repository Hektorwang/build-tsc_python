# Release Note

## Version=0.1.0

1. feat(static): 完成 Linux 静态资产采集——以 Ansible fact 为主（归档 `facts_<epoch>.json`，保留最近 180 份），DMI/sysfs/os-release 回退；输出 CPU、内存、OS、厂商、机器类型、SN 与存储字段；SN 按命令行、历史 JSON、Ansible fact、DMI 优先级处理并支持黑名单；合同号/位置支持命令行与历史继承。
2. feat(storage): 实现 lsblk + sysfs + lspci 的直通盘/RAID 管理盘判定（虚拟机虚拟盘、PCI class 0104/0107、0106 RAID 模式、关键字兜底），按 WWN/serial 与 RAID 工具结果合并；`storage[]` 恒含 `type`、`unit` 等定义字段，RAID 物理盘（含 JBOD）统一为 `raid`，VD 不进入静态资产。
3. feat(raid): 支持 storcli/storcli64、arcconf、sas3ircu、sas2ircu、hiraidadm 多控制器采集；解析 LSI/Adaptec/SAS2/SAS3/HiRAID 的 PD/VD 状态与身份字段；SAS3 通道独占避免重复采集 LSI 通道；工具缺失/超时/解析失败使用稳定降级标识；过滤 VMware PVSCSI 等虚拟控制器，避免把虚拟机误判为 RAID 硬件。
4. feat(runtime): `/proc/stat` 间隔 1 秒两次采样计算 CPU/iowait；`free -b` 失败回退 `/proc/meminfo`；`ansible_mounts` 失败回退 `findmnt` + `statvfs`；挂载点可写性探测带单步超时；区分 inode 不支持与支持但采集失败；输出 13 个稳定 warning 键；RAID VD/PD 健康映射与告警级别；硬件基线变化和盘数量变化告警；`meta.degraded` 投影到 `warning.collection_degraded`。
5. fix(persistence): 静态结果写入时间戳文件并更新稳定软链接；语义去重忽略 `meta.generated_at`；同一秒内不同内容顺延到下一个可用 epoch，不覆盖硬件基线；损坏的历史文件按不存在处理；fact 归档同秒唯一，按 epoch 轮转 180 份并忽略非 epoch 文件。
6. docs(test): 新增 requirements、GLOSSARY、README 与实现状态/操作记录；135 项测试、覆盖率 89.90%，mypy strict、pylint、black 全部通过；在真实 Linux 主机完成静态 + runtime 冒烟（真实 ansible/lsblk/lspci/free/findmnt）。
7. note: 内存 MB→GB 按 1024 换算（与需求示例 16384 MB → 16G 吻合）；HiRAID `show all` 不包含 PD serial/WWN（仅逐盘命令提供），按可选字段写 `null`，暂不增加逐盘查询。
