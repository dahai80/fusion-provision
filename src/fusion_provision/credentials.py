# Provider credential resolution.
# Single point mapping from provider name to env-backed config. Env reads go
# through fusion_core.config.get_env (config-conventions §1: no scattered
# os.environ reads). Vendor AK/SK are provider secrets, not gateway client
# keys, so client_key() does not apply here.
from __future__ import annotations

import logging
from typing import Any

from fusion_core.config import get_env

from .adapters.base import ProvisionError

logger = logging.getLogger(__name__)

_PROVIDERS: dict[str, tuple[str, ...]] = {
    "gcp": ("GCP_PROJECT_ID",),
    "aliyun": ("ALIYUN_ACCESS_KEY_ID", "ALIYUN_ACCESS_KEY_SECRET"),
    "oci": ("OCI_COMPARTMENT_ID", "OCI_PROFILE", "OCI_REGION"),
}


def env_names(provider: str) -> tuple[str, ...]:
    # Env variable names a provider consumes, in canonical order.
    if provider not in _PROVIDERS:
        raise ProvisionError(
            "FP-1002", f"unknown provider: {provider} (supported: gcp, aliyun, oci)"
        )
    return _PROVIDERS[provider]


def resolve_provider_config(provider: str, region: str = "") -> dict[str, Any]:
    # Resolve one provider's constructor kwargs from env, no secrets in logs.
    logger.info("resolving provider config: provider=%s envs=%s", provider, list(env_names(provider)))
    if provider == "gcp":
        return {"project_id": get_env("GCP_PROJECT_ID", "")}
    if provider == "aliyun":
        return {
            "access_key_id": get_env("ALIYUN_ACCESS_KEY_ID", ""),
            "access_key_secret": get_env("ALIYUN_ACCESS_KEY_SECRET", ""),
            "region": region,
        }
    if provider == "oci":
        return {
            "compartment_id": get_env("OCI_COMPARTMENT_ID", ""),
            "profile": get_env("OCI_PROFILE", "DEFAULT"),
            "region": get_env("OCI_REGION", ""),
        }
    raise ProvisionError(
        "FP-1002", f"unknown provider: {provider} (supported: gcp, aliyun, oci)"
    )
