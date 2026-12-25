from PyQt6.QtGui import QTextDocument


def show_markdown(box, text):
    if text.startswith("WARNING"):  # keep each warning on its own line
        head, _, body = text.partition("\n\n")
        text = head.replace("\n", "  \n") + "\n\n" + body
    features = QTextDocument.MarkdownFeature
    box.document().setMarkdown(text, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
