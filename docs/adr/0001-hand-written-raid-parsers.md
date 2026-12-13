# 手写 RAID 厂商命令解析器

LSI/storcli、Adaptec/arcconf、SAS2/SAS3 和 HiRAID 的输出格式互不兼容，且真实固件回显存在括号、逗号千分位、表格分隔线和缺省列等不规则写法。我们选择为每个厂商手写解析器，而不是引入通用表格解析库或正则 DSL。

**Status**: accepted

**Considered Options**:

- 通用表格解析库：无法覆盖各厂商在列合并、多行单元格和垃圾行上的差异，遇到固件变体仍需逐厂商打补丁。
- 正则 DSL 配置化：把格式知识搬进配置项，但复杂度和手写解析器相当，调试成本更高。
- 手写解析器（采用）：每个厂商的解析规则集中在 `raid/parsers.py`，以真实回显 fixture 锁定行为，新增厂商只增加一个函数。

**Consequences**: 厂商输出格式变化需要改代码并发版；因此每个解析器都配 `fixtures/vendor` 回显测试，且清单要求真实回显替换合成 fixture。
