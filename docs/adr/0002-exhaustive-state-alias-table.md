# RAID 状态归一采用穷举别名表，不引入运行时 schema 校验

旧 bash 模块用有序正则前缀表归一厂商状态词；新模块改为配置中的穷举别名表 `[[raid.state_rules]]`，查表时 strip + casefold。同时我们决定不引入 jsonschema 做输出校验，输出契约由测试锁定。

**Status**: accepted

**Considered Options**:

- 有序正则前缀表（旧实现）：`fail` 会抢先匹配 `failed` 之外的词，短前缀造成误判，且规则顺序成为隐含语义。
- 穷举别名表（采用）：所有可接受拼写显式列出，重复别名在配置加载时 fatal；语义可见、可测，代价是新增厂商拼写要补配置。
- jsonschema：运行时多一层依赖与失败路径，而输出结构稳定、字段契约已由测试覆盖，收益不足。

**Consequences**: `state_desc` 保留具体表达（如 `stripe_error`、`passthrough`、`foreign`），不压成旧表的 6 个归一枚举；未命中状态写 `unknown`/`warning`，但视为检测结果而非采集降级。
