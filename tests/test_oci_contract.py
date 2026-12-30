"""OCI adapter contract tests (offline: SDK lazy-loaded, no network)."""
import pytest

from fusion_provision.adapters.base import CloudProvider, ProvisionError
from fusion_provision.adapters.oci import OciProvider, _api
from fusion_provision.domain.models import BootstrapSpec, CreateServerReq, ServerRef


def _provider():
    return OciProvider("ocid1.compartment.oc1..test")


def test_missing_compartment_rejected():
    with pytest.raises(ProvisionError) as e:
        OciProvider("")
    assert e.value.code == "FP-1001"


def test_protocol_conformance():
    assert isinstance(_provider(), CloudProvider)


def test_instance_name_sanitized_from_client_token():
    assert OciProvider._inst_name("tok abc+123") == "fp-tokabc123"
    assert len(OciProvider._inst_name("x" * 200)) <= 63


def test_api_decorator_passthrough_and_wrapping():
    p = _provider()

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
    assert e.value.code == "FP-5001"


def test_create_requires_type_and_image():
    p = _provider()
    req = CreateServerReq(provider="oci", region="ap-singapore-1",
                          instance_type="", image_id="", client_token="t1")
    with pytest.raises(ProvisionError) as e:
        p.create_server(req)
    assert e.value.code == "FP-2002"


def test_bootstrap_metadata_unsupported_post_create():
    p = _provider()
    ref = ServerRef(provider="oci", region="ap-singapore-1",
                    instance_id="ocid1.instance.oc1..x", client_token="t1")
    with pytest.raises(ProvisionError) as e:
        p.bootstrap(ref, BootstrapSpec(ssh_public_key="ssh-ed25519 AA"))
    assert e.value.code == "FP-4001"
    with pytest.raises(ProvisionError) as e:
        p.bootstrap(ref, BootstrapSpec(cloud_init_userdata="#cloud-config"))
    assert e.value.code == "FP-4001"
    with pytest.raises(ProvisionError) as e:
        p.bootstrap(ref, BootstrapSpec(install_commands=("apt install htop",)))
    assert e.value.code == "FP-4001"


def test_empty_bootstrap_is_noop():
    p = _provider()
    ref = ServerRef(provider="oci", region="ap-singapore-1",
                    instance_id="ocid1.instance.oc1..x", client_token="t1")
    p.bootstrap(ref, BootstrapSpec())
