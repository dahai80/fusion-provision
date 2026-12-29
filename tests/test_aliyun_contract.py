"""阿里云适配器契约测试（离线：不触网）。

真实链路（海外 region create→bootstrap→ip→release 幂等 2 次）需国际账号 AK/SK，
按 Issue #1 验收标准同款流程执行。
"""
import pytest

from src.adapters.aliyun import AliyunProvider
from src.adapters.base import CloudProvider, ProvisionError
from src.domain.models import BootstrapSpec, CreateServerReq


def test_missing_credentials_rejected():
    with pytest.raises(ProvisionError) as e:
        AliyunProvider("", "sk")
    assert e.value.code == "FP-1001"
    with pytest.raises(ProvisionError) as e:
        AliyunProvider("ak", "")
    assert e.value.code == "FP-1001"


def test_protocol_conformance():
    assert isinstance(AliyunProvider("ak", "sk"), CloudProvider)


def test_create_validation_before_sdk_load():
    """参数校验先于 SDK 加载：SDK 未装也必须返回 FP-2002 而非 FP-1003。"""
    p = AliyunProvider("ak", "sk")
    req = CreateServerReq(provider="aliyun", region="ap-southeast-1",
                          instance_type="", image_id="", client_token="t1")
    with pytest.raises(ProvisionError) as e:
        p.create_server(req)
    assert e.value.code == "FP-2002"


def test_create_requires_vpc_params():
    p = AliyunProvider("ak", "sk")
    req = CreateServerReq(provider="aliyun", region="ap-southeast-1",
                          instance_type="ecs.e-c1m1.large", image_id="img-1",
                          client_token="t1")
    with pytest.raises(ProvisionError) as e:
        p.create_server(req)
    assert e.value.code == "FP-2002"
    assert "vswitch" in str(e.value)


def test_clients_requires_region():
    p = AliyunProvider("ak", "sk")
    with pytest.raises(ProvisionError) as e:
        p._clients("")
    assert e.value.code == "FP-1002"


def test_bootstrap_userdata_unsupported_is_typed_error():
    """阿里云 userdata 只能 create 时注入，后置注入必须返回 FP-4002（先于 SDK 加载）。"""
    p = AliyunProvider("ak", "sk")
    with pytest.raises(ProvisionError) as e:
        p.bootstrap(None, BootstrapSpec(cloud_init_userdata="#cloud-config"))
    assert e.value.code == "FP-4002"


def test_inst_name_sanitized():
    assert AliyunProvider._inst_name("tok abc_123") == "fp-tokabc123"
    assert len(AliyunProvider._inst_name("x" * 100)) <= 64
