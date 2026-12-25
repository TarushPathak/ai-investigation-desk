import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from investigation_desk.ai.model import QwenModel
from investigation_desk.core.database import EvidenceDatabase
from investigation_desk.ui.main_window import MainWindow

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("AI Investigation Desk")
    DATA_DIR.mkdir(exist_ok=True)
    db = EvidenceDatabase(str(DATA_DIR / "investigation.db"))
    if not db.get_user("investigator"):
        db.create_user("investigator", "IO")
    window = MainWindow(db, QwenModel(), user_role=db.get_user("investigator")["role"])
    window.show()
    sys.exit(app.exec())
