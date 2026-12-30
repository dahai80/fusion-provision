# fusion-provision

Fusion L4 domain app: automated provisioning of cloud servers (ECS) and public IPs — thin glue over cloud provider OpenAPIs. Multi-step provisioning flows are NOT orchestrated here; they are declared in `workflows/*.yaml` and executed by fusion-cowork.

## Providers

| Provider | SDK | Configuration |
| :--- | :--- | :--- |
| GCP | google-cloud-compute | `GCP_PROJECT_ID` + Application Default Credentials |
| Aliyun (international) | alibabacloud-ecs20140526 | `ALIYUN_ACCESS_KEY_ID`, `ALIYUN_ACCESS_KEY_SECRET` |
| Oracle Cloud (OCI) | oci | OCI CLI config file (profile DEFAULT) + `OCI_COMPARTMENT_ID` (optional `OCI_PROFILE`, `OCI_REGION`) |

## Install

```bash
# Within the fusion workspace (uses the shared root venv):
pip install -e .

# Standalone (SDKs bundled as required dependencies):
pip install fusion-provision
```

Requires Python >= 3.12. Credential and ledger-path env reads go through
`fusion_core.config.get_env` (single-point resolution); see the Credentials
table above for the environment variables each provider consumes.

## CLI

```bash
fusion-provision list-offers --provider oci --region ap-singapore-1
fusion-provision create --provider oci --region ap-singapore-1 \
    --instance-type VM.Standard.E4.Flex --image-id <ocid> \
    --vswitch-id <subnet_ocid> --client-token tok-001
fusion-provision bootstrap --provider oci --instance-id <ocid> --ssh-key "<public key text>"
fusion-provision ip       --provider oci --instance-id <ocid>
fusion-provision status   --provider oci --instance-id <ocid>
fusion-provision release  --provider oci --instance-id <ocid>
```

- All writes are idempotent per `--client-token` (vendor retry-token / ledger unique key).
- The SQLite ledger (`~/.fusion/provision/ledger.db`) records resource facts.

## Provider notes

- **OCI**: bootstrap metadata (public keys / user-data) can only be set at instance creation — post-create `bootstrap` returns `FP-4001`; pass them at `create` time instead. Ephemeral public IP binding is idempotent (reuses an existing binding on the primary private IP).
- **Aliyun**: international site only; `--vswitch-id` maps to VSwitch, `--security-group-id` to the security group.
- **GCP**: zone defaults to `{region}-a`; static IP is reserved and attached via access-config.

## Error codes

`FP-1xxx` configuration (FP-1001 missing, FP-1002 invalid param, FP-1003 SDK missing) · `FP-2xxx` provisioning · `FP-3xxx` IP · `FP-4xxx` bootstrap (FP-4001 = metadata only at create time) · `FP-5xxx` vendor API error.

## Tests

```bash
python3 -m pytest tests/ -q   # offline contract tests; SDKs lazy-loaded, never touch the network
```

## Boundary

This repo is an L4 thin-glue domain app (see `~/fusion/ECOSYSTEM_MAP.md` and `.fusion-code/rules/domain-boundary.md`): no orchestration (→ fusion-cowork), no retry/fallback engines (vendor SDK transport handles retries), no notifications (→ fusion-channel), no model access (→ fusion-gateway).
