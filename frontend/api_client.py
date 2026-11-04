"""Asynchronous client for the unmodified Seatmate FastAPI skeleton."""
import json
from PySide6.QtCore import QObject, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply

class ApiClient(QObject):
    def __init__(self, base_url, parent=None):
        super().__init__(parent)
        url = QUrl(base_url)
        if url.scheme() not in ('http', 'https') or not url.host():
            raise ValueError('SEATMATE_API_URL must be an http(s) URL')
        self.base_url = base_url.rstrip('/')
        self.network = QNetworkAccessManager(self)
        self.pending = set()

    def request(self, path, payload, callback):
        req = QNetworkRequest(QUrl(self.base_url + path))
        req.setTransferTimeout(10000)
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/json')
        reply = self.network.get(req) if payload is None else self.network.post(req, json.dumps(payload, ensure_ascii=False).encode())
        self.pending.add(reply)
        def finished():
            self.pending.discard(reply)
            try:
                if reply.error() == QNetworkReply.NetworkError.OperationCanceledError: return
                if reply.error() != QNetworkReply.NetworkError.NoError:
                    callback(None, '서버 연결 실패 · 주소와 서버 실행 상태를 확인해 주세요.'); return
                data = json.loads(bytes(reply.readAll()))
                if not isinstance(data, dict): raise ValueError('object required')
                callback(data, None)
            except (ValueError, UnicodeDecodeError): callback(None, '서버 응답 형식이 올바르지 않아요.')
            finally: reply.deleteLater()
        reply.finished.connect(finished)

    def abort(self):
        for reply in list(self.pending): reply.abort()


def validate_decision(data):
    action = data.get('action')
    if action not in ('speak', 'silent', 'ask_permission'):
        raise ValueError('unknown action')
    text = data.get('text')
    if action != 'silent' and (not isinstance(text, str) or not text.strip() or len(text) > 4000):
        raise ValueError('text required')
    return action, text
