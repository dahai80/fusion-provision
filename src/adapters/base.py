"""Provider Protocol 与错误码 — 本仓库唯一的厂商抽象面。

错误码规范：
  FP-1xxx 凭证/配置   FP-2xxx 开通   FP-3xxx 网络/IP
  FP-4xxx 引导        FP-5xxx 厂商侧错误（限流/欠费透传）
多步骤开通流程的编排不在本仓库实现，统一声明为 workflows/*.yaml 交 fusion-cowork 执行。
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.models import (
    BootstrapSpec,
    CreateServerReq,
    IpRef,
    Offer,
    ServerRef,
    ServerState,
)


class ProvisionError(Exception):
    def __init__(self, code: str, message: str, vendor_message: str = ""):
        super().__init__(f"[{code}] {message}" + (f" (vendor: {vendor_message})" if vendor_message else ""))
        self.code = code
        self.vendor_message = vendor_message


@runtime_checkable
class CloudProvider(Protocol):
    """最小 6 动词契约。所有实现必须以 client_token 保证 create 幂等。"""

    def list_offers(self, region: str) -> list[Offer]: ...

    def create_server(self, req: CreateServerReq) -> ServerRef: ...

    def allocate_ip(self, server: ServerRef) -> IpRef: ...

    def get_server(self, server: ServerRef) -> ServerState: ...

    def release_server(self, server: ServerRef) -> None: ...

    def bootstrap(self, server: ServerRef, spec: BootstrapSpec) -> None: ...
