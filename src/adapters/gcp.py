"""GCP Compute Engine 适配器 — 薄封装 google-cloud-compute SDK。

映射关系：
  ECS          → Compute Engine 实例（e2 系列覆盖轻量场景，GCP 无独立轻量产品线）
  公网 IP      → 区域静态外部 IP 预留（addresses.insert）+ nic0 addAccessConfig 绑定
  引导         → 实例 metadata（ssh-keys / startup-script / user-data），下次重启生效

边界声明：
  - 凭证走 ADC（GOOGLE_APPLICATION_CREDENTIALS / gcloud auth application-default）
  - SDK 传输层自带重试；本模块不写重试/退避/熔断循环（底座能力，见 docs/capability-gaps.md）
  - 等待异步操作用 ExtendedOperation.result(timeout)，阻塞而非轮询自旋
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
    "STAGING": ServerStatus.CREATING,
    "RUNNING": ServerStatus.RUNNING,
    "TERMINATED": ServerStatus.STOPPED,
}

_NIC = "nic0"
_ACCESS_CONFIG_NAME = "External NAT"
_DEFAULT_IMAGE_PROJECT = "debian-cloud"
_DEFAULT_IMAGE_FAMILY = "debian-12"


def _api(fn):
    """统一异常映射：ImportError→FP-1003，凭证→FP-1001，厂商 API→FP-5xxx。"""

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except ProvisionError:
            raise
        except Exception as e:
            raise self._map_error(e) from e

    return wrapper


class GcpProvider:
    """实现 CloudProvider 协议（compute.googleapis.com）。SDK 客户端懒加载，保证离线可导入。"""

    def __init__(self, project_id: str):
        if not project_id:
            raise ProvisionError("FP-1001", "gcp project_id missing (set GCP_PROJECT_ID)")
        self._project = project_id
        self._sdk = None
        self._instances = None
        self._addresses = None
        self._machine_types = None
        self._images = None

    # ---- SDK 懒加载与错误映射 ----

    def _clients(self):
        if self._instances is None:
            try:
                from google.cloud import compute_v1

                self._sdk = compute_v1
                self._instances = compute_v1.InstancesClient()
                self._addresses = compute_v1.AddressesClient()
                self._machine_types = compute_v1.MachineTypesClient()
                self._images = compute_v1.ImagesClient()
            except ImportError as e:
                raise ProvisionError(
                    "FP-1003",
                    "google-cloud-compute 未安装: pip install 'fusion-provision[gcp]'",
                ) from e
            except Exception as e:  # SDK 已装但 ADC 凭证缺失/无效等
                raise self._map_error(e) from e
        return self._sdk

    @staticmethod
    def _map_error(e: Exception) -> ProvisionError:
        try:
            from google.api_core.exceptions import GoogleAPIError
            from google.auth.exceptions import GoogleAuthError
        except ImportError:
            return ProvisionError(
                "FP-1003", "google-cloud-compute 未安装: pip install 'fusion-provision[gcp]'"
            )
        if isinstance(e, ImportError):
            return ProvisionError(
                "FP-1003", "google-cloud-compute 未安装: pip install 'fusion-provision[gcp]'"
            )
        if isinstance(e, GoogleAuthError):
            return ProvisionError(
                "FP-1001", "GCP 凭证缺失/无效（ADC / GOOGLE_APPLICATION_CREDENTIALS）", str(e)
            )
        return ProvisionError("FP-5001", "gcp vendor api error", str(e))

    # ---- 命名/工具 ----

    @staticmethod
    def _zone(region: str) -> str:
        if re.search(r"-[a-z]$", region or ""):  # 已是 zone 形态
            return region
        if not region:
            raise ProvisionError("FP-1002", "region required")
        return f"{region}-a"

    @staticmethod
    def _inst_name(client_token: str) -> str:
        # Character 24 in a canonical UUID is a hyphen. GCE names must end
        # in a letter or digit. Keep the unmodified request_id for retries.
        stem = re.sub(r"[^a-z0-9-]", "", client_token.lower())[:24].rstrip("-")
        return f"fp-{stem or 'srv'}"

    @staticmethod
    def _addr_name(instance_id: str) -> str:
        return f"{instance_id}-ip"[:63]

    @staticmethod
    def _wait(op, what: str, timeout: int = 300) -> None:
        result = op.result(timeout=timeout)
        if getattr(result, "error_code", None):
            raise RuntimeError(f"{what} failed: [{result.error_code}] {result.error_message}")

    # ---- CloudProvider 6 动词 ----

    @_api
    def list_offers(self, region: str) -> list[Offer]:
        sdk = self._clients()
        zone = self._zone(region)
        image = self._images.get_from_family(
            project=_DEFAULT_IMAGE_PROJECT, family=_DEFAULT_IMAGE_FAMILY
        ).self_link
        return [
            Offer(provider="gcp", region=region, instance_type=mt.name, image_id=image,
                  price_monthly=0.0)  # GCP Compute API 不返回定价，价格面另行接 Cloud Billing
            for mt in self._machine_types.list(project=self._project, zone=zone)
        ]

    @_api
    def create_server(self, req: CreateServerReq) -> ServerRef:
        if not req.instance_type or not req.image_id:
            raise ProvisionError("FP-2002", "instance_type 与 image_id 必填")
        sdk = self._clients()
        zone = self._zone(req.zone or req.region)
        name = self._inst_name(req.client_token)
        instance = sdk.Instance(
            name=name,
            machine_type=f"zones/{zone}/machineTypes/{req.instance_type}",
            disks=[sdk.AttachedDisk(
                boot=True,
                auto_delete=True,
                initialize_params=sdk.AttachedDiskInitializeParams(
                    source_image=req.image_id, disk_size_gb=20,
                ),
            )],
            # create 阶段不挂外网 access config：公网 IP 统一由 allocate_ip 以静态 IP 绑定
            network_interfaces=[sdk.NetworkInterface(network="global/networks/default")],
        )
        op = self._instances.insert(
            project=self._project, zone=zone,
            instance_resource=instance, request_id=req.client_token,  # 幂等键
        )
        self._wait(op, "instance insert")
        return ServerRef(provider="gcp", region=req.region, zone=zone,
                         instance_id=name, client_token=req.client_token)

    @_api
    def allocate_ip(self, server: ServerRef) -> IpRef:
        from google.api_core.exceptions import NotFound

        sdk = self._clients()
        zone = self._zone(server.zone or server.region)
        addr_name = self._addr_name(server.instance_id)
        try:
            addr = self._addresses.get(project=self._project, region=server.region,
                                       address=addr_name)
        except NotFound:
            op = self._addresses.insert(
                project=self._project, region=server.region,
                address_resource=sdk.Address(name=addr_name, address_type="EXTERNAL"),
            )
            self._wait(op, "address insert")
            addr = self._addresses.get(project=self._project, region=server.region,
                                       address=addr_name)
        op = self._instances.add_access_config(
            project=self._project, zone=zone, instance=server.instance_id,
            network_interface=_NIC,
            access_config_resource=sdk.AccessConfig(
                name=_ACCESS_CONFIG_NAME, type_="ONE_TO_ONE_NAT", nat_i_p=addr.address,
            ),
        )
        self._wait(op, "instance add access config")
        return IpRef(ip=addr.address, allocation_id=addr_name)

    @_api
    def get_server(self, server: ServerRef) -> ServerState:
        sdk = self._clients()
        zone = self._zone(server.zone or server.region)
        inst = self._instances.get(project=self._project, zone=zone,
                                   instance=server.instance_id)
        status = _STATUS_MAP.get(inst.status, ServerStatus.CREATING)
        public_ip = None
        for nic in inst.network_interfaces:
            for ac in nic.access_configs:
                if ac.nat_i_p:
                    public_ip = IpRef(ip=ac.nat_i_p,
                                      allocation_id=self._addr_name(server.instance_id))
                    break
        private_ip = inst.network_interfaces[0].network_i_p if inst.network_interfaces else None
        return ServerState(ref=server, status=status, public_ip=public_ip,
                           private_ip=private_ip, message=inst.status)

    @_api
    def release_server(self, server: ServerRef) -> None:
        from google.api_core.exceptions import NotFound

        sdk = self._clients()
        zone = self._zone(server.zone or server.region)
        op = self._instances.delete(project=self._project, zone=zone,
                                    instance=server.instance_id)
        self._wait(op, "instance delete")
        try:  # 静态 IP 随实例释放；未预留过则忽略
            op = self._addresses.delete(project=self._project, region=server.region,
                                        address=self._addr_name(server.instance_id))
            self._wait(op, "address delete")
        except NotFound:
            pass

    @_api
    def bootstrap(self, server: ServerRef, spec: BootstrapSpec) -> None:
        sdk = self._clients()
        zone = self._zone(server.zone or server.region)
        inst = self._instances.get(project=self._project, zone=zone,
                                   instance=server.instance_id)
        items = {i.key: (i.value or "") for i in (inst.metadata.items or [])}
        if spec.ssh_public_key:
            merged = items.get("ssh-keys", "")
            items["ssh-keys"] = (merged + "\n" if merged else "") + \
                f"fusion:{spec.ssh_public_key}"
        if spec.cloud_init_userdata:
            items["user-data"] = spec.cloud_init_userdata
        if spec.install_commands:
            items["startup-script"] = "\n".join(spec.install_commands)
        metadata = sdk.Metadata(
            fingerprint=inst.metadata.fingerprint,
            items=[sdk.Items(key=k, value=v) for k, v in items.items()],
        )
        op = self._instances.set_metadata(
            project=self._project, zone=zone, instance=server.instance_id,
            metadata_resource=metadata,
        )
        self._wait(op, "instance set metadata")
