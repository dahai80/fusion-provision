"""Credential resolution delegates to fusion-core config single-point accessor."""
import pytest

from fusion_provision.credentials import resolve_provider_config


def test_aliyun_reads_ak_sk_from_env(monkeypatch):
    monkeypatch.setenv("ALIYUN_ACCESS_KEY_ID", "aki-test")
    monkeypatch.setenv("ALIYUN_ACCESS_KEY_SECRET", "aks-test")
    cfg = resolve_provider_config("aliyun", region="cn-hangzhou")
    assert cfg == {
        "access_key_id": "aki-test",
        "access_key_secret": "aks-test",
        "region": "cn-hangzhou",
    }


def test_missing_keys_resolve_empty(monkeypatch):
    for k in ("ALIYUN_ACCESS_KEY_ID", "ALIYUN_ACCESS_KEY_SECRET"):
        monkeypatch.delenv(k, raising=False)
    cfg = resolve_provider_config("aliyun", region="cn-hangzhou")
    assert cfg["access_key_id"] == ""
    assert cfg["access_key_secret"] == ""


def test_gcp_reads_project_id(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "proj-1")
    cfg = resolve_provider_config("gcp", region="us-central1")
    assert cfg == {"project_id": "proj-1"}


def test_oci_reads_compartment_profile_region(monkeypatch):
    monkeypatch.setenv("OCI_COMPARTMENT_ID", "ocid1.c1")
    monkeypatch.delenv("OCI_PROFILE", raising=False)
    monkeypatch.delenv("OCI_REGION", raising=False)
    cfg = resolve_provider_config("oci", region="ignored")
    assert cfg == {"compartment_id": "ocid1.c1", "profile": "DEFAULT", "region": ""}


def test_unknown_provider_raises(monkeypatch):
    from fusion_provision.adapters.base import ProvisionError

    with pytest.raises(ProvisionError) as e:
        resolve_provider_config("azure", region="x")
    assert e.value.code == "FP-1002"
