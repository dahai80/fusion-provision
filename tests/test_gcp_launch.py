"""Exercise the GCP request boundary offline, with no ADC or network calls."""
import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fusion_provision.adapters.base import ProvisionError
from fusion_provision.adapters.gcp import GcpProvider
from fusion_provision.domain.models import BootstrapSpec, CreateServerReq, ServerRef


def _provider():
    p = GcpProvider("offline")
    p._sdk = SimpleNamespace(**{name: SimpleNamespace for name in (
        "Instance", "AttachedDisk", "AttachedDiskInitializeParams", "NetworkInterface",
        "Metadata", "Items",
    )})
    p._instances = Mock()
    p._instances.insert.return_value.result.return_value = None
    return p


def _create(provider):
    req = CreateServerReq(
        provider="gcp", region="us-central1", instance_type="e2-medium",
        image_id="projects/debian-cloud/global/images/family/debian-12",
        client_token="a34c382f-3db5-470a-ab09-79fcc6f8d019",
    )
    ref = provider.create_server(req)
    args = provider._instances.insert.call_args.kwargs
    assert args["request_id"] == req.client_token == ref.client_token
    assert args["instance_resource"].name == ref.instance_id
    return args["instance_resource"]


def test_uuid_request_id_yields_valid_instance_name():
    name = _create(_provider()).name
    assert re.fullmatch(r"[a-z](?:[-a-z0-9]{0,61}[a-z0-9])?", name)
    assert name == _create(_provider()).name


def test_default_network_is_not_a_nic_name():
    (nic,) = _create(_provider()).network_interfaces
    assert getattr(nic, "network", None) == "global/networks/default"
    assert not getattr(nic, "name", None)


def test_bootstrap_observes_metadata_operation_failure():
    p = _provider()
    p._instances.get.return_value.metadata = SimpleNamespace(items=[], fingerprint=b"abc")
    result = p._instances.set_metadata.return_value.result
    result.side_effect = RuntimeError("metadata operation failed")
    ref = ServerRef("gcp", "us-central1", "fp-demo", "demo", "us-central1-a")
    with pytest.raises(ProvisionError):
        p.bootstrap(ref, BootstrapSpec(install_commands=("echo ready",)))
    result.assert_called_once_with(timeout=300)


def test_sdk_ip_fields_and_access_config_operation():
    # The actual compute_v1 types catch unsupported keyword arguments.
    sdk = pytest.importorskip("google.cloud.compute_v1")
    p = _provider()
    p._sdk = sdk
    ref = ServerRef("gcp", "us-central1", "fp-demo", "demo", "us-central1-a")
    p._addresses = Mock()
    p._addresses.get.return_value = sdk.Address(address="192.0.2.11")
    op = p._instances.add_access_config.return_value
    op.result.return_value = None
    allocated = p.allocate_ip(ref)
    request = sdk.AddAccessConfigInstanceRequest(**p._instances.add_access_config.call_args.kwargs)
    assert request.network_interface == "nic0"
    assert request.access_config_resource.nat_i_p == allocated.ip == "192.0.2.11"
    op.result.assert_called_once_with(timeout=300)

    private = sdk.NetworkInterface(network_i_p="10.0.0.5")
    p._instances.get.return_value = sdk.Instance(network_interfaces=[private], status="RUNNING")
    assert p.get_server(ref).private_ip == "10.0.0.5"
    assert p.get_server(ref).public_ip is None
    p._instances.get.return_value.network_interfaces[0].access_configs.append(request.access_config_resource)
    assert p.get_server(ref).public_ip == allocated
