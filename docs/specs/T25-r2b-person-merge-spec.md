"""T25 R2-B: 人物手动合并 + 撤销

# R2-B: 人物手动合并（增量 Spec）

## 1. 问题与目标

### 1.1 当前问题
- 同一真实人物可能因"全名"/"昵称"/"字号"/"不同写法"被 AI 抽成多个 Person 条目
- 用户无法手动告诉系统"这几个其实是同一个人"
- 结果：人物筛选分散、关联事件割裂、GraphRAG 无法正确建关系

### 1.2 用户场景
- S1: 用户发现 Person A（"林舟"）和 Person B（"小舟"）出现在同一条记录，确认是同一人 → 合并
- S2: 用户合并后发现错了 → 撤销，恢复原状
- S3: 已确认的 Person 才允许作为合并目标（防止把 CANDIDATE 拉进合并）

### 1.3 本轮目标
- 提供 **merge** 操作：选一个"主 Person"，把一个或多个"从 Person"的 PersonMention 全部重指向主 Person
- 提供 **unmerge** 操作：撤销上一次合并
- 严格权限边界：只能合并同 owner 的 Person

## 2. 非目标（本轮不做）

- ❌ 不自动合并（永远不做，PRD 明确）
- ❌ 不跨 owner 合并
- ❌ 不合并后自动更新 display_name（保持主 Person 的名字不变）
- ❌ 不做 Person 层级树（canonical→alias），本轮只做 PersonMention 的重新指向

## 3. 数据模型变更

### 3.1 Person 表：去掉阻塞约束
现有：
```
CheckConstraint("canonical_person_id IS NULL", name="ck_person_no_auto_merge")
```
删除这个约束。`canonical_person_id` 仍保留为预留字段，但本轮不填充（用 merge_history 表实现撤销）。

### 3.2 新增 person_merge_history 表
```python
class PersonMergeHistory(Base):
    __tablename__ = "person_merge_history"
    id: UUIDPrimaryKeyMixin
    owner_id: str(36)           # 操作人
    target_person_id: str(36)   # 主 Person（保留）
    source_person_ids: str      # JSON array，被合并的 Person UUID 列表
    mention_snapshot: str       # JSON array，[{mention_id, old_person_id}] 原始 person_id 快照
    created_at: UtcDateTime
```

## 4. 业务规则

| # | 规则 | 理由 |
|---|---|---|
| BR-1 | 只能合并同 owner 的 Person | 安全边界，防止跨用户数据污染 |
| BR-2 | target 可以是任何状态（CONFIRMED/CANDIDATE/...），但 source 必须是 CANDIDATE 或 CONFIRMED | IGNORED/LATER 不应被合并进主 Person |
| BR-3 | 合并后 source Person **不删除**，只保留（它们的 mentions 已重指向 target） | 支持撤销；避免级联删除导致 FK 异常 |
| BR-4 | 撤销只支持"最近一次合并"，不支持历史版本树 | R2-C GraphRAG 前的简化 |
| BR-5 | 合并是幂等操作：同一 target + 同一 source_ids 组合重复执行 → 返回同一条合并记录 | 用 (target_person_id, source_person_ids_hash) unique 保证 |
| BR-6 | 合并前校验所有 Person 存在、同 owner、状态合法 | 失败时抛出 PersonError |

## 5. API

### POST /api/people/:target_id/merge
```json
{ "source_person_ids": ["uuid-1", "uuid-2"] }
→ 201 { "merge_id": "...", "merged_mentions": 5 }
```

### POST /api/people/merge/:merge_id/unmerge
```
→ 200 { "restored_mentions": 5 }
```

## 6. 验收标准

### 6.1 正常路径
| ID | 场景 | 预期 |
|---|---|---|
| AC-1 | merge target=A, source=[B,C]（都是同 owner，CANDIDATE/CONFIRMED） | B/C 的所有 PersonMention.person_id → A；返回合并记录 |
| AC-2 | 合并后 A 的 filter_records 包含了原来 B/C 的记录 | 正确 |
| AC-3 | unmerge 恢复 B/C 的 mentions 到原 person_id | 正确 |

### 6.2 边界
| ID | 场景 | 预期 |
|---|---|---|
| AC-4 | merge target 和 source 相同 | PersonError("PERSON_MERGE_SELF") |
| AC-5 | source Person 不存在 | PersonError("PERSON_NOT_FOUND") |
| AC-6 | source Person 属于不同 owner | PersonError("PERSON_NOT_FOUND")（不泄露他人存在） |
| AC-7 | source Person 是 IGNORED | PersonError("PERSON_MERGE_INVALID_STATUS") |
| AC-8 | 幂等：相同 merge 执行两次 | 第二次返回已存在的 merge_id，0 条 mention 变动 |

### 6.3 撤销
| ID | 场景 | 预期 |
|---|---|---|
| AC-9 | unmerge 不存在的 merge_id | PersonError("MERGE_NOT_FOUND") |
| AC-10 | 撤销后 mentions 恢复原状，source Person 可单独操作 | 正确 |

## 7. 回滚
- Alembic downgrade：重建 ck_person_no_auto_merge + 删除 person_merge_history 表
- 服务层：PersonService.merge/unmerge 代码不动（不删除），但 DB 约束会阻止调用
