# tsc_iaas_info 迁移 parity 清单

本清单用于证明 `tsc_python_iaas_info` 覆盖旧 bash `tsc_iaas_info` / `tsc_iaas_info_v2`
的能力与修复。**清单未清零前，不得从 tsc_tools 删除旧模块。**

来源树：

- 构建树 v1：`build-tsc_tools/tsc_tools/modules/tsc_iaas_info`
- 构建树 v2：`build-tsc_tools/tsc_tools/modules/tsc_iaas_info_v2`
- 安装树 v2：`/home/tsc/tsc_tools/modules/tsc_iaas_info_v2`（含构建树没有的修复）
- 新模块：`build-tsc_python/files/modules/tsc_python_iaas_info`

状态：`[x]` 已对齐并有测试/冒烟证据；`[ ]` 待对齐；`[~]` 有意不迁移（需注明理由）。

## 1. 状态归一（旧 state_map.json / state.jq）

旧表为有序正则前缀匹配；新实现为穷举别名 + strip/casefold 查表（`[[raid.state_rules]]`）。
逐条核对旧正则覆盖的状态词是否都在新表中。

| 旧规则 | 覆盖词 | 新表落点 | 状态 |
|---|---|---|---|
| degraded/warning | unconfigured(bad), unconfigured bad, ubad, foreign, pfa, ucfgfault, cfgincompat, unsupport, diagnos, out of sync, osy | `bad_unconfigured`/warning | [x] |
| degraded/warning | interimrecovery, impacted, pdgd, degrad, dgrd, critical | `interim_recovery`/`stripe_error`/`partial_degraded`/`degraded` | [x] |
| rebuild/warning | rebuild, rbld, reconstruct, copyback | `rebuild`/warning | [x] |
| missing/critical | miss, remov, not present, absent | `missing`/critical | [x] |
| failed/critical | offlin, offln, ofln, failed, fail, dead, fault, error, block, bad | `offline`/`failed` critical | [x] |
| online/info | online, onln, optl, opt, ok, good, ugood, ucfggood, ucfgood, ready, normal, healthy, unconfigured(good), unconfigured good, standby, sby, spare, available, avl, jbod, raw, dhs, ghs, hot spare, sntze, system | 对应 info 分组 | [x] |
| unknown | 未命中 | `unknown`/warning | [x] |

语义差异（有意保留，见 ADR-0002）：

- [x] `state_desc` 保留需求表的具体表达（`stripe_error`、`passthrough`、`unconfigured` 等），不压成旧表的 6 个归一枚举。
- [x] 未命中状态写 `unknown`/`warning` 并进入 `raid_status`，但**不写 `meta.degraded`**；旧 v2 的 `unknown -> degraded` 语义不迁移（需求 2.3.4 明确未知状态是检测结果，不是采集失败）。
- [x] 重复别名在 `load_config` 阶段 fatal（`test_duplicate_state_alias_is_fatal`）。

## 2. 安装树独有修复（构建树 v2 没有）

| 修复 | 新模块落点 | 状态 |
|---|---|---|
| `state_map.json` + `state.jq` 统一状态词表，解析层与告警层共用 | `[[raid.state_rules]]` + `normalize_state`，VD/PD/告警共用 | [x] |
| `ctl_no` 取模型根部，避免适配器写死 0 | 解析器接收 `controller` 参数并写入 `ctl_no` | [x] |
| 不预先 strip 括号，保留 `Unconfigured(bad)` 语义 | 穷举表直接收录带括号拼写 | [x] |
| 控制器健康走同一张状态表（修复 ctl 故障漏报） | 新模块不采集控制器健康对象，按 GLOSSARY“控制器健康推断”通过盘数量变化间接发现 | [~] 需求明确不输出控制器健康对象 |
| storcli/arcconf/sasXircu `tmout 60s` 防挂死 | `SubprocessRunner` 统一 `command_seconds` 超时，超时记降级 | [x] |
| dmidecode `tmout 30s` | 同上，统一超时 | [x] |

## 3. 构建树 v2 独有能力

| 能力 | 新模块落点 | 状态 |
|---|---|---|
| lsblk fixtures（direct_only/mixed/no_disk/raid_logical/reverse_order/small_units） | `tests/unit/test_storage.py` + `fixtures/vendor/lsblk.txt`；reverse_order/small_units 已由 `test_human_units_and_reverse_order` 覆盖 | [x] |
| lspci/lsmod 检测 fixtures | `raid/collector.py` 证据检测 + 测试 | [x] |
| schema 校验（validate.jq） | 输出契约由测试锁定；jsonschema 已移除 | [~] ADR-0002：不引入运行时 schema 校验 |
| RAID 厂商命令原始输出归档 `raid_<epoch>.txt`（不去重、保留 180 份） | `services/raid_archive.py` + `RaidCollector.output_text`，静态/runtime 均归档 | [x] |
| `README_DEV.md` | 新模块 README/README-zh_CN | [x] README-zh_CN 已新增 |

## 4. fixture 真实性

| 项 | 状态 |
|---|---|
| SAS3 `Size (in MB)` + `2:0` 真实格式 fixture | [x] `fixtures/vendor/sas3/display_real_format.txt` + `test_parse_sas3_real_format_fixture` |
| 用目标硬件真实回显替换 synthetic fixture | [x] 已用真实机器的 SAS3 回显替换；`display_real_format.txt` 即该回显 |
| LSI/Adaptec/SAS3 真实回显 | [x] 来自真实机器，已在 `fixtures/vendor` 中由测试覆盖 |
| HiRAID 真实回显 | [x] 取自华为官网；按需求视为真实回显，不需要现场采集 |
| SAS2 真实回显 | [~] 无独立现场回显；SAS3 解析器与 SAS2 共用，且清单中的 SAS2 修复已由测试覆盖 |

## 5. 发布门禁

- [x] 本清单全部 `[x]` 或 `[~]`（注明理由）。
- [x] `tsc_tools 2.2.0` 支持 `name:` 强制属性并删除旧 v1/v2 模块（已实现并通过沙箱验证，未发布）。
- [x] `tsc_python 1.0.0` 依赖下限抬到 `tsc_tools >= 2.2.0`（打包模板与 requirements 均已更新）。
- [x] RAG 去重确认：不设过渡期，新模块 README 单次收录；旧模块的生成由 tsc_tools 2.2.0 删除，依赖 tsc_tools 侧 gen_rag.sh 判重。
- [x] 回迁机制确认：仅 `postremove.sh` glob，无额外升级回迁脚本；已核对打包脚本。
