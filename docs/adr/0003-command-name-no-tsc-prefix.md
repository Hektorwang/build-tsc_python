# 命令名去掉 `tsc_` 前缀，不保留旧命令名

命令名定为 `tsc --iaas_info`，模块名仍是 `tsc_python_iaas_info`。不提供 `--tsc_python_iaas_info` 或 `--tsc_iaas_info` 作为兼容别名；用户与 tsc_tools 2.2.0 同步发布，低版本不单独升级。

**Status**: accepted

**Considered Options**:

- 沿用模块名做命令名（`--tsc_python_iaas_info`）：与现有 `tsc --<能力>` 的调用习惯不一致，且过长。
- 保留旧命令名做别名：过渡期要维护两套参数入口与 RAG 文档，且没有实际存量调用方需要兼容。
- 单一新命令名（采用）：调用面最小；通过同步发布避免过渡期。

**Consequences**: 旧命令名调用会直接失败；发布说明需明确 tsc_tools >= 2.2.0 与 tsc_python 1.0.0 必须同步升级。
