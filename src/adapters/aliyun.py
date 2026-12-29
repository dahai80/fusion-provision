"""阿里云 ECS 适配器（含国际站）— 薄封装 alibabacloud-ecs20140526 SDK。

国际站与国内站为同一套 OpenAPI（ecs.<region>.aliyuncs.com），仅账号 AK 与 region 不同；
本适配器两者通用，海外区域如 ap-southeast-1 / me-central-1 直接传入 --region。

映射关系：
  创建实例   → RunInstances（ClientToken=req.client_token 幂等，Amount=1）
  公网 IP    → AllocateEipAddress + AssociateEipAddress（按实例过滤已绑定 EIP 实现重复调用幂等）
  引导       → SSH key 走 ImportKeyPair+AttachKeyPair；install 命令走 RunCommand（Cloud Assistant）
               注意：阿里云 UserData 仅创建时可指定，创建后注入 → FP-4001

边界声明：
  - 本模块不写重试/退避/熔断循环（底座能力，见 docs/capability-gaps.md）
  - 实例所在 VPC 需已有安全组；未传 security_group_id 时由厂商侧默认行为决定，缺失报 FP-5xxx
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
    "Pending": ServerStatus.CREATING,
    "Starting": ServerStatus.CREATING,
    "Running": ServerStatus.RUNNING,
    "Stopping": ServerStatus.STOPPED,
    "Stopped": ServerStatus.STOPPED,
}

_SDK_MISSING = "alibabacloud-ecs20140526 未安装: pip install 'fusion-provision[aliyun]'"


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


class AliyunProvider:
    """实现 CloudProvider 协议。SDK 客户端懒加载，保证离线可导入、测试不触网。"""

    def __init__(self, access_key_id: str, access_key_secret: str, region: str):
        if not access_key_id or not access_key_secret:
            raise ProvisionError("FP-1001", "aliyun credentials missing (ALIYUN_ACCESS_KEY_ID/SECRET)")
        if not region:
            raise ProvisionError("FP-1002", "aliyun region required (--region)")
        self._ak = access_key_id
        self._sk = access_key_secret
        self._region = region
        self._ecs = None

    # ---- SDK 懒加载与错误映射 ----

    def _clients(self):
        if self._ecs is None:
            from alibabacloud_ecs20140526.client import Client as EcsClient
            from alibabacloud_tea_openapi import models as open_api_models

            config = open_api_models.Config(
                access_key_id=self._ak,
                access_key_secret=self._sk,
                region_id=self._region,
                endpoint=f"ecs.{self._region}.aliyuncs.com",
            )
            self._ecs = EcsClient(config)
        return self._ecs

    @staticmethod
    def _map_error(e: Exception) -> ProvisionError:
        return ProvisionError("FP-5001", "aliyun vendor api error", str(e))

    # ---- 命名/工具 ----

    @staticmethod
    def _inst_name(client_token: str) -> str:
        stem = re.sub(r"[^a-zA-Z0-9_-]", "", client_token) or "srv"
        return f"fp-{stem[:60]}"  # 阿里云实例名 2-128 字符

    @staticmethod
    def _models():
        from alibabacloud_ecs20140526 import models as ecs_models

        return ecs_models

    # ---- CloudProvider 6 动词 ----

    @_api
    def list_offers(self, region: str) -> list[Offer]:
        ecs, m = self._clients(), self._models()
        types_resp = ecs.describe_instance_types(
            m.DescribeInstanceTypesRequest(region_id=self._region)
        )
        image = ecs.describe_images(
            m.DescribeImagesRequest(region_id=self._region)
        ).body.images.image[0].image_id
        return [
            Offer(provider="aliyun", region=self._region, instance_type=t.instance_type_id,
                  image_id=image, price_monthly=0.0)  # 价格面另行接计费 API，本仓不做
            for t in (types_resp.body.instance_types.instance_types or [])
        ]

    @_api
    def create_server(self, req: CreateServerReq) -> ServerRef:
        if not req.instance_type or not req.image_id:
            raise ProvisionError("FP-2002", "instance_type 与 image_id 必填")
        ecs, m = self._clients(), self._models()
        run = m.RunInstancesRequest(
            region_id=self._region,
            instance_type=req.instance_type,
            image_id=req.image_id,
            instance_name=self._inst_name(req.client_token),
            client_token=req.client_token,  # 幂等键
            amount=1,
            security_group_id=req.security_group_id or None,
        )
        resp = ecs.run_instances(run)
        sets = getattr(resp.body.instance_ids, "instance_id_sets", None) or []
        instance_id = next((s.instance_id for s in sets if getattr(s, "instance_id", None)), None)
        if not instance_id:
            raise ProvisionError("FP-2002", "RunInstances 未返回实例 ID")
        return ServerRef(provider="aliyun", region=self._region, instance_id=instance_id,
                         client_token=req.client_token)

    @_api
    def allocate_ip(self, server: ServerRef) -> IpRef:
        ecs, m = self._clients(), self._models()
        # 幂等：已绑定 EIP 直接返回，避免重复申请计费资源
        bound = ecs.describe_eip_addresses(
            m.DescribeEipAddressesRequest(region_id=self._region, instance_id=server.instance_id)
        ).body.eip_addresses.eip_address
        if bound:
            return IpRef(ip=bound[0].ip_address, allocation_id=bound[0].allocation_id)
        alloc = ecs.allocate_eip_address(
            m.AllocateEipAddressRequest(region_id=self._region)
        ).body
        ecs.associate_eip_address(m.AssociateEipAddressRequest(
            region_id=self._region, allocation_id=alloc.allocation_id,
            instance_id=server.instance_id, instance_type="EcsInstance",
        ))
        return IpRef(ip=alloc.eip_address, allocation_id=alloc.allocation_id)

    @_api
    def get_server(self, server: ServerRef) -> ServerState:
        ecs, m = self._clients(), self._models()
        insts = ecs.describe_instances(m.DescribeInstancesRequest(
            region_id=self._region, instance_ids=f'["{server.instance_id}"]',
        )).body.instances.instance
        if not insts:
            raise ProvisionError("FP-2005", f"instance {server.instance_id} not found in {self._region}")
        inst = insts[0]
        public_ip = getattr(inst, "eip_address", None) and inst.eip_address.ip_address
        if not public_ip:
            public_ip = getattr(inst, "public_ip_address", None) and inst.public_ip_address
        private_ip = None
        if getattr(inst, "vpc_attributes", None) and inst.vpc_attributes.private_ip_address:
            ips = inst.vpc_attributes.private_ip_address.ip_address or []
            private_ip = ips[0] if ips else None
        return ServerState(
            ref=server,
            status=_STATUS_MAP.get(inst.status, ServerStatus.CREATING),
            public_ip=IpRef(ip=public_ip) if public_ip else None,
            private_ip=private_ip,
            message=inst.status,
        )

    @_api
    def release_server(self, server: ServerRef) -> None:
        ecs, m = self._clients(), self._models()
        ecs.delete_instance(m.DeleteInstanceRequest(
            region_id=self._region, instance_id=server.instance_id, force=True,
        ))
        # 随实例解绑并释放 EIP（best-effort：未绑定过则跳过）
        bound = ecs.describe_eip_addresses(
            m.DescribeEipAddressesRequest(region_id=self._region, instance_id=server.instance_id)
        ).body.eip_addresses.eip_address
        if bound:
            ecs.release_eip_address(m.ReleaseEipAddressRequest(
                region_id=self._region, allocation_id=bound[0].allocation_id,
            ))

    @_api
    def bootstrap(self, server: ServerRef, spec: BootstrapSpec) -> None:
        if spec.cloud_init_userdata:
            raise ProvisionError(
                "FP-4001",
                "阿里云 UserData 仅能在创建时指定；请改用 --install-cmd（RunCommand）或重建实例",
            )
        ecs, m = self._clients(), self._models()
        if spec.ssh_public_key:
            key_name = f"fp-kp-{re.sub(r'[^a-zA-Z0-9-]', '', server.instance_id)[:40]}"
            try:
                ecs.import_key_pair(m.ImportKeyPairRequest(
                    region_id=self._region, key_pair_name=key_name,
                    public_key_body=spec.ssh_public_key,
                ))
            except Exception as e:  # 已存在同名 key → 直接复用
                if "Duplicate" not in str(e):
                    raise
            ecs.attach_key_pair(m.AttachKeyPairRequest(
                region_id=self._region, key_pair_name=key_name,
                instance_ids=f'["{server.instance_id}"]',
            ))
        if spec.install_commands:
            ecs.run_command(m.RunCommandRequest(
                region_id=self._region, type_="RunShellScript",
                command_content="\n".join(spec.install_commands),
                instance_ids=f'["{server.instance_id}"]',
                name="fusion-provision-bootstrap",
            ))
