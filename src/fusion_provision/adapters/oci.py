"""Oracle Cloud Infrastructure (OCI) 适配器 — 薄封装 oci SDK。

映射关系：
  创建实例   → LaunchInstance（opc_retry_token=req.client_token 幂等）
               availability_domain 取 req.zone，缺省取租户首个 AD
               req.vswitch_id → subnet_id（OCI 实例必须挂子网）；req.security_group_id → NSG
  公网 IP    → Ephemeral Public IP 绑定 VNIC 私有 IP（按 private_ip_id 查重实现重复调用幂等）
  引导       → OCI metadata（ssh_authorized_keys / user_data）仅创建实例时可指定 → FP-4001

边界声明：
  - 凭证走 OCI 配置文件（~/.oci/config），OCI_REGION 环境变量可覆盖 region
  - SDK 传输层自带重试；本模块不写重试/退避/熔断循环（底座能力，见 docs/capability-gaps.md）
"""
from __future__ import annotations

import functools
import re

from ..domain.models import (
    BootstrapSpec,
    CreateServerReq,
    IpRef,
    Offer,
    ServerRef,
    ServerState,
    ServerStatus,
)
from .base import ProvisionError

_STATUS_MAP = {
    "PROVISIONING": ServerStatus.CREATING,
    "STARTING": ServerStatus.CREATING,
    "RUNNING": ServerStatus.RUNNING,
    "STOPPING": ServerStatus.STOPPED,
    "STOPPED": ServerStatus.STOPPED,
    "TERMINATED": ServerStatus.RELEASED,
}

_SDK_MISSING = "oci 未安装: pip install 'fusion-provision[oci]'"


def _api(fn):
    """统一异常映射：ImportError→FP-1003，厂商 API→FP-5xxx，ProvisionError 透传。"""

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except ProvisionError:
            raise
        except ImportError as e:
            raise ProvisionError("FP-1003", _SDK_MISSING) from e
        except Exception as e:
            raise self._map_error(e) from e

    return wrapper


class OciProvider:
    """实现 CloudProvider 协议。SDK 客户端懒加载，保证离线可导入、测试不触网。"""

    def __init__(self, compartment_id: str, config_file: str = "~/.oci/config",
                 profile: str = "DEFAULT", region: str = ""):
        if not compartment_id:
            raise ProvisionError("FP-1001", "oci compartment missing (set OCI_COMPARTMENT_ID)")
        self._compartment = compartment_id
        self._config_file = config_file
        self._profile = profile
        self._region = region  # 空 = 使用配置文件中的 region
        self._compute = None
        self._network = None

    # ---- SDK 懒加载与错误映射 ----

    def _clients(self):
        if self._compute is None:
            try:
                import oci
            except ImportError as e:
                raise ProvisionError("FP-1003", _SDK_MISSING) from e
            try:
                cfg = oci.config.from_file(self._config_file, self._profile)
                if self._region:
                    cfg = dict(cfg, region=self._region)
                self._region = cfg.get("region") or self._region or ""
                oci.config.validate_config(cfg)
                self._compute = oci.core.ComputeClient(cfg)
                self._network = oci.core.VirtualNetworkClient(cfg)
            except FileNotFoundError as e:
                raise ProvisionError("FP-1001", f"oci config file not found: {self._config_file}") from e
            except oci.exceptions.ConfigError as e:
                raise ProvisionError("FP-1001", "oci config invalid", str(e)) from e
            except Exception as e:
                raise self._map_error(e) from e
        return self._compute

    @staticmethod
    def _map_error(e: Exception) -> ProvisionError:
        try:
            from oci.exceptions import ServiceError
        except ImportError:
            # 真正的 SDK 缺失已由 _api/_clients 映射 FP-1003；此处兜底按厂商错误处理
            return ProvisionError("FP-5001", "oci vendor api error", str(e))
        if isinstance(e, ServiceError):
            return ProvisionError("FP-5001", "oci vendor api error", f"{e.status}: {e.message}")
        return ProvisionError("FP-5001", "oci vendor api error", str(e))

    # ---- 命名/工具 ----

    @staticmethod
    def _inst_name(client_token: str) -> str:
        stem = re.sub(r"[^a-zA-Z0-9._-]", "", client_token) or "srv"
        return f"fp-{stem[:60]}"  # OCI display_name ≤255，统一收敛防超限

    @staticmethod
    def _models():
        from oci.core import models as oci_models

        return oci_models

    def _availability_domain(self, zone: str | None) -> str:
        if zone:
            return zone
        ads = self._compute.list_availability_domains(self._compartment).data
        if not ads:
            raise ProvisionError("FP-5001", "oci: no availability domains in compartment")
        return ads[0].name

    def _primary_vnic(self, instance_id: str):
        atts = self._network.list_vnic_attachments(
            self._compartment, instance_id=instance_id).data
        if not atts:
            raise ProvisionError("FP-3001", f"instance {instance_id} has no vnic attachment yet")
        return self._network.get_vnic(atts[0].vnic_id).data

    # ---- CloudProvider 6 动词 ----

    @_api
    def list_offers(self, region: str) -> list[Offer]:
        self._clients()
        shapes = self._compute.list_shapes(self._compartment).data
        images = self._compute.list_images(
            self._compartment, operating_system="Canonical Ubuntu",
            sort_by="TIMECREATED", sort_order="DESC").data
        image_id = images[0].id if images else ""
        return [
            Offer(provider="oci", region=self._region or region, instance_type=s.shape,
                  image_id=image_id, price_monthly=0.0)  # 价格面另行接计费 API，本仓不做
            for s in shapes
        ]

    @_api
    def create_server(self, req: CreateServerReq) -> ServerRef:
        if not req.instance_type or not req.image_id:
            raise ProvisionError("FP-2002", "instance_type 与 image_id 必填")
        self._clients()
        m = self._models()
        ad = self._availability_domain(req.zone)
        details = m.LaunchInstanceDetails(
            availability_domain=ad,
            compartment_id=self._compartment,
            display_name=self._inst_name(req.client_token),
            shape=req.instance_type,
            source_details=m.InstanceSourceViaImageDetails(image_id=req.image_id),
            create_vnic_details=m.CreateVnicDetails(
                subnet_id=req.vswitch_id or None,
                nsg_ids=[req.security_group_id] if req.security_group_id else None,
                assign_public_ip=False,  # 公网 IP 统一由 allocate_ip 绑定
            ),
            freeform_tags={"managed-by": "fusion-provision", "client-token": req.client_token},
        )
        inst = self._compute.launch_instance(details, opc_retry_token=req.client_token).data
        return ServerRef(provider="oci", region=self._region, instance_id=inst.id,
                         client_token=req.client_token, zone=ad)

    @_api
    def allocate_ip(self, server: ServerRef) -> IpRef:
        self._clients()
        m = self._models()
        vnic = self._primary_vnic(server.instance_id)
        private_ip_id = self._network.list_private_ips(vnic_id=vnic.id).data[0].id
        # 幂等：该私有 IP 已绑定公网 IP 直接返回，避免重复申请计费资源
        existing = [p for p in self._network.list_public_ips(
            scope="REGION", compartment_id=self._compartment).data
            if p.private_ip_id == private_ip_id]
        if existing:
            return IpRef(ip=existing[0].ip_address, allocation_id=existing[0].id)
        pub = self._network.create_public_ip(m.CreatePublicIpDetails(
            lifetime="EPHEMERAL", private_ip_id=private_ip_id)).data
        return IpRef(ip=pub.ip_address, allocation_id=pub.id)

    @_api
    def get_server(self, server: ServerRef) -> ServerState:
        self._clients()
        inst = self._compute.get_instance(
            server.instance_id, compartment_id=self._compartment).data
        public_ip = private_ip = None
        try:
            vnic = self._primary_vnic(server.instance_id)
            public_ip, private_ip = vnic.public_ip, vnic.private_ip
        except ProvisionError:
            pass  # VNIC 尚未挂载（创建中），IP 留空
        return ServerState(
            ref=server,
            status=_STATUS_MAP.get(inst.lifecycle_state, ServerStatus.CREATING),
            public_ip=IpRef(ip=public_ip) if public_ip else None,
            private_ip=private_ip,
            message=inst.lifecycle_state,
        )

    @_api
    def release_server(self, server: ServerRef) -> None:
        self._clients()
        # best-effort 解绑公网 IP（Ephemeral 随实例终止自动释放，预留型需显式删除）
        try:
            vnic = self._primary_vnic(server.instance_id)
            private_ip_id = self._network.list_private_ips(vnic_id=vnic.id).data[0].id
            for p in self._network.list_public_ips(
                    scope="REGION", compartment_id=self._compartment).data:
                if p.private_ip_id == private_ip_id:
                    self._network.delete_public_ip(p.id)
        except ProvisionError:
            pass
        self._compute.terminate_instance(
            server.instance_id, compartment_id=self._compartment,
            preserve_boot_volume=False)

    @_api
    def bootstrap(self, server: ServerRef, spec: BootstrapSpec) -> None:
        if spec.ssh_public_key or spec.cloud_init_userdata or spec.install_commands:
            raise ProvisionError(
                "FP-4001",
                "OCI metadata（ssh_authorized_keys/user_data）仅能在创建实例时指定；"
                "请重建实例并携带 metadata",
            )
