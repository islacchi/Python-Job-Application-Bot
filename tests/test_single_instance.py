"""Tests for the single-instance guard."""

from __future__ import annotations

import uuid

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.single_instance import SingleInstance


def test_first_instance_acquires():
    key = f"JobApplyBot-test-{uuid.uuid4()}"
    guard = SingleInstance(key)
    try:
        assert guard.try_acquire()
    finally:
        guard.close()


def test_second_instance_signals_first():
    assert QApplication.instance() is not None
    key = f"JobApplyBot-test-{uuid.uuid4()}"
    first = SingleInstance(key)
    second = SingleInstance(key)
    try:
        assert first.try_acquire()
        fired = []
        first.activated.connect(lambda: fired.append(True))
        assert not second.try_acquire()
        QTest.qWait(100)
        assert fired
    finally:
        first.close()
