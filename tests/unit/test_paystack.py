import json

import httpx
import pytest

from app.payments.base import ProviderTimeout
from app.payments.paystack import PaystackProvider


def build(handler) -> PaystackProvider:
    return PaystackProvider("sk_test_x", client=httpx.Client(
        transport=httpx.MockTransport(handler), base_url="https://api.paystack.co"))


def test_transfer_success_and_failed_statuses():
    def handler(request):
        if json.loads(request.content)["reference"] == "ok":
            return httpx.Response(200, json={"status": True, "data": {"status": "success"}})
        return httpx.Response(200, json={"status": True, "data": {
            "status": "failed", "gateway_response": "Declined"}})

    provider = build(handler)
    assert provider.transfer(reference="ok", amount=100, recipient_code="RCP_1", reason="x").status == "success"
    failed = provider.transfer(reference="bad", amount=100, recipient_code="RCP_1", reason="x")
    assert failed.status == "failed"
    assert failed.error == "Declined"


def test_server_error_is_unknown_outcome():
    provider = build(lambda request: httpx.Response(503, json={"status": False}))
    with pytest.raises(ProviderTimeout):
        provider.transfer(reference="r1", amount=100, recipient_code="RCP_1", reason="x")


def test_duplicate_reference_is_verified_not_failed():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(400, json={"status": False, "message": "Duplicate Transaction Reference"})
        return httpx.Response(200, json={"status": True, "data": {"status": "success"}})

    result = build(handler).transfer(reference="dup", amount=100, recipient_code="RCP_1", reason="x")
    assert result.status == "success"
    assert calls == [("POST", "/transfer"), ("GET", "/transfer/verify/dup")]


def test_verify_transfer_maps_reversed():
    provider = build(lambda request: httpx.Response(
        200, json={"status": True, "data": {"status": "reversed"}}))
    assert provider.verify_transfer("r2").status == "reversed"
