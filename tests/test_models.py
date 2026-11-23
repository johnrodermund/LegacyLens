"""Request checks that run before any text reaches a path or a container."""

import pytest
from pydantic import ValidationError

from legacy_lens.sandbox.models import InspectRequest, MeasureRequest, TestRequest

TARGET = "org.apache.ofbiz.accounting.util.UtilAccounting"


@pytest.mark.parametrize("model", [InspectRequest, TestRequest, MeasureRequest])
def test_test_class_cannot_be_the_target(model):
    # The file would then be compiled in place of the class it is meant to test.
    with pytest.raises(ValidationError, match="target"):
        model(source="class X {}", test_class=TARGET, target=TARGET)
    model(source="class X {}", test_class=TARGET + "Test", target=TARGET)


def test_merge_request_caps_both_sources():
    from legacy_lens.sandbox.models import MAX_SOURCE_BYTES, MergeRequest

    MergeRequest(source="x", test_class="p.FooTest", add="y")
    with pytest.raises(ValidationError):
        MergeRequest(source="x", test_class="p.FooTest", add="y" * (MAX_SOURCE_BYTES + 1))
