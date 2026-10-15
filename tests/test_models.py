"""Generated v2 shape coverage, notably required-but-nullable fields."""

import pytest
from pydantic import ValidationError

from airbeld._generated import (
    BatchReadingsResponseV2,
    BatchScoresEntryV2,
    DeviceV2List,
    LegacyDeviceId,
    ReadingValue,
)
from airbeld.models import ResolvedDeviceId


def test_generated_legacy_fields_optional_facade_fields_required():
    assert LegacyDeviceId().id is None
    assert LegacyDeviceId().uid is None
    assert ResolvedDeviceId.model_fields["id"].is_required()
    assert ResolvedDeviceId.model_fields["uid"].is_required()
    with pytest.raises(ValidationError):
        ResolvedDeviceId()


def test_nullable_reading_value():
    reading = ReadingValue(timestamp="2026-10-15T12:00:00Z", value=None)
    assert reading.value is None


def test_nullable_scores():
    entry = BatchScoresEntryV2(uid="unit", status="forbidden", iaq=None, comfort=None)
    assert entry.iaq is None and entry.comfort is None


def test_required_nullable_batch_window():
    result = BatchReadingsResponseV2(
        period="latest", start=None, end=None, truncatedTo=None, results=[]
    )
    assert result.truncated_to is None
    with pytest.raises(ValidationError):
        BatchReadingsResponseV2(period="latest", results=[])


def test_device_v2_uuid_and_freshness():
    device = DeviceV2List(
        uid="unit",
        name="hardware",
        displayName="Office",
        sectorUuid="00000000-0000-0000-0000-000000000001",
        lastSeen=None,
        stale=True,
    )
    assert str(device.sector_uuid) == "00000000-0000-0000-0000-000000000001"
    assert device.stale and device.last_seen is None
