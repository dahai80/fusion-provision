"""GCP 适配器契约测试（离线：不依赖 google-cloud-compute、不触网）。

真实链路调测（create→bootstrap→ip→release 幂等 2 次）需真实项目凭证，
按 Issue #1 验收标准 4 执行。
"""
import pytest

from fusion_provision.adapters.base import CloudProvider, ProvisionError
from fusion_provision.adapters.gcp import GcpProvider, _api
from fusion_provision.domain.models import CreateServerReq


def test_missing_project_rejected():
    with pytest.raises(ProvisionError) as e:
        GcpProvider("")
    assert e.value.code == "FP-1001"


def test_protocol_conformance():
    assert isinstance(GcpProvider("my-project"), CloudProvider)


def test_zone_derivation():
    assert GcpProvider._zone("us-central1") == "us-central1-a"
    assert GcpProvider._zone("us-central1-f") == "us-central1-f"  # 已是 zone 不改写
    with pytest.raises(ProvisionError):
        GcpProvider._zone("")


def test_instance_name_sanitized_from_client_token():
    assert GcpProvider._inst_name("TOK_ABC-123") == "fp-tokabc-123"
    assert len(GcpProvider._inst_name("x" * 100)) <= 63


def test_clients_without_sdk_or_credentials_raises_typed_error():
    p = GcpProvider("my-project")
    with pytest.raises(ProvisionError) as e:
        p._clients()
    # SDK 未装 → FP-1003；SDK 已装但无 ADC 凭证 → FP-1001
    assert e.value.code in ("FP-1003", "FP-1001")


def test_api_decorator_passthrough_and_wrapping():
    p = GcpProvider("my-project")

    @_api
    def _fp(self_):
        raise ProvisionError("FP-2002", "typed error passes through")

    with pytest.raises(ProvisionError) as e:
        _fp(p)
    assert e.value.code == "FP-2002"

    @_api
    def _boom(self_):
        raise RuntimeError("boom")

    with pytest.raises(ProvisionError) as e:
        _boom(p)
    # SDK 未安装时统一映射 FP-1003；安装后厂商错误为 FP-5001
    assert e.value.code in ("FP-1003", "FP-5001")


def test_create_requires_type_and_image():
    p = GcpProvider("my-project")
    req = CreateServerReq(provider="gcp", region="us-central1",
                          instance_type="", image_id="", client_token="t1")
    with pytest.raises(ProvisionError) as e:
        p.create_server(req)
    assert e.value.code == "FP-2002"
