"""Qt stylesheet template shared by the dark and light themes."""

from string import Template

TEMPLATE = Template(
    r"""
QWidget {
    background-color: $background;
    color: $text;
    font-size: 13px;
}
QMainWindow, QDialog {
    background-color: $background;
}
QTabWidget::pane {
    border: 1px solid $border;
    border-radius: 8px;
    background-color: $surface;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: $text_muted;
    padding: 9px 18px;
    margin-right: 4px;
    border: 1px solid transparent;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
}
QTabBar::tab:hover {
    color: $text;
    background: $surface_alt;
}
QTabBar::tab:selected {
    color: $text;
    background: $surface;
    border: 1px solid $border;
    border-bottom-color: $surface;
}
QGroupBox {
    border: 1px solid $border;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: $text_muted;
}
QLabel {
    background: transparent;
}
QLabel[muted="true"] {
    color: $text_muted;
}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {
    background-color: $surface_alt;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 5px 7px;
    selection-background-color: $accent;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: $accent;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QComboBox:disabled {
    color: $text_muted;
    background-color: $background;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: $surface_alt;
    border: 1px solid $border;
    selection-background-color: $accent;
}
QPushButton {
    background-color: $surface_alt;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px 14px;
    min-height: 18px;
}
QPushButton:hover {
    border-color: $accent;
}
QPushButton:pressed {
    background-color: $background;
}
QPushButton:disabled {
    color: $text_muted;
    border-color: $border;
}
QPushButton[accent="true"] {
    background-color: $accent;
    border-color: $accent;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[accent="true"]:hover {
    background-color: $accent_hover;
    border-color: $accent_hover;
}
QPushButton[accent="true"]:pressed {
    background-color: $accent_pressed;
}
QPushButton[danger="true"] {
    color: $danger;
    border-color: $danger;
}
QCheckBox, QRadioButton {
    background: transparent;
    spacing: 7px;
}
QCheckBox::indicator, QRadioButton::indicator {
    width: 15px;
    height: 15px;
    border: 1px solid $border;
    border-radius: 4px;
    background: $surface_alt;
}
QRadioButton::indicator {
    border-radius: 8px;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: $accent;
    border-color: $accent;
}
QTableWidget, QTableView, QListWidget, QTreeWidget {
    background-color: $surface;
    alternate-background-color: $surface_alt;
    border: 1px solid $border;
    border-radius: 8px;
    gridline-color: $border;
    selection-background-color: $accent;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: $surface_alt;
    color: $text_muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px 8px;
    font-weight: 600;
}
QTableCornerButton::section {
    background-color: $surface_alt;
    border: none;
}
QProgressBar {
    background-color: $surface_alt;
    border: 1px solid $border;
    border-radius: 6px;
    text-align: center;
    height: 16px;
}
QProgressBar::chunk {
    background-color: $accent;
    border-radius: 5px;
}
QScrollBar:vertical {
    background: transparent;
    width: 11px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: $border;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: $text_muted;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 11px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: $border;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: $text_muted;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QSplitter::handle {
    background: $border;
    width: 1px;
    height: 1px;
}
QStatusBar {
    background: $surface;
    border-top: 1px solid $border;
    color: $text_muted;
}
QMenuBar {
    background: $surface;
    border-bottom: 1px solid $border;
}
QMenuBar::item {
    padding: 5px 10px;
    background: transparent;
}
QMenuBar::item:selected {
    background: $surface_alt;
    border-radius: 4px;
}
QMenu {
    background: $surface;
    border: 1px solid $border;
    padding: 4px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 4px;
}
QMenu::item:selected {
    background: $accent;
    color: #ffffff;
}
QLabel[statValue="true"] {
    font-size: 20px;
    font-weight: 700;
    color: $text;
    background: transparent;
}
QFrame[stat="true"] {
    background-color: $surface_alt;
    border: 1px solid $border;
    border-radius: 8px;
}
QToolTip {
    background: $surface_alt;
    color: $text;
    border: 1px solid $border;
    padding: 4px;
}
QMessageBox {
    background: $surface;
}
"""
)
