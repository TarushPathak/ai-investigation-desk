from PyQt6.QtCore import QThread, pyqtSignal


class Worker(QThread):
    """Runs a slow function off the UI thread. It must not touch widgets or the database."""
    done = pyqtSignal(object, object)
    step = pyqtSignal(str)
    approval = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(), None)
        except Exception as e:
            self.done.emit(None, e)
