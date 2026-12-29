# DOMAIN APP RULES — fusion-provision（L4 薄胶水强制规范）

> **角色定位**：本仓库属于 `fusion-*` 生态的 **L4 领域应用层（Thin Glue）**。
> **上位宪法**：所有跨仓能力归属与依赖方向以 `~/fusion/ECOSYSTEM_MAP.md` 为准。修改代码前必须先检索该文件，**本仓库规则不得覆盖上位宪法**。

---

## 1. 本仓库合法代码白名单（目录即边界）

本仓库仅允许存放与**云资源开通（ECS/轻量服务器/公网 IP）**强相关的薄胶水代码，所有新增文件必须落入以下目录之一：

| 目录 | 允许职责（仅限 L4 合法内容） | 明确禁止放入 |
| :--- | :--- | :--- |
| `src/domain/` | 领域 Schema（ServerRef/Offer/CreateServerReq 等）、状态枚举 | 通用重试/缓存工具、通用 HTTP 封装 |
| `src/adapters/` | 云厂商 OpenAPI 薄适配器（gcp/aliyun/tencent…），实现 CloudProvider 协议 | 模型路由、多 Agent 调度、自写重试/降级引擎 |
| `src/store/` | 资源台账（幂等键 + 资源事实记录，SQLite） | 流程状态机、任务队列、断点续跑逻辑 |
| `workflows/` | 开通流程声明（交由 fusion-cowork 执行） | 自写编排引擎、while+JSON 调度器 |
| `src/app/` | 极薄 CLI/API 入口（参数解析 → 调用 adapter/ledger） | 业务编排循环、通知通道实现 |
| `tests/` | 台账回归 + 厂商契约测试（录制回放，不触网） | 独立评测框架 |
| `evals/` | 业务验收数据集（交由 fusion-harness 运行） | 自写跑分脚本 |

## 2. 越界代码红线（零容忍黑名单）

- **禁止自造编排**：多步骤开通流程（创建→引导→绑 IP→验证）不得用代码硬编码 while/for 编排 → 必须声明为 `workflows/*.yaml` 交 **fusion-cowork**。
- **禁止自写重试/容错引擎**：厂商 API 重试、退避、熔断属底座能力 → 需要时登记 `docs/capability-gaps.md` GAP 并用 Stub。
- **禁止手写通知**：开通结果通知（短信/IM）→ 必须调用 **fusion-channel**。
- **禁止模型直连**：本仓库无 LLM 场景；若出现 → 必须经 **fusion-gateway**。
- **禁止重写配置/日志**：转正后必须消费 **fusion-core**（MVP 桩阶段仅允许最小占位）。

## 3. 编码前强制门禁（Preflight Gate）

在创建文件、修改源码或新增依赖前，**必须先在回复顶部显式输出以下 4 行核对结论**（严禁省略，严禁只做内部思考）：

```text
[Boundary Check]
1. 分层与依赖（Map §1）：PASS / FAIL — 本次仅调用：{{使用的 fusion-* 公共契约}}
2. 重复造轮子（Map §3）：PASS / FAIL — 已对照速查表，无重叠底座能力
3. 薄胶水范围（Map §4.1）：PASS / FAIL — 改动归属目录：{{domain/adapters/workflows/prompts/evals/app}}
4. 能力缺口（Map §4.2）：NONE / GAP-{{ID}} — {{若为 GAP，注明目标 fusion-* 与 Stub 路径}}
```

任一项 FAIL 时禁止继续写码，先在回复中给出对齐方案。
