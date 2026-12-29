"""阿里云 ECS 适配器 — 国际站/海外区域与国内站共用同一套 ECS OpenAPI。

海外平台 = 国际账号 + 海外 region（ap-southeast-1 / us-west-1 / eu-central-1 等），
endpoint 形如 ecs.<region>.aliyuncs.com，代码零差异。

映射关系：
  开通    → RunInstances（ClientToken=req.client_token 幂等，PostPaid 按量付费）
  公网 IP → AllocateEipAddress + AssociateEipAddress（独立 EIP，按流量计费）
  引导    → ImportKeyPair+AttachKeyPair（SSH key）/ RunCommand Cloud Assistant（安装命令）
  释放    → DeleteInstance + Unassociate/ReleaseEipAddress

前置：VPC 开通需 vswitch_id + security_group_id（CreateServerReq 必传）。
边界：SDK 传输层自带重试；本模块不写重试/退避循环（底座能力，见 docs/capability-gaps.md）。
"""
from __future__ import annotations

import functools
import json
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
    "Pending": ServerStatus.CREATING,
    "Running": ServerStatus.RUNNING,
    "Stopped": ServerStatus.STOPPED,
}


def _api(fn):
    """统一异常映射：ProvisionError 直通，厂商 API → FP-5xxx。"""

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except ProvisionError:
            raise
        except Exception as e:
            raise self._map_error(e) from e

    return wrapper


class AliyunProvider:
    """实现 CloudProvider 协议。SDK 客户端按 region 懒加载，保证离线可导入。"""

    def __init__(self, access_key_id: str, access_key_secret: str):
        if not access_key_id or not access_key_secret:
            raise ProvisionError(
                "FP-1001", "aliyun credentials missing (ALIYUN_ACCESS_KEY_ID/ALIYUN_ACCESS_KEY_SECRET)"
            )
        self._ak = access_key_id
        self._sk = access_key_secret
        self._by_region: dict = {}

    # ---- SDK 懒加载与错误映射 ----

    def _clients(self, region: str):
        """返回 (EcsClient, models)。endpoint 按 region 绑定。"""
        if not region:
            raise ProvisionError("FP-1002", "region required")
        if region not in self._by_region:
            try:
                from alibabacloud_ecs20140526 import models as ecs_models
                from alibabacloud_ecs20140526.client import Client as EcsClient
                from alibabacloud_tea_openapi import models as open_api_models
            except ImportError as e:
                raise ProvisionError(
                    "FP-1003", "alibabacloud-ecs20140526 未安装: pip install fusion-provision"
                ) from e
            cfg = open_api_models.Config(
                access_key_id=self._ak, access_key_secret=self._sk,
                endpoint=f"ecs.{region}.aliyuncs.com",
            )
            self._by_region[region] = (EcsClient(cfg), ecs_models)
        return self._by_region[region]

    @staticmethod
    def _map_error(e: Exception) -> ProvisionError:
        # Tea 体系异常带 statusCode/属性，无统一可 import 的基类路径，按鸭子类型判别
        code = getattr(e, "statusCode", None) or getattr(e, "code", None)
        msg = getattr(e, "message", None) or str(e)
        return ProvisionError("FP-5001", "aliyun vendor api error", f"{code}: {msg}")

    @staticmethod
    def _inst_name(client_token: str) -> str:
        stem = re.sub(r"[^a-zA-Z0-9-]", "", client_token) or "srv"
        return f"fp-{stem[:48]}"

    # ---- CloudProvider 6 动词 ----

    @_api
    def list_offers(self, region: str) -> list[Offer]:
        client, m = self._clients(region)
        types = client.describe_instance_types(
            m.DescribeInstanceTypesRequest(instance_type_family=["ecs.e", "ecs.t6"])
        ).body.instance_types
        image = client.describe_images(
            m.DescribeImagesRequest(region_id=region, ostype="linux")
        ).body.images
        image_id = image[0].image_id if image else ""
        return [
            Offer(provider="aliyun", region=region, instance_type=t.instance_type_id,
                  image_id=image_id, price_monthly=0.0)  # 定价面另行接 DescribePrice
            for t in types
        ]

    @_api
    def create_server(self, req: CreateServerReq) -> ServerRef:
        if not req.instance_type or not req.image_id:
            raise ProvisionError("FP-2002", "instance_type 与 image_id 必填")
        if not req.vswitch_id or not req.security_group_id:
            raise ProvisionError("FP-2002", "VPC 开通需 vswitch_id 与 security_group_id")
        client, m = self._clients(req.region)
        run = m.RunInstancesRequest(
            region_id=req.region,
            zone_id=req.zone or None,
            instance_type=req.instance_type,
            image_id=req.image_id,
            amount=1,
            client_token=req.client_token,  # 幂等键
            instance_charge_type="PostPaid",
            v_switch_id=req.vswitch_id,
            security_group_id=req.security_group_id,
            key_pair_name=req.ssh_key_name or None,
            instance_name=self._inst_name(req.client_token),
        )
        resp = client.run_instances(run)
        ids = list(resp.body.instance_id_sets or [])
        if not ids:
            raise ProvisionError("FP-2002", "RunInstances 未返回实例 ID", str(resp.body))
        return ServerRef(provider="aliyun", region=req.region, zone=req.zone or "",
                         instance_id=ids[0], client_token=req.client_token)

    @_api
    def allocate_ip(self, server: ServerRef) -> IpRef:
        client, m = self._clients(server.region)
        resp = client.allocate_eip_address(
            m.AllocateEipAddressRequest(region_id=server.region,
                                        instance_charge_type="PayByTraffic")
        )
        aid = resp.body.allocation_id
        ip = resp.body.eip_address
        client.associate_eip_address(
            m.AssociateEipAddressRequest(allocation_id=aid, instance_id=server.instance_id,
                                         instance_type="EcsInstance")
        )
        return IpRef(ip=ip, allocation_id=aid)

    @_api
    def get_server(self, server: ServerRef) -> ServerState:
        client, m = self._clients(server.region)
        resp = client.describe_instances(
            m.DescribeInstancesRequest(region_id=server.region,
                                       instance_ids=json.dumps([server.instance_id]))
        )
        insts = resp.body.instances.instance
        if not insts:
            raise ProvisionError("FP-2005", f"instance not found: {server.instance_id}")
        i = insts[0]
        eip = i.eip_address
        public = IpRef(ip=eip.ip_address, allocation_id=eip.allocation_id) \
            if eip and eip.ip_address else None
        return ServerState(
            ref=server,
            status=_STATUS_MAP.get(i.status, ServerStatus.CREATING),
            public_ip=public,
            private_ip=i.vpc_attributes.private_ip_address if i.vpc_attributes else None,
            message=i.status,
        )

    @_api
    def release_server(self, server: ServerRef) -> None:
        client, m = self._clients(server.region)
        # 先查 EIP 再删实例（实例删除后 Describe 查不到 EIP 归属）
        try:
            state = self.get_server(server)
            aid = state.public_ip.allocation_id if state.public_ip else None
        except ProvisionError:
            aid = None
        if aid:
            try:
                client.unassociate_eip_address(
                    m.UnassociateEipAddressRequest(allocation_id=aid,
                                                   instance_id=server.instance_id)
                )
            except Exception:
                pass  # 已解绑/已释放，忽略
            client.release_eip_address(m.ReleaseEipAddressRequest(allocation_id=aid))
        client.delete_instance(
            m.DeleteInstanceRequest(instance_id=server.instance_id, force=True)
        )

    @_api
    def bootstrap(self, server: ServerRef, spec: BootstrapSpec) -> None:
        if spec.cloud_init_userdata:
            raise ProvisionError(
                "FP-4002", "aliyun userdata 仅能在 create 时注入（RunInstances user_data），不支持后置"
            )
        client, m = self._clients(server.region)
        if spec.ssh_public_key:
            kp = self._inst_name(server.client_token) + "-key"
            client.import_key_pair(
                m.ImportKeyPairRequest(region_id=server.region, key_pair_name=kp,
                                       public_key_body=spec.ssh_public_key)
            )
            client.attach_key_pair(
                m.AttachKeyPairRequest(region_id=server.region, key_pair_name=kp,
                                       instance_ids=json.dumps([server.instance_id]))
            )
        if spec.install_commands:
            client.run_command(
                m.RunCommandRequest(
                    region_id=server.region, type="RunShellScript",
                    command="\n".join(spec.install_commands),
                    instance_id=[server.instance_id],
                )
            )
