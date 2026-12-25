"""Main window: layout, cases and evidence."""
import os
import threading
from datetime import datetime

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import *

from investigation_desk.core.ingest import READABLE, find_identifiers, ocr_file
from investigation_desk.ui.ai_panel import AiPanel
from investigation_desk.ui.dialogs import Dialogs
from investigation_desk.ui.markdown import show_markdown
from investigation_desk.ui.worker import Worker


class MainWindow(AiPanel, Dialogs, QMainWindow):
    def __init__(self, db, model, user_role="IO", username="investigator"):
        super().__init__()
        self.db, self.model = db, model
        self.user_role, self.username = user_role, username
        self.current_case_id = None
        self.worker = None
        self.cancel = threading.Event()
        model.generate = self._generate  # replaces the model's call with a stoppable one
        self.setWindowTitle("AI Investigation Desk")
        self.resize(1200, 800)
        self._setup_ui()
        self._setup_menus()
        self._refresh_cases()
        self._status("Ready")

    def _button(self, layout, label, slot):
        b = QPushButton(label)
        b.clicked.connect(lambda _=False: slot())
        layout.addWidget(b)
        return b

    def _setup_ui(self):
        split = QSplitter()
        self.setCentralWidget(split)

        left = QWidget()
        col = QVBoxLayout(left)
        self.case_combo = QComboBox()
        self.case_combo.currentIndexChanged.connect(self._on_case_changed)
        col.addWidget(QLabel("Case"))
        col.addWidget(self.case_combo)
        self._button(col, "New Case", self._new_case)
        self.remove_button = self._button(col, "Remove Case", self._remove_case)
        self.evidence_tree = QTreeWidget()
        self.evidence_tree.setHeaderLabels(["File", "Type", "Size", "SHA-256"])
        self.evidence_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.evidence_tree.itemDoubleClicked.connect(self._show_evidence)
        col.addWidget(QLabel("Evidence (double-click for details)"))
        col.addWidget(self.evidence_tree)
        self.busy_buttons = [
            self.remove_button,
            self._button(col, "Add Files", self._add_evidence),
            self._button(col, "Link Folder", self._link_folder),
            self._button(col, "Run OCR on Selected", self._run_ocr),
        ]
        split.addWidget(left)

        tabs = QTabWidget()
        chat = QWidget()
        col = QVBoxLayout(chat)
        self.answer_display = QTextEdit(readOnly=True)
        col.addWidget(self.answer_display)
        self.query_input = QPlainTextEdit()
        self.query_input.setPlaceholderText("Ask about the evidence. Enter sends, Shift+Enter adds a line.")
        self.query_input.setMaximumHeight(90)
        self.query_input.installEventFilter(self)
        col.addWidget(self.query_input)
        self.online = QCheckBox("Allow internet domain lookups (asks before each one)")
        col.addWidget(self.online)
        self.busy_buttons.append(self._button(col, "Ask AI", self._ask))
        self.stop_button = self._button(col, "Interrupt AI", self._interrupt)
        self.stop_button.setEnabled(False)
        tabs.addTab(chat, "Ask")

        report = QWidget()
        col = QVBoxLayout(report)
        self.report_type = QComboBox()
        self.report_type.addItems(["Analysis Report", "Official Letter", "Email Draft"])
        col.addWidget(self.report_type)
        self.busy_buttons.append(self._button(col, "Generate Draft", self._generate_report))
        self.report_display = QTextEdit()
        self.report_display.setAcceptRichText(False)
        col.addWidget(self.report_display)
        self._button(col, "Save Report", self._save_report)
        tabs.addTab(report, "Reports")
        split.addWidget(tabs)
        split.setSizes([450, 750])

    def _setup_menus(self):
        menus = {
            "File": [("New Case", self._new_case), ("Remove Case", self._remove_case),
                     ("Restore Removed Case", self._restore_case), ("Add Files", self._add_evidence),
                     ("Link Folder", self._link_folder), ("Save Report", self._save_report),
                     ("Exit", self.close)],
            "Tools": [("Verify Evidence Integrity", self._verify),
                      ("Cross-Case Correlation", self._correlation),
                      ("Legal Provisions", self._provisions), ("Audit Trail", self._audit_view)],
        }
        for title, actions in menus.items():
            menu = self.menuBar().addMenu(title)
            for label, slot in actions:
                menu.addAction(label).triggered.connect(lambda _=False, s=slot: s())

    def _status(self, text):
        self.statusBar().showMessage(f"{self.username} ({self.user_role}) | {text}")

    def _user_id(self):
        user = self.db.get_user(self.username)
        return user["id"] if user else None

    def _audit(self, action, case_id, details=""):
        self.db.insert_audit(self._user_id(), action, "case", case_id, details[:200])

    def _need_case(self):
        if self.current_case_id is None:
            QMessageBox.warning(self, "No case", "Create or select a case first.")
        return self.current_case_id is not None

    def _background(self, fn, finished, wire=None):
        if self.worker:
            return
        for b in self.busy_buttons:
            b.setEnabled(False)
        self._status("Working...")

        def done(result, error):
            self.worker.wait()
            self.worker = None
            for b in self.busy_buttons:
                b.setEnabled(True)
            self._status("Failed" if error else "Ready")
            finished(result, error)

        self.worker = Worker(fn)
        self.worker.done.connect(done)
        if wire:
            wire(self.worker)
        self.worker.start()

    def closeEvent(self, event):
        if self.worker:
            self._status("Still working, please wait before closing")
            event.ignore()
        else:
            event.accept()

    def eventFilter(self, obj, event):
        if (obj is self.query_input and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self._ask()
            return True
        return super().eventFilter(obj, event)

    def _new_case(self):
        name, ok = QInputDialog.getText(self, "New Case", "Case name:")
        if not ok or not name.strip():
            return
        case_id = self.db.create_case(
            name.strip(), created_by=self._user_id(),
            case_number=f"CASE-{datetime.now():%Y%m%d%H%M%S%f}")
        self._audit("case_created", case_id, name)
        self._refresh_cases(case_id)

    def _refresh_cases(self, select=None):
        self.case_combo.clear()
        self.case_combo.addItem("--- Select Case ---", None)
        for case in self.db.get_cases():
            if case["status"] == "removed":
                continue
            self.case_combo.addItem(case["name"], case["id"])
        if select:
            self.case_combo.setCurrentIndex(self.case_combo.findData(select))

    def _on_case_changed(self):
        self.current_case_id = self.case_combo.currentData()
        self._show_chat()
        self.report_display.clear()
        reports = self.db.get_generated_reports(self.current_case_id) if self.current_case_id else []
        if reports:  # newest saved draft comes back after a restart
            show_markdown(self.report_display, max(reports, key=lambda r: r["id"])["content"])
        self._refresh_evidence()
        self._read_unread()

    def _remove_case(self):
        if self.worker or not self._need_case():
            return
        case_id, name = self.current_case_id, self.case_combo.currentText()
        buttons = QMessageBox.StandardButton
        reply = QMessageBox.question(
            self, "Remove Case",
            f"Remove '{name}' from the case list?\n\nYour files and folders are not deleted. "
            "You can restore the case from the File menu.",
            buttons.Yes | buttons.No, buttons.No)
        if reply != buttons.Yes:
            return
        self.db.update_case_status(case_id, "removed")
        self._audit("case_removed", case_id, name)
        self._refresh_cases()
        self._status(f"Removed {name}")

    def _restore_case(self):
        removed = {f"{c['name']} ({c['case_number']})": c["id"]
                   for c in self.db.get_cases() if c["status"] == "removed"}
        if self.worker or not removed:
            self._status("Busy" if self.worker else "No removed cases")
            return
        choice, ok = QInputDialog.getItem(self, "Restore Case", "Case:", list(removed), 0, False)
        if ok:
            self.db.update_case_status(removed[choice], "active")
            self._audit("case_restored", removed[choice], choice)
            self._refresh_cases(removed[choice])

    def _refresh_evidence(self):
        self.evidence_tree.clear()
        if self.current_case_id is None:
            return
        for ev in self.db.get_evidence_by_case(self.current_case_id):
            path = ev["original_path"]
            size = f"{os.path.getsize(path) / 1024:.1f} KB" if os.path.exists(path) else "MISSING"
            item = QTreeWidgetItem([ev["filename"], os.path.splitext(path)[1].lstrip(".").upper(),
                                    size, ev["sha256_hash"][:16]])
            item.setData(0, Qt.ItemDataRole.UserRole, ev["id"])
            self.evidence_tree.addTopLevelItem(item)

    def _index_identifiers(self, text, case_id):
        known = {(c["identifier_type"], c["identifier_value"], c["associated_case_id"])
                 for c in self.db.get_correlation_identifiers()}
        for kind, value in find_identifiers(text):
            if (kind, value, case_id) not in known:
                self.db.add_correlation_identifier(kind, value, case_id)

    def _import(self, paths):
        if self.worker:
            return
        case_id = self.current_case_id
        seen = {(e["original_path"], e["sha256_hash"]) for e in self.db.get_evidence_by_case(case_id)}
        added, failed = 0, []
        for path in paths:
            try:
                digest = self.db.compute_file_hash(path)
                if (path, digest) in seen:
                    continue
                ev_id = self.db.add_evidence(
                    case_id, os.path.basename(path), path, user_id=self._user_id(),
                    evidence_id=f"EVID-{datetime.now():%Y%m%d%H%M%S%f}")
                added += 1
            except Exception as e:
                failed.append(f"{os.path.basename(path)}: {e}")
        self._refresh_evidence()
        self._status(f"Added {added} file(s)")
        if failed:
            QMessageBox.warning(self, "Some files failed", "\n".join(failed))
        self._read_unread()

    def _add_evidence(self):
        if self._need_case():
            paths, _ = QFileDialog.getOpenFileNames(self, "Select evidence files")
            if paths:
                self._import(paths)

    def _link_folder(self):
        if not self._need_case():
            return
        folder = QFileDialog.getExistingDirectory(self, "Select case records folder")
        if folder:
            self._import(sorted(os.path.join(root, n) for root, _, names in os.walk(folder)
                                for n in names if n.lower().endswith(READABLE)))

    def _changed(self, evidences):
        return [e for e in evidences if not os.path.exists(e["original_path"])
                or self.db.compute_file_hash(e["original_path"]) != e["sha256_hash"]]

    def _verify(self):
        if not self._need_case():
            return
        bad = self._changed(self.db.get_evidence_by_case(self.current_case_id))
        self._audit("integrity_check", self.current_case_id, f"{len(bad)} failed")
        QMessageBox.information(self, "Integrity", "All files match their recorded hashes." if not bad
                                else "CHANGED OR MISSING:\n" + "\n".join(e["filename"] for e in bad))

    def _run_ocr(self):
        ids = [i.data(0, Qt.ItemDataRole.UserRole) for i in self.evidence_tree.selectedItems()]
        if not ids:
            QMessageBox.information(self, "OCR", "Select one or more evidence files first.")
            return
        chosen = [self.db.get_evidence(i) for i in ids]
        if self._changed(chosen):
            QMessageBox.critical(self, "Integrity", "A selected file is changed or missing.")
            return
        self._read(chosen)

    def _read_unread(self):
        if self.current_case_id is None:
            return
        unread = [e for e in self.db.get_evidence_by_case(self.current_case_id)
                  if not (e["ocr_text"] or "").strip()
                  and e["original_path"].lower().endswith(READABLE)]
        unread = [e for e in unread if e not in self._changed(unread)]
        if unread:
            self._read(unread)

    def _read(self, chosen):
        case_id = self.current_case_id

        def work():
            results = []
            for ev in chosen:
                try:
                    text = ocr_file(ev["original_path"])
                    if not text.strip():
                        raise ValueError("no text found")
                    results.append((ev, text, None))
                except Exception as e:
                    results.append((ev, None, e))
            return results

        def finished(results, error):
            failed = [f"{ev['filename']}: {e}" for ev, _, e in results or [] if e]
            for ev, text, e in results or []:
                if not e:
                    self.db.update_ocr_text(ev["id"], text)
                    self._index_identifiers(text, case_id)
            self._audit("files_read", case_id, f"{len(chosen) - len(failed)} of {len(chosen)} read")
            if error or failed:
                QMessageBox.warning(self, "Could not read", str(error or "\n".join(failed)))

        self._background(work, finished)
