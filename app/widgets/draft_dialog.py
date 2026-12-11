"""Modal dialog for reviewing a generated application draft."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class DraftDialog(QDialog):
    """Show a draft and let the user approve, skip it, or quit the batch."""

    def __init__(
        self,
        job: dict[str, str],
        result: dict[str, Any],
        send_mode: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.decision = "skip"
        self.result = dict(result)
        self._send_mode = send_mode
        self.setWindowTitle(f"Review draft — {job.get('company', '')} / {job.get('role', '')}")
        self.setModal(True)
        self.resize(720, 560)
        self._build_ui(job)

    def _build_ui(self, job: dict[str, str]) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        details = QFormLayout()
        details.addRow("Company:", QLabel(job.get("company", "")))
        details.addRow("Role:", QLabel(job.get("role", "")))
        details.addRow("Recipient:", QLabel(job.get("hr_email", "")))
        details.addRow("Applicant:", QLabel(str(self.result.get("applicant_name", ""))))
        details.addRow("Fit score:", QLabel(str(self.result.get("fit_score", ""))))
        skills = self.result.get("matched_skills") or []
        details.addRow("Matched skills:", QLabel(", ".join(skills) if skills else "(none)"))
        layout.addLayout(details)

        layout.addWidget(QLabel("Subject"))
        self.subject_edit = QLineEdit(str(self.result.get("subject", "")))
        layout.addWidget(self.subject_edit)

        layout.addWidget(QLabel("Email body"))
        self.body_edit = QPlainTextEdit(str(self.result.get("body", "")))
        layout.addWidget(self.body_edit, 1)

        buttons = QHBoxLayout()
        quit_btn = QPushButton("Quit batch")
        quit_btn.setProperty("danger", True)
        skip_btn = QPushButton("Skip")
        approve_btn = QPushButton("Send email" if self._send_mode else "Approve (dry-run)")
        approve_btn.setProperty("accent", True)
        approve_btn.setDefault(True)

        quit_btn.clicked.connect(self._quit)
        skip_btn.clicked.connect(self._skip)
        approve_btn.clicked.connect(self._approve)

        buttons.addWidget(quit_btn)
        buttons.addStretch(1)
        buttons.addWidget(skip_btn)
        buttons.addWidget(approve_btn)
        layout.addLayout(buttons)

        hint = QLabel(
            "Edits to the subject and body are used for this draft only. "
            "Nothing is sent unless the run is in send mode."
        )
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        layout.addWidget(hint)

    # -- actions ----------------------------------------------------------
    def _approve(self) -> None:
        self.result["subject"] = self.subject_edit.text().strip()
        self.result["body"] = self.body_edit.toPlainText().strip()
        self.decision = "send"
        self.accept()

    def _skip(self) -> None:
        self.decision = "skip"
        self.accept()

    def _quit(self) -> None:
        self.decision = "quit"
        self.accept()

    def reject(self) -> None:  # noqa: N802 - Qt API
        self.decision = "skip"
        super().reject()
