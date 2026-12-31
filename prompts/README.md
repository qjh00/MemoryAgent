# 提示词注册规则

本目录只保存经评审的提示词版本和 `registry.yaml`，不保存密钥、真实记忆、数据库连接、绝对路径或日志内容。

当前 `prompts: []` 是有意为空：T07 只建立注册和校验机制，尚无经过输出契约、来源规则和黄金问题集评审的正式事实/风格/知识提示词。测试使用临时目录中的合成提示词，不应把调试条目复制到这里。

## 发布与回滚

1. `prompt_id` 使用稳定的小写字母、数字、点和连字符；文件名必须为 `<prompt_id>.<version>.md`，且直接位于本目录。
2. 每个版本登记 `schema_version`、`model_family`、`status`、原始 UTF-8 文件字节的 `sha256`、`changelog`、`updated_at` 和按升序排列的 `allowed_variables`。
3. 同一 `prompt_id` 的版本从 v1 连续递增，最多一个 `active`；全部 `deprecated` 表示暂时停用。
4. 已发布版本只读。任何文字、变量或规则变化都必须新建版本文件并更新注册表，不得原地改文件后沿用旧哈希。
5. `active` 是启用指针。切换或回滚只修改注册表中的状态，不修改版本文件或业务代码。
6. 模板只允许 `{{ variable_name }}`。禁止 include、extends、过滤器、属性访问、下标、函数调用、条件和循环。模板变量必须与 `allowed_variables` 完全一致。
7. `record_text`、`user_text`、`input_data`、`records` 等用户数据名称不能作为系统指令变量。用户原文只能由后续 Workflow 放入独立 data 消息，并在 T08/T10 重新执行授权、owner、STRICT、版本、来源和最小字段检查。
8. 正式提示词切换 active 前必须通过注册表结构、模板契约和对应黄金问题集回归；T07 的临时合成测试不能替代该项评审。

重新计算文件指纹时，应直接对文件原始字节计算 SHA-256，不进行文本裁剪、换行转换或重新编码。PowerShell 可使用 `Get-FileHash -Algorithm SHA256 <文件名>`，但仍需核对文件未被工具改写编码或换行。
