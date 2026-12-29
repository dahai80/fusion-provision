"""领域 Schema：云服务器开通的实体模型（纯数据，无 I/O）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ServerStatus(str, Enum):
    CREATING = "creating"
    RUNNING = "running"
    STOPPED = "stopped"
    RELEASED = "released"
    FAILED = "failed"


@dataclass(frozen=True)
class Offer:
    """可购规格（规格族/镜像/价格）。"""
    provider: str
    region: str
    instance_type: str
    image_id: str
    price_monthly: float


@dataclass(frozen=True)
class CreateServerReq:
    """开通请求。client_token 为幂等键：同 token 重复提交不产生第二个实例。"""
    provider: str
    region: str
    instance_type: str
    image_id: str
    client_token: str
    ssh_key_name: Optional[str] = None
    tags: dict = field(default_factory=dict)
    zone: Optional[str] = None  # GCP 需 zone；缺省由适配器派生 {region}-a
    # 阿里云 VPC 开通必传；GCP 忽略（默认网络）
    vswitch_id: Optional[str] = None
    security_group_id: Optional[str] = None


@dataclass(frozen=True)
class ServerRef:
    """已开通实例的稳定引用。"""
    provider: str
    region: str
    instance_id: str
    client_token: str
    zone: str = ""  # GCP 必填；其他厂商可为空


@dataclass(frozen=True)
class IpRef:
    """公网 IP 引用。"""
    ip: str
    allocation_id: Optional[str] = None  # EIP 场景；按流量实例为 None


@dataclass(frozen=True)
class ServerState:
    ref: ServerRef
    status: ServerStatus
    public_ip: Optional[IpRef] = None
    private_ip: Optional[str] = None
    message: str = ""


@dataclass(frozen=True)
class BootstrapSpec:
    """开通后引导：cloud-init userdata / SSH key 注入。"""
    cloud_init_userdata: Optional[str] = None
    ssh_public_key: Optional[str] = None
    install_commands: tuple = ()
