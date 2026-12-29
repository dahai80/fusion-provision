# Capability Gaps — fusion-provision

按 `ECOSYSTEM_MAP.md` §4.2 缺口协议登记。MVP 阶段暂无底座缺口；以下为可预见的候选缺口，触发条件出现时才登记为正式 GAP 并落 `# TODO(fusion-gap-XXX)` Stub。

| 候选 GAP | 触发条件 | 目标底座仓 | 期望接口契约 |
| :--- | :--- | :--- | :--- |
| GAP-CANDIDATE-001 通用 HTTP 客户端与 ADC 凭证池 | GCP 正式接入需统一 httpx 池/凭证刷新 | fusion-core | 统一签名 HTTP client |
| GAP-CANDIDATE-002 厂商限流退避 | 契约测试出现真实 429/Throttling | fusion-gateway 或 fusion-core | 通用 retry/backoff 原语 |
| GAP-CANDIDATE-003 结果通知通道 | 下游要求开通成功短信/IM 通知 | fusion-channel | `send(template, vars)` 已有，仅接线 |
