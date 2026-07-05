"""openwebagent: 단독소유 샌드박스 stale-lease steal(OH_STEAL_STALE_LEASE) 테스트.

conversation_lease 는 `from openhands.sdk import get_logger` 만 외부 의존 → SDK 를 스텁하고
모듈을 파일 경로로 로드해, filelock 만으로 호스트에서 격리 실행한다(무거운 SDK/이미지 불요)."""
import importlib.util
import json
import logging
import sys
import time
import types
from pathlib import Path

import pytest

# openhands.sdk.get_logger 스텁
if "openhands.sdk" not in sys.modules:
    _oh = sys.modules.setdefault("openhands", types.ModuleType("openhands"))
    if not hasattr(_oh, "__path__"):
        _oh.__path__ = []  # namespace package
    _sdk = types.ModuleType("openhands.sdk")
    _sdk.get_logger = logging.getLogger
    sys.modules["openhands.sdk"] = _sdk

_MOD = Path(__file__).resolve().parents[1] / "openhands" / "agent_server" / "conversation_lease.py"
_spec = importlib.util.spec_from_file_location("_cl_under_test", _MOD)
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


def _foreign_lease(d, *, ttl=1000.0, gen=3):
    (d / L.LEASE_FILE_NAME).write_text(json.dumps(
        {"owner_instance_id": "OTHER", "generation": gen, "expires_at": time.time() + ttl}
    ))


def test_fence_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STEAL_STALE_LEASE", False)
    _foreign_lease(tmp_path)
    lease = L.ConversationLease(conversation_dir=tmp_path, owner_instance_id="ME")
    with pytest.raises(L.ConversationLeaseHeldError):
        lease.claim()


def test_steal_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STEAL_STALE_LEASE", True)
    _foreign_lease(tmp_path, gen=3)
    lease = L.ConversationLease(conversation_dir=tmp_path, owner_instance_id="ME")
    claim = lease.claim()                      # raise 안 함(steal)
    assert claim.takeover is True
    assert claim.generation == 4               # 3 → +1
    payload = json.loads((tmp_path / L.LEASE_FILE_NAME).read_text())
    assert payload["owner_instance_id"] == "ME"


def test_expired_foreign_lease_taken_over_regardless(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STEAL_STALE_LEASE", False)
    _foreign_lease(tmp_path, ttl=-10, gen=7)   # 이미 만료 → 플래그 없어도 takeover
    lease = L.ConversationLease(conversation_dir=tmp_path, owner_instance_id="ME")
    claim = lease.claim()
    assert claim.takeover is True and claim.generation == 8


def test_same_owner_keeps_generation(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STEAL_STALE_LEASE", False)
    (tmp_path / L.LEASE_FILE_NAME).write_text(json.dumps(
        {"owner_instance_id": "ME", "generation": 5, "expires_at": time.time() + 1000}
    ))
    lease = L.ConversationLease(conversation_dir=tmp_path, owner_instance_id="ME")
    claim = lease.claim()
    assert claim.takeover is False and claim.generation == 5
