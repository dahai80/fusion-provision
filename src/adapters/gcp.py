"""GCP Compute Engine 适配器 — MVP 首个且唯一 Provider（stub）。

映射关系：
  ECS          → Compute Engine 实例（轻量场景用 e2-shared-core/e2-small 机型）
  轻量服务器   → e2 系列共享核机型（GCP 无独立轻量产品线）
  公网 IP      → 静态外部 IP 预留（globalAddresses/regionAddresses）或临时 IP

现状：接口骨架 + 显式 NotImplementedError stub，待 GCP 项目、服务账号与沙箱环境接入。
正式实现时：使用 google-cloud-compute SDK，仅做薄封装；
禁止在此写重试/降级循环（网关类通用容错属底座能力，见 docs/capability-gaps.md）。
"""
from __future__ import annotations

from ..domain.models import (
    BootstrapSpec,
    CreateServerReq,
    IpRef,
    Offer,
    ServerRef,
    ServerState,
)
from .base import ProvisionError


class GcpProvider:
    """实现 CloudProvider 协议（compute.googleapis.com）。"""

    def __init__(self, project_id: str):
        if not project_id:
            raise ProvisionError("FP-1001", "gcp project_id missing (set GCP_PROJECT_ID)")
        self._project = project_id
        # 凭证走 GOOGLE_APPLICATION_CREDENTIALS（ADC 标准链），缺失在首次调用时暴露

    def list_offers(self, region: str) -> list[Offer]:
        raise NotImplementedError("FP-2001 TODO: machineTypes.list + images.list 薄封装（e2 系列）")

    def create_server(self, req: CreateServerReq) -> ServerRef:
        raise NotImplementedError(
            "FP-2002 TODO: instances.insert，requestId=req.client_token 保证幂等"
        )

    def allocate_ip(self, server: ServerRef) -> IpRef:
        raise NotImplementedError(
            "FP-3001 TODO: addresses.insert（静态外部 IP）+ instances.addAccessConfig 绑定"
        )

    def get_server(self, server: ServerRef) -> ServerState:
        raise NotImplementedError("FP-2003 TODO: instances.get")

    def release_server(self, server: ServerRef) -> None:
        raise NotImplementedError("FP-2004 TODO: instances.delete + addresses.delete")

    def bootstrap(self, server: ServerRef, spec: BootstrapSpec) -> None:
        raise NotImplementedError("FP-4001 TODO: metadata(startup-script) / OS Login SSH key 注入")
