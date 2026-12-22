"""
etl_checks.py
Tiny helper used by every validation step so that a failed check is always
reported loudly and never silently ignored.

Location : <project root>/src/data_pipeline/etl_checks.py
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List

log = logging.getLogger("etl.checks")


class EtlError(Exception):
    """Base class for all pipeline failures."""


class ValidationError(EtlError):
    """One or more validation checks failed."""


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


class CheckList:
    def __init__(self, context: str):
        self.context = context
        self.items: List[Check] = []

    def add(self, name: str, passed: bool, detail: str = "") -> bool:
        self.items.append(Check(name, bool(passed), detail))
        level = logging.INFO if passed else logging.ERROR
        log.log(level, "[%s] %-4s %s %s", self.context,
                "PASS" if passed else "FAIL", name, f"({detail})" if detail else "")
        return bool(passed)

    def expect_equal(self, name: str, actual, expected) -> bool:
        return self.add(name, actual == expected, f"actual={actual}, expected={expected}")

    def expect_zero(self, name: str, actual) -> bool:
        return self.add(name, actual == 0, f"actual={actual}, expected=0")

    @property
    def failed(self) -> List[Check]:
        return [c for c in self.items if not c.passed]

    def raise_if_failed(self) -> None:
        if self.failed:
            names = "; ".join(f"{c.name} ({c.detail})" for c in self.failed)
            raise ValidationError(f"{self.context}: {len(self.failed)} check(s) failed: {names}")
