"""Marketplace data shared by offline evidence, isolated reads and posting."""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from .contracts import Id, Problem, check

DAY = 86400
WINDOW = 28 * DAY

INVALID = (
    Problem,
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    AttributeError,
    RecursionError,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Manifest(Strict):
    job: Id | None = None
    destination: int = Field(gt=0)
    packages: list[int] = Field(min_length=1)


@dataclass(frozen=True)
class Fact:
    reference: str
    accepted: int | None = None
    quantities: tuple[tuple[str, int], ...] = ()
    boxes: tuple[str, ...] = ()
    cancelled: bool = False
    destination: str = ""
    declared: tuple[tuple[str, int], ...] = ()


def validate_units(fact):
    check(
        fact.reference
        and not fact.boxes
        and fact.quantities
        and all(
            isinstance(s, str) and s and type(q) is int and 0 < q <= 999999
            for s, q in fact.quantities
        )
        and len({s for s, _ in fact.quantities}) == len(fact.quantities)
    )


def number(value):
    check(type(value) is int and 0 <= value <= 2**63 - 1)
    return value


def positive(value):
    check(number(value) > 0)
    return value
