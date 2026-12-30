"""Shared values and validation. No storage, network or command registration."""

from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, StringConstraints

MSK = ZoneInfo("Europe/Moscow")
Id = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{24}$")]
Qty = Annotated[int, Field(ge=1, le=999999)]
Count = Annotated[int, Field(ge=0, le=999999)]
MARKETS = ("Ozon", "Wildberries")
Market = Literal["Ozon", "Wildberries"]


class Problem(Exception):
    def __init__(self, msg="Действие недоступно", status=403):
        self.msg, self.status = msg, status


def require(test, msg="Действие недоступно", status=403):
    if not test:
        raise Problem(msg, status)


def check(test, msg="Проверь данные"):
    require(test, msg, 422)


def when(ts):
    return datetime.fromtimestamp(ts, MSK)
