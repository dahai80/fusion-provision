# fusion-provision

Fusion L4 领域应用：云服务器（ECS）与公网 IP 自动开通 —— 云厂商 OpenAPI 薄胶水。多步骤开通流程不在本仓编排，统一声明为 `workflows/*.yaml` 交由 fusion-cowork 执行。

## 支持厂商

| 厂商 | SDK | 配置 |
| :--- | :--- | :--- |
| GCP | google-cloud-compute | `GCP_PROJECT_ID` + 应用默认凭证（ADC） |
| 阿里云（国际站） | alibabacloud-ecs20140526 | `ALIYUN_ACCESS_KEY_ID`、`ALIYUN_ACCESS_KEY_SECRET` |
| Oracle Cloud（OCI） | oci | OCI CLI 配置文件（DEFAULT profile）+ `OCI_COMPARTMENT_ID`（可选 `OCI_PROFILE`、`OCI_REGION`） |

## 安装

```bash
pip install fusion-provision   # 各厂商 SDK 为必装依赖
```

## CLI

```bash
fusion-provision list-offers --provider oci --region ap-singapore-1
fusion-provision create --provider oci --region ap-singapore-1 \
    --instance-type VM.Standard.E4.Flex --image-id <ocid> \
    --vswitch-id <subnet_ocid> --client-token tok-001
fusion-provision bootstrap --provider oci --instance-id <ocid> --ssh-key "<公钥全文>"
fusion-provision ip       --provider oci --instance-id <ocid>
fusion-provision status   --provider oci --instance-id <ocid>
fusion-provision release  --provider oci --instance-id <ocid>
```

- 所有写操作按 `--client-token` 幂等（厂商重试令牌 + 台账唯一键）。
- SQLite 台账（`~/.fusion/provision/ledger.db`）记录资源事实。

## 厂商说明

- **OCI**：引导元数据（公钥 / user-data）仅能在创建实例时指定，创建后再调 `bootstrap` 返回 `FP-4001`；请在 `create` 时携带。临时公网 IP 绑定幂等（主私有 IP 已绑定时直接复用）。
- **阿里云**：仅支持国际站；`--vswitch-id` 对应 VSwitch，`--security-group-id` 对应安全组。
- **GCP**：zone 缺省取 `{region}-a`；静态 IP 预留后经 access-config 挂载。

## 错误码

`FP-1xxx` 配置（FP-1001 缺失、FP-1002 参数非法、FP-1003 SDK 未装）· `FP-2xxx` 开通 · `FP-3xxx` 公网 IP · `FP-4xxx` 引导（FP-4001 = 元数据仅创建时可用）· `FP-5xxx` 厂商 API 错误。

## 测试

```bash
python3 -m pytest tests/ -q   # 离线契约测试；SDK 懒加载，不触网
```

## 边界

本仓为 L4 薄胶水领域应用（见 `~/fusion/ECOSYSTEM_MAP.md` 与 `.fusion-code/rules/domain-boundary.md`）：不做编排（→ fusion-cowork）、不自写重试/降级（厂商 SDK 传输层自带重试）、不做通知（→ fusion-channel）、不直连模型（→ fusion-gateway）。
