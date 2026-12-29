"""极薄 CLI 入口：仅参数解析与调用 adapter/ledger，禁止业务编排。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ..adapters.aliyun import AliyunProvider
from ..adapters.base import ProvisionError
from ..adapters.gcp import GcpProvider
from ..adapters.oci import OciProvider
from ..domain.models import BootstrapSpec, ServerStatus
from ..store.ledger import Ledger

LEDGER_PATH = Path(os.environ.get("FUSION_PROVISION_DB", "~/.fusion/provision/ledger.db")).expanduser()


def _provider(name: str, region: str):
    if name == "gcp":
        return GcpProvider(project_id=os.environ.get("GCP_PROJECT_ID", ""))
    if name == "aliyun":
        return AliyunProvider(
            access_key_id=os.environ.get("ALIYUN_ACCESS_KEY_ID", ""),
            access_key_secret=os.environ.get("ALIYUN_ACCESS_KEY_SECRET", ""),
            region=region,
        )
    if name == "oci":
        return OciProvider(
            compartment_id=os.environ.get("OCI_COMPARTMENT_ID", ""),
            profile=os.environ.get("OCI_PROFILE", "DEFAULT"),
            region=os.environ.get("OCI_REGION", ""),
        )
    raise ProvisionError("FP-1002", f"unknown provider: {name} (supported: gcp, aliyun, oci)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fusion-provision")
    parser.add_argument("command",
                        choices=["list-offers", "create", "ip", "status", "bootstrap", "release"])
    parser.add_argument("--provider", default="gcp")
    parser.add_argument("--region", default="us-central1")
    parser.add_argument("--zone", default="", help="GCP zone；缺省由适配器派生 {region}-a")
    parser.add_argument("--instance-type", default="")
    parser.add_argument("--image-id", default="")
    parser.add_argument("--client-token", default="")
    parser.add_argument("--instance-id", default="")
    parser.add_argument("--db", type=Path, default=LEDGER_PATH)
    parser.add_argument("--vswitch-id", default="", help="aliyun VPC 交换机 / OCI 子网 ID")
    parser.add_argument("--security-group-id", default="", help="aliyun 安全组 / OCI NSG ID")
    parser.add_argument("--ssh-key", default="", help="bootstrap: SSH 公钥全文")
    parser.add_argument("--userdata", default="", help="bootstrap: cloud-init userdata")
    parser.add_argument("--install-cmd", action="append", default=[], help="bootstrap: 可重复，按序执行")
    args = parser.parse_args(argv)

    try:
        ledger = Ledger(args.db)
        p = _provider(args.provider, args.region)
        if args.command == "list-offers":
            out = p.list_offers(args.region)
        elif args.command == "create":
            ref = p.create_server(_make_req(args))
            fresh = ledger.try_register(ref)
            if not fresh:
                prev = ledger.find_by_token(args.client_token)
                print(json.dumps({"deduplicated": True, "state": _dump(prev)}, ensure_ascii=False))
                return 0
            out = ref
        elif args.command == "ip":
            ref = _require_ref(ledger, args)
            out = p.allocate_ip(ref)
            ledger.update_state(ref.client_token, ServerStatus.RUNNING, public_ip=out.ip, allocation_id=out.allocation_id)
        elif args.command == "status":
            out = p.get_server(_require_ref(ledger, args)) if args.instance_id else ledger.list_active()
        elif args.command == "bootstrap":
            ref = _require_ref(ledger, args)
            if not (args.ssh_key or args.userdata or args.install_cmd):
                raise ProvisionError("FP-4002", "bootstrap 需至少一项：--ssh-key / --userdata / --install-cmd")
            p.bootstrap(ref, BootstrapSpec(ssh_public_key=args.ssh_key or None,
                                           cloud_init_userdata=args.userdata or None,
                                           install_commands=tuple(args.install_cmd)))
            out = {"bootstrapped": ref.instance_id}
        elif args.command == "release":
            ref = _require_ref(ledger, args)
            p.release_server(ref)
            ledger.update_state(ref.client_token, ServerStatus.RELEASED, message="released")
            out = {"released": ref.instance_id}
        else:  # pragma: no cover
            out = None
        print(json.dumps(_dump(out), ensure_ascii=False, indent=2, default=str))
        return 0
    except ProvisionError as e:
        print(json.dumps({"error": e.code, "message": str(e)}), file=sys.stderr)
        return 1


def _make_req(args) -> "CreateServerReq":
    from ..domain.models import CreateServerReq
    import uuid
    return CreateServerReq(
        provider=args.provider, region=args.region, zone=args.zone or None,
        instance_type=args.instance_type, image_id=args.image_id,
        client_token=args.client_token or uuid.uuid4().hex,
        vswitch_id=args.vswitch_id or None,
        security_group_id=args.security_group_id or None,
    )


def _require_ref(ledger: Ledger, args) -> "ServerRef":
    state = ledger.find_by_token(args.client_token) if args.client_token else None
    if state is None and args.instance_id:
        for s in ledger.list_active():
            if s.ref.instance_id == args.instance_id:
                state = s
                break
    if state is None:
        raise ProvisionError("FP-2005", "instance not found in ledger (--client-token or --instance-id required)")
    return state.ref


def _dump(obj):
    if obj is None:
        return None
    if isinstance(obj, list):
        return [_dump(o) for o in obj]
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _dump(v) for k, v in obj.__dict__.items()}
    return obj


if __name__ == "__main__":
    sys.exit(main())
