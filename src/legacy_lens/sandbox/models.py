"""Request and result types shared by the runner service and its client."""

from pydantic import BaseModel, Field, field_validator, model_validator

# A test class is a package plus a capitalised simple name. Checked before the name is
# used to build a path, so request text never reaches the filesystem unchecked.
TEST_CLASS_PATTERN = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*\.[A-Z][A-Za-z0-9_]*$"
METHOD_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]*$"
# Sources travel base64-encoded in one environment variable, which Linux caps at 128 KiB.
MAX_SOURCE_BYTES = 90_000


class _Source(BaseModel):
    source: str = Field(max_length=MAX_SOURCE_BYTES)
    test_class: str = Field(pattern=TEST_CLASS_PATTERN)


class _Targeted(_Source):
    target: str = Field(pattern=TEST_CLASS_PATTERN)

    @model_validator(mode="after")
    def _not_the_target(self):
        # The file would then be compiled in place of the class it is meant to test.
        if self.test_class == self.target:
            raise ValueError("test_class must not be the target")
        return self


class InspectRequest(_Targeted):
    pass


class PruneRequest(_Source):
    drop: list[str] = Field(min_length=1)

    @field_validator("drop")
    @classmethod
    def _names(cls, v: list[str]) -> list[str]:
        import re

        bad = [m for m in v if not re.fullmatch(METHOD_PATTERN, m)]
        if bad:
            raise ValueError(f"not method names: {bad}")
        return v


class MergeRequest(_Source):
    """Adds the test methods of `add` to `source` (round 2 onto round 1's kept class)."""

    add: str = Field(max_length=MAX_SOURCE_BYTES)


class PruneResult(BaseModel):
    source: str
    manifest_before: str
    manifest_after: str


class TestRequest(_Targeted):
    __test__ = False  # not a pytest class
    # Not 1, 2, 3: see tests/test_seeds.py.
    seeds: list[int] = Field(default=[717175380, 450931487, 262913891], min_length=1, max_length=5)


class MeasureRequest(TestRequest):
    seeds: list[int] = Field(default=[789078793, 879450326, 634107106], min_length=1, max_length=5)


class SandboxResult(BaseModel):
    compiled: bool
    compiler_output: str
    inspect_json: str | None
    junit_reports: list[str | None]
    jacoco_xml: str | None
    pit_mutations_xml: str | None
    timed_out: bool
    manifest_before: str
    manifest_after: str
    timings: dict[str, float]
