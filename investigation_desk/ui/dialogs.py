"""Pop-up windows: evidence viewer, correlation, legal provisions, audit trail."""
import os

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import *


class Dialogs:
    def _table(self, title, headers, rows, extra=None):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(800, 450)
        layout = QVBoxLayout(dialog)
        search = QLineEdit(placeholderText="Filter...")
        layout.addWidget(search)
        tree = QTreeWidget()
        tree.setHeaderLabels(headers)
        for row in rows:
            tree.addTopLevelItem(QTreeWidgetItem([str(v if v is not None else "") for v in row]))
        layout.addWidget(tree)

        def apply(text):
            for i in range(tree.topLevelItemCount()):
                item = tree.topLevelItem(i)
                joined = " ".join(item.text(c) for c in range(len(headers))).lower()
                item.setHidden(text.lower() not in joined)

        search.textChanged.connect(apply)
        if extra:
            self._button(layout, extra[0], lambda: (dialog.accept(), extra[1]()))
        dialog.exec()

    def _show_evidence(self, item, _column=0):
        ev = self.db.get_evidence(item.data(0, Qt.ItemDataRole.UserRole))
        box = QDialog(self)
        box.setWindowTitle(ev["filename"])
        box.resize(800, 700)
        layout = QVBoxLayout(box)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        path = ev["original_path"]
        if path.lower().endswith(".pdf") and os.path.exists(path):
            try:
                from PyQt6.QtPdf import QPdfDocument
                from PyQt6.QtPdfWidgets import QPdfView
                pdf = QPdfDocument(box)
                pdf.load(path)
                viewer = QPdfView(box)
                viewer.setDocument(pdf)
                viewer.setPageMode(QPdfView.PageMode.MultiPage)
                viewer.setZoomMode(QPdfView.ZoomMode.FitToWidth)
                tabs.addTab(viewer, "PDF")
            except ImportError:
                pass
        view = QPlainTextEdit(readOnly=True)
        view.setPlainText(f"Path: {path}\nSHA-256: {ev['sha256_hash']}\n"
                          f"Added: {ev['linked_at']} UTC\n\n{ev['ocr_text'] or '(no readable text)'}")
        tabs.addTab(view, "Extracted text")
        box.exec()

    def _correlation(self):
        names = {c["id"]: c["name"] for c in self.db.get_cases() if c["status"] != "removed"}
        found = {}
        for c in self.db.get_correlation_identifiers():
            if c["associated_case_id"] not in names:
                continue
            key = (c["identifier_type"], c["identifier_value"])
            found.setdefault(key, set()).add(c["associated_case_id"])
        rows = [(k, v, len(ids), ", ".join(names.get(i, "?") for i in ids))
                for (k, v), ids in sorted(found.items(), key=lambda x: -len(x[1]))]
        self._table("Cross-Case Correlation", ["Type", "Value", "No. of cases", "Cases"], rows)

    def _provisions(self):
        rows = [(p["provision_code"], p["title"], p["category"], p["description"])
                for p in self.db.get_all_legal_provisions()]
        self._table("Legal Provisions (advisory)", ["Code", "Title", "Category", "Description"],
                    rows, ("Add Provision", self._add_provision))

    def _add_provision(self):
        code, ok = QInputDialog.getText(self, "Provision", "Code (e.g. IT Act s.66D):")
        if not ok or not code.strip():
            return
        title, ok = QInputDialog.getText(self, "Provision", "Title:")
        if not ok or not title.strip():
            return
        try:
            self.db.add_legal_provision(code.strip(), title.strip())
        except Exception as e:
            QMessageBox.warning(self, "Not added", str(e))

    def _audit_view(self):
        rows = self.db.conn.execute(
            "SELECT timestamp, user_id, action, target_id, details FROM audit_trail ORDER BY id DESC")
        self._table("Audit Trail (UTC)", ["Time", "User", "Action", "Case", "Details"], rows)
