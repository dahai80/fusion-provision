"""台账幂等回归测试（纯本地，无云 API 调用）。"""
from pathlib import Path

import pytest

from fusion_provision.domain.models import ServerRef, ServerStatus
from fusion_provision.store.ledger import Ledger


@pytest.fixture()
def ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "ledger.db")


def _ref(token="t1", iid="i-1"):
    return ServerRef(provider="aliyun", region="cn-hangzhou", instance_id=iid, client_token=token)


def test_register_idempotent_by_token(ledger):
    assert ledger.try_register(_ref()) is True
    assert ledger.try_register(_ref()) is False  # 同 client_token 不重复登记


def test_register_unique_by_instance_id(ledger):
    assert ledger.try_register(_ref("t1", "i-1")) is True
    assert ledger.try_register(_ref("t2", "i-1")) is False  # 同实例不同 token 拒绝


def test_find_and_update(ledger):
    ledger.try_register(_ref())
    assert ledger.find_by_token("t1").status is ServerStatus.CREATING
    assert ledger.find_by_token("nope") is None
    ledger.update_state("t1", ServerStatus.RUNNING, public_ip="1.2.3.4", allocation_id="eip-9")
    s = ledger.find_by_token("t1")
    assert s.status is ServerStatus.RUNNING
    assert s.public_ip.ip == "1.2.3.4"
    assert s.public_ip.allocation_id == "eip-9"


def test_list_active_filters_released(ledger):
    ledger.try_register(_ref("t1", "i-1"))
    ledger.try_register(_ref("t2", "i-2"))
    ledger.update_state("t2", ServerStatus.RELEASED, message="done")
    ids = [s.ref.instance_id for s in ledger.list_active()]
    assert ids == ["i-1"]
