"""Chat, agent, report drafting and saving."""
import asyncio
import os
import threading

from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from investigation_desk.ai import agent
from investigation_desk.ai.model import NUM_CTX, SYSTEM, ModelError
from investigation_desk.ui.markdown import show_markdown


class AiPanel:
    def _generate(self, prompt, system_prompt=SYSTEM):
        """Runs in the worker thread. Cancelling closes the connection, so Ollama stops too."""
        async def call():
            import ollama
            client = ollama.AsyncClient(host=self.model.host)
            task = asyncio.ensure_future(client.chat(
                model=self.model.model_name, think=False,
                messages=[{"role": "system", "content": system_prompt},
                          {"role": "user", "content": prompt}],
                options={"temperature": 0.1, "num_ctx": NUM_CTX, "num_predict": 2048}))
            while not task.done():
                if self.cancel.is_set():
                    task.cancel()
                    break
                await asyncio.wait([task], timeout=0.2)
            return (await task)["message"]["content"].strip()

        try:
            return asyncio.run(call())
        except asyncio.CancelledError:
            raise ModelError("Interrupted.") from None
        except Exception as e:
            raise ModelError(f"Local model unavailable: {e}") from e

    def _interrupt(self):
        self.cancel.set()
        self.stop_button.setEnabled(False)

    def _run_model(self, task, output, action, heading=""):
        if self.worker or not self._need_case():
            return False
        case_id = self.current_case_id
        case = self.db.get_case(case_id)
        evidence = self.db.get_evidence_by_case(case_id)
        if self._changed(evidence):
            output.setPlainText("INTEGRITY CHECK FAILED. See Tools > Verify Evidence Integrity.")
            return False
        output.setPlainText(heading + "Thinking... (this can take a few minutes on CPU)")

        def finished(answer, error):
            self.stop_button.setEnabled(False)
            stopped = self.cancel.is_set()
            suffix = "_interrupted" if stopped else "_failed" if error else ""
            self._audit(action + suffix, case_id, task)
            if case_id != self.current_case_id:  # don't show one case's answer under another
                return
            if stopped:
                output.setPlainText(heading + "Interrupted.")
            elif error:
                output.setPlainText(heading + str(error))
            else:
                show_markdown(output, answer)
                if heading:
                    cursor = output.textCursor()
                    cursor.movePosition(cursor.MoveOperation.Start)
                    cursor.insertText(heading)

        self.cancel.clear()
        self.stop_button.setEnabled(True)
        self._background(lambda: self.model.ask(case["name"], evidence, task), finished)
        return True

    def _show_chat(self, extra=""):
        history = self.db.get_chat(self.current_case_id) if self.current_case_id else []
        blocks = [("**You:** " if m["role"] == "user" else "**AI:**\n\n") + m["content"] for m in history]
        if extra:
            blocks.append(extra)
        show_markdown(self.answer_display, "\n\n---\n\n".join(blocks))
        bar = self.answer_display.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _approve(self, url):
        buttons = QMessageBox.StandardButton
        reply = QMessageBox.question(
            self, "Internet lookup", f"The AI wants to send this request to the internet:\n\n{url}\n\nAllow it?",
            buttons.Yes | buttons.No, buttons.No)
        self.approved = reply == buttons.Yes
        self._audit("lookup_approved" if self.approved else "lookup_refused", self.run_case, url)
        self.answered.set()

    def _ask(self):
        question = self.query_input.toPlainText().strip()
        if not question or self.worker or not self._need_case():
            return
        case_id = self.run_case = self.current_case_id
        evidence = self.db.get_evidence_by_case(case_id)
        if self._changed(evidence):
            QMessageBox.critical(self, "Integrity", "A file is changed or missing. See Tools > Verify.")
            return
        others = {c["name"]: self.db.get_evidence_by_case(c["id"]) for c in self.db.get_cases()
                  if c["id"] != case_id and c["status"] != "removed"}
        name, history = self.db.get_case(case_id)["name"], self.db.get_chat(case_id)
        online, steps = self.online.isChecked(), []
        self.db.add_chat_message(case_id, "user", question)
        self.query_input.clear()
        self.answered = threading.Event()
        self.cancel.clear()

        def progress(text):
            steps.append(text)
            self._audit("agent_tool", case_id, text)
            if case_id == self.current_case_id:
                self._show_chat("*Working...*\n\n" + "\n".join(f"- {t}" for t in steps))

        def approve(url):  # called in the worker thread
            self.answered.clear()
            self.worker.approval.emit(url)
            self.answered.wait()
            return self.approved

        def finished(result, error):
            self.stop_button.setEnabled(False)
            answer, drafts = result if result else ("Interrupted." if self.cancel.is_set() else str(error), [])
            trail = "\n".join(f"- {t}" for t in steps)
            self.db.add_chat_message(case_id, "assistant", answer + (f"\n\n*Steps:*\n\n{trail}" if trail else ""))
            for title, content in drafts:
                self.db.add_generated_report(case_id, "AI draft", title, content, self._user_id())
                if case_id == self.current_case_id and not self.report_display.toPlainText().strip():
                    show_markdown(self.report_display, content)
            self._audit("ai_query", case_id, question)
            if case_id == self.current_case_id:
                self._show_chat()

        self.stop_button.setEnabled(True)
        def wire(worker):
            worker.step.connect(progress)
            worker.approval.connect(self._approve)

        self._background(lambda: agent.run(self.model, name, question, history, evidence, others, self.cancel,
                                           self.worker.step.emit, approve, online), finished, wire)
        self._show_chat("*Working...*")

    def _generate_report(self):
        self._run_model(f"Draft this document from the evidence: {self.report_type.currentText()}. "
                        "Leave [BLANK] for any detail the evidence does not give.",
                        self.report_display, "report_drafted")

    def _save_report(self):
        content = self.report_display.toPlainText().strip()
        if not content or self.worker or not self._need_case():
            return
        path, chosen = QFileDialog.getSaveFileName(
            self, "Save report", "report", "PDF (*.pdf);;Text (*.txt);;HTML (*.html)")
        if not path:
            return
        ext = chosen.split("*")[1].rstrip(")")
        if not path.lower().endswith(ext):
            path += ext
        evidence = self.db.get_evidence_by_case(self.current_case_id)
        if os.path.realpath(path) in {os.path.realpath(e["original_path"]) for e in evidence}:
            QMessageBox.critical(self, "Refused", "That would overwrite an evidence file.")
            return
        try:
            doc = self.report_display.document()
            if ext == ".pdf":
                printer = QPrinter()
                printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
                printer.setOutputFileName(path)
                doc.print(printer)
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(doc.toHtml() if ext == ".html" else content)
            self.db.add_generated_report(self.current_case_id, self.report_type.currentText(),
                                         os.path.basename(path), content, self._user_id())
            self._audit("report_saved", self.current_case_id, path)
            self._status(f"Saved {path}")
        except Exception as e:
            QMessageBox.critical(self, "Save failed", str(e))
