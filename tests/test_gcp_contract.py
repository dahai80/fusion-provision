"""GCP 适配器契约测试：MVP 阶段断言配置门禁与 stub 语义，不触网。"""
import pytest

from src.adapters.base import ProvisionError
from src.adapters.gcp import GcpProvider
from src.domain.models import BootstrapSpec, CreateServerReq


def test_missing_project_rejected():
    with pytest.raises(ProvisionError) as e:
        GcpProvider("")
    assert e.value.code == "FP-1001"


def test_stub_verbs_raise_typed_error():
    p = GcpProvider("my-project")
    req = CreateServerReq(provider="gcp", region="us-central1",
                          instance_type="e2-small", image_id="projects/debian-cloud/global/images/debian-12",
                          client_token="tok-1")
    for fn in (lambda: p.list_offers("us-central1"), lambda: p.create_server(req),
               lambda: p.get_server(None), lambda: p.release_server(None),
               lambda: p.bootstrap(None, BootstrapSpec())):
        with pytest.raises(NotImplementedError):
            fn()


def test_protocol_conformance():
    from src.adapters.base import CloudProvider
    assert isinstance(GcpProvider("my-project"), CloudProvider)
