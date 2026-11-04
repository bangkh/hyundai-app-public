import sys
import os
import math
from api_client import ApiClient, validate_decision
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QLocale, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QRadialGradient
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QComboBox, QCheckBox, QLineEdit, QFrame, QScrollArea)
from PySide6.QtTextToSpeech import QTextToSpeech
from core import Context, MockAgent, GAMES, QUIZ

STYLE = '''
QWidget {background:#000000;color:#e7f4fa;font-family:"Malgun Gothic","Noto Sans CJK KR";font-size:16px;}
QFrame#card {background:#000000;border:0;}
QFrame#card QLabel {background:transparent;}
QLabel#eyebrow {color:#6bd8f4;font-size:13px;font-weight:600;letter-spacing:2px;}
QLabel#title {font-size:28px;font-weight:600;}
QLabel#body {font-size:23px;color:#e4edf2;}
QLabel#muted {color:#94acbd;font-size:14px;}
QPushButton {background:#102333;border:1px solid #29485b;border-radius:12px;padding:14px 20px;text-align:left;}
QPushButton:hover {background:#193a50;border-color:#6bd8f4;}
QPushButton:disabled {color:#617585;background:#101b25;border-color:#21313d;}
QPushButton#primary {background:#080f15;color:#b7d0df;border:1px solid #1d303c;}
QPushButton#quietControl {background:transparent;border:0;color:#7b919e;font-size:14px;}
QScrollArea {border:0;}
QScrollBar:vertical {background:#060b10;width:6px;border:0;}
QScrollBar::handle:vertical {background:#263c4b;border-radius:3px;min-height:30px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QPushButton[active="true"] {background:#18364a;border:1px solid #69d9fa;color:#a1ecff;}
QComboBox,QLineEdit {background:#0c1924;border:1px solid #2a4253;border-radius:8px;padding:10px;}
QCheckBox {spacing:10px;} QCheckBox::indicator {width:20px;height:20px;border:1px solid #476070;border-radius:5px;background:#0c1924;}
QCheckBox::indicator:checked {background:#80dff4;border-color:#80dff4;}
'''

class CoreOrb(QWidget):
    """Animated procedural particles, state-driven; not an audio amplitude meter."""
    def __init__(self):
        super().__init__(); self.setMinimumSize(240, 240)
        self.active = False; self.phase = 0.0; self.motion = 'idle'
        self.points = []
        for i in range(640):
            y = 1 - 2 * (i + .5) / 640
            angle = i * math.pi * (3 - math.sqrt(5))
            r = math.sqrt(1 - y*y)
            self.points.append((r*math.cos(angle), y, r*math.sin(angle), i))
        self.clock = QTimer(self); self.clock.setInterval(40); self.clock.timeout.connect(self.tick)
    def showEvent(self, event):
        self.clock.start(); super().showEvent(event)
    def hideEvent(self, event):
        self.clock.stop(); super().hideEvent(event)
    def tick(self):
        self.phase += .045 if self.active else .025 if self.motion == 'thinking' else .003 if self.motion == 'paused' else .012
        self.update()
    def paintEvent(self, event):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width()/2, self.height()/2
        speaking = self.active
        radius = 45 * (1 + (.12 if speaking else .025)*math.sin(self.phase*3))
        glow = QRadialGradient(cx, cy, radius*2)
        glow.setColorAt(0, QColor(28,134,200,55 if speaking else 35))
        glow.setColorAt(.55,QColor(15,99,165,18)); glow.setColorAt(1,QColor(0,0,0,0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(glow)
        p.drawEllipse(QRectF(cx-radius*2,cy-radius*2,radius*4,radius*4))
        angle=self.phase*.35; c=math.cos(angle); sn=math.sin(angle)
        particles=[]
        for x,y,z,i in self.points:
            rx=x*c+z*sn; rz=-x*sn+z*c
            ripple=(.10 if speaking else .025)*math.sin(i*.31+self.phase*4)
            scale=radius*(1+ripple)
            particles.append((rz,cx+rx*scale,cy+y*scale,i))
        for z,x,y,i in sorted(particles):
            depth=(z+1)/2
            alpha=int(55+depth*195)
            if self.motion == 'paused': alpha=int(alpha*.35)
            p.setBrush(QColor(int(80+depth*115),int(175+depth*70),255,alpha))
            size=.65+depth*.85 + (.25*math.sin(i+self.phase*6) if speaking else 0)
            p.drawEllipse(QRectF(x-size,y-size,size*2,size*2))
        p.end()


def label(text, name=None):
    w = QLabel(text); w.setWordWrap(True)
    if name: w.setObjectName(name)
    return w

def button(text, fn, primary=False):
    w = QPushButton(text); w.clicked.connect(fn); w.setMinimumHeight(56)
    if primary: w.setObjectName('primary')
    return w

class Window(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('옆자리 · Seatmate Python Frontend')
        self.resize(1280, 800); self.setMinimumSize(900, 640)
        self.ctx = Context(); self.agent = MockAgent(); self.mode = '대화'
        self.demo = os.getenv('SEATMATE_MODE', 'server') == 'mock'
        self.api = ApiClient(os.getenv('SEATMATE_API_URL', 'http://127.0.0.1:8000'), self)
        self.permission_pending = False
        self.busy = False
        self.index = 0; self.answers = {}; self.done = False; self.turn = 0; self.revision = 0
        self.tts = QTextToSpeech(self)
        voices = [v for v in self.tts.availableVoices() if v.locale().language() == QLocale.Language.Korean]
        self.voice_ok = bool(voices)
        if voices: self.tts.setVoice(voices[0])
        self.tts.stateChanged.connect(self.speech_state)
        root = QWidget(); self.setCentralWidget(root); layout = QVBoxLayout(root)
        layout.setContentsMargins(30, 24, 30, 24); layout.setSpacing(18)
        top = QHBoxLayout()
        self.panel_toggle = button('☰  설정', self.toggle_panel)
        self.panel_toggle.setObjectName('quietControl')
        top.addWidget(self.panel_toggle); top.addWidget(label('S E A T M A T E  /  옆자리', 'eyebrow')); top.addStretch()
        self.connection = label('모의 AI 모드' if self.demo else '서버 확인 중…', 'muted')
        layout.addLayout(top)
        row = QHBoxLayout(); row.setSpacing(24); layout.addLayout(row, 1)
        self.panel = QWidget(); self.panel.setFixedWidth(270)
        side = QVBoxLayout(self.panel); side.setContentsMargins(0,0,12,0); side.setSpacing(10)
        self.panel_scroll = QScrollArea(); self.panel_scroll.setWidgetResizable(True)
        self.panel_scroll.setWidget(self.panel); self.panel_scroll.setFixedWidth(290)
        row.addWidget(self.panel_scroll); self.panel_scroll.hide()
        side.addWidget(label('오늘의 동행', 'eyebrow'))
        self.companion = QComboBox(); self.companion.addItems(['혼자','친구','연인','가족','동료','기타'])
        side.addWidget(self.companion); side.addWidget(label('관심 있는 이야기', 'muted'))
        self.interest = QComboBox(); self.interest.addItems(['여행','음악','자동차','음식']); side.addWidget(self.interest)
        side.addWidget(label('함께 즐기기', 'eyebrow'))
        self.nav = {}
        for title in ['대화','밸런스 게임','OX 퀴즈']:
            self.nav[title] = button(title, lambda checked=False, t=title: self.set_mode(t))
            side.addWidget(self.nav[title])
        self.auto = QCheckBox('먼저 말 걸기'); side.addWidget(self.auto)
        self.frequency = QComboBox(); self.frequency.addItems(['1분마다','3분마다','5분마다']); side.addWidget(self.frequency)
        self.mute = QCheckBox('음소거'); side.addWidget(self.mute)
        side.addStretch()
        card = QFrame(); card.setObjectName('card'); row.addWidget(card, 3)
        content = QVBoxLayout(card); content.setContentsMargins(28, 24, 28, 24); content.setSpacing(20)
        self.orb = CoreOrb(); content.addWidget(self.orb, 1)
        self.badge = label('대화 · 준비됨', 'eyebrow'); self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.badge)
        self.head = label('당신의 이야기를 들려주세요', 'title'); self.head.hide()
        self.body = label('어떤 이야기를 나눠볼까요?', 'body')
        self.body.setAlignment(Qt.AlignmentFlag.AlignCenter); self.body.setMinimumHeight(66)
        self.body.setMaximumHeight(140); content.addWidget(self.body)
        self.note = label('외부 AI 연결 전 · 예시 응답으로 동작합니다.', 'muted')
        side.addWidget(self.note)
        choices = QHBoxLayout(); self.a = button('A', lambda: self.choose(0)); self.b = button('B', lambda: self.choose(1))
        choices.addWidget(self.a); choices.addWidget(self.b); content.addLayout(choices)
        self.input = QLineEdit(); self.input.setPlaceholderText('음성 인식 결과 모의 입력: A / B / O / X / 그만 또는 대화 내용')
        self.input.returnPressed.connect(self.submit)
        side.addWidget(label('개발용 · 음성 명령 모의 입력', 'muted'))
        self.input.setPlaceholderText('명령 입력 후 Enter'); side.addWidget(self.input)
        actions = QHBoxLayout()
        self.next = button('건너뛰기', self.advance, True)
        self.stop_btn = button('대화 중단', self.stop)
        self.stop_btn.setObjectName('quietControl')
        actions.addStretch(); actions.addWidget(self.next); actions.addWidget(self.stop_btn); actions.addStretch(); content.addLayout(actions)
        side.addWidget(label('개발용 · 주행 상태', 'muted'))
        self.driving = QComboBox(); self.driving.addItems(['주차 중','일반 주행','내비 안내 중','복잡한 구간','졸림 알림'])
        side.addWidget(self.driving)
        self.status = label('한국어 음성 사용 가능' if self.voice_ok else '한국어 TTS 없음 · 텍스트 모드', 'muted')
        side.addWidget(self.connection); side.addWidget(self.status)
        self.timer = QTimer(self); self.timer.timeout.connect(self.proactive)
        self.auto.toggled.connect(self.configure_timer); self.frequency.currentIndexChanged.connect(self.configure_timer)
        self.mute.toggled.connect(lambda _: self.tts.stop())
        self.companion.currentTextChanged.connect(self.context_changed)
        self.interest.currentTextChanged.connect(self.context_changed)
        self.driving.currentTextChanged.connect(self.context_changed)
        self.visual_timer = QTimer(self); self.visual_timer.setInterval(100)
        self.visual_timer.timeout.connect(self.sync_orb); self.visual_timer.start()
        self.set_mode('대화')
        if not self.demo: self.api.request('/health', None, self.health_result)

    def health_result(self, data, error):
        self.connection.setText('서버 연결됨 · 차량 모의 입력' if not error and data.get('ok') is True else '서버 연결 안 됨 · 설정 확인')

    def toggle_panel(self):
        opened = self.panel_scroll.isHidden()
        self.panel_scroll.setVisible(opened)
        self.panel_toggle.setText('✕  설정 닫기' if opened else '☰  설정')

    def sync_orb(self):
        self.orb.motion = 'paused' if self.ctx.blocked else 'thinking' if self.busy else 'idle'
        if self.ctx.blocked: self.orb.active = False
        self.orb.update()

    def speech_state(self, state):
        if hasattr(self, 'orb'):
            self.orb.active = state == QTextToSpeech.State.Speaking; self.orb.update()
        if state == QTextToSpeech.State.Speaking: self.badge.setText(f'{self.mode} · 말하는 중')
        elif not self.ctx.blocked: self.badge.setText(f'{self.mode} · 응답을 기다려요')

    def cancel(self):
        self.revision += 1; self.api.abort(); self.busy = False; self.permission_pending = False; self.tts.stop()

    def context_changed(self, *_):
        self.cancel(); self.ctx.companion = self.companion.currentText()
        self.ctx.interest = self.interest.currentText(); self.ctx.driving = self.driving.currentText()
        if self.ctx.driving == '졸림 알림':
            self.body.setText(self.agent.reply(self.ctx)); self.badge.setText('휴식이 먼저예요')
        elif self.ctx.blocked: self.badge.setText('잠시 대기 · 주행에 집중해 주세요')
        else: self.badge.setText(f'{self.mode} · 준비됨')
        # Participant/context changes invalidate the current round, including old answers.
        self.answers = {}; self.done = False; self.turn = 0
        if self.mode != '대화' and not self.ctx.blocked: self.render_game()
        self.update_controls()

    def update_controls(self):
        blocked = self.ctx.blocked
        for w in (self.a, self.b):
            w.setVisible(self.mode != '대화' or self.permission_pending)
            w.setEnabled(not blocked and (self.permission_pending or not self.done))
        self.input.setEnabled(True)  # Commands such as resume must remain available.
        self.next.setEnabled(not blocked)
        self.next.setText('건너뛰기')
        self.companion.setEnabled(self.ctx.driving == '주차 중'); self.interest.setEnabled(self.ctx.driving == '주차 중')

    def set_mode(self, mode):
        for name, btn in self.nav.items():
            btn.setProperty('active', name == mode); btn.style().unpolish(btn); btn.style().polish(btn)
        self.cancel(); self.mode = mode; self.index = 0; self.answers = {}; self.done = False; self.turn = 0
        if mode == '대화':
            self.head.setText('당신의 이야기를 들려주세요'); self.body.setText('어떤 이야기를 나눠볼까요?')
            self.note.setText('예시 응답 모드' if self.demo else '팀 AI 서버 연동 · 차량 데이터와 음성 입력은 모의 상태')
        else: self.render_game()
        self.badge.setText(f'{mode} · 대기' if self.ctx.blocked else f'{mode} · 준비됨'); self.update_controls()

    def render_game(self):
        self.head.setText(f'{self.mode}  /  {self.index + 1:02d}')
        if self.mode == '밸런스 게임':
            title, a, b = GAMES[self.index % len(GAMES)]
            self.body.setText(f'{title}\n당신의 선택은?'); self.a.setText(f'A  {a}'); self.b.setText(f'B  {b}')
        else:
            q, _ = QUIZ[self.index % len(QUIZ)]; self.body.setText(q); self.a.setText('O  맞아요'); self.b.setText('X  아니에요')
        player = '나' if self.ctx.companion == '혼자' else '운전자' if self.turn == 0 else '동승자'
        self.note.setText(f'{player} 차례 · 시간제한 없음 · 정답 경쟁 없이 가볍게 즐겨요')

    def say(self, text):
        if not self.ctx.blocked and not self.mute.isChecked() and self.voice_ok: self.tts.say(text)

    def read_current(self):
        text = self.body.text()
        if self.mode != '대화' and not self.done: text += '. ' + self.a.text() + '. ' + self.b.text()
        self.say(text)

    def advance(self):
        if self.ctx.quiet: self.ctx.quiet = False
        if self.ctx.blocked: self.update_controls(); return
        self.cancel()
        if self.mode == '대화': self.request_reply()
        else:
            self.index += 1; self.answers = {}; self.done = False; self.turn = 0; self.render_game()
            self.say(self.body.text() + '. ' + self.a.text() + '. ' + self.b.text())
        self.update_controls()

    def request_reply(self, text='', permission=None):
        if self.ctx.blocked: return
        self.cancel(); token = self.revision; self.busy = True
        self.badge.setText('대화 · 응답 준비 중'); self.update_controls()
        if '졸' in text:
            self.driving.setCurrentText('졸림 알림'); return
        payload = {
            'contextVersion': token,
            'source': 'python_frontend_simulator',
            'userText': text,
            'companion': self.ctx.companion,
            'interests': [self.ctx.interest],
            'vehicle': {'source': 'mock', 'drivingState': self.ctx.driving},
            'preferences': {'proactiveEnabled': self.auto.isChecked()},
            'permissionGranted': permission,
        }
        def deliver(data, error=None):
            if token != self.revision or self.ctx.blocked: return
            self.busy = False
            if error:
                self.badge.setText('연결을 확인해 주세요'); self.body.setText(error)
                self.note.setText('예시 답변으로 자동 대체하지 않습니다.'); return
            try: action, answer = validate_decision(data)
            except ValueError:
                self.badge.setText('응답 형식 오류'); self.body.setText('서버의 action / text 응답을 확인해 주세요.'); return
            self.connection.setText('모의 AI 모드' if self.demo else '서버 연결됨 · 차량 모의 입력')
            if action == 'silent':
                self.badge.setText('대화 · 조용히 대기 중')
                self.body.setText('지금은 조용히 함께할게요.')
                self.note.setText('서버 응답: silent · 현재 서버 뼈대는 항상 이 응답을 반환합니다.')
            elif action == 'ask_permission':
                self.permission_pending = True
                self.a.setText('A  좋아요'); self.b.setText('B  지금은 괜찮아요')
                self.body.setText(answer); self.badge.setText('대화 · 동의를 기다려요')
                self.note.setText('허락한 뒤 다음 응답을 요청해요.'); self.say(answer)
            else:
                self.body.setText(answer); self.badge.setText('대화 · 응답을 기다려요')
                self.note.setText('예시 응답' if self.demo else '팀 AI 서버 응답'); self.say(answer)
            self.update_controls()
        if self.demo:
            answer = self.agent.reply(self.ctx, text)
            QTimer.singleShot(600, lambda: deliver({'action': 'speak', 'text': answer}))
        else: self.api.request('/decide', payload, deliver)

    def choose(self, value):
        if self.permission_pending and not self.ctx.blocked:
            if value == 0: self.request_reply('사용자가 대화에 동의했습니다.', permission=True)
            else: self.stop()
            return
        if self.ctx.blocked or self.done or self.mode == '대화': return
        self.tts.stop(); self.answers[self.turn] = value
        if self.ctx.companion != '혼자' and self.turn == 0:
            self.turn = 1; self.render_game(); self.say('이번에는 동승자 차례예요.'); return
        self.done = True
        if self.mode == '밸런스 게임':
            choice = GAMES[self.index % len(GAMES)][value + 1]
            if len(self.answers) == 2:
                message = '같은 선택을 했네요!' if self.answers[0] == value else '서로 다른 취향이네요!'
            else: message = f'“{choice}”를 선택했네요.'
            self.body.setText(message + '\n그 선택을 한 이유는 무엇인가요?')
        else:
            answer = QUIZ[self.index % len(QUIZ)][1]
            self.body.setText(f'정답은 {"O" if answer else "X"}예요.\n' + ' · '.join(f'{"나" if self.ctx.companion == "혼자" else "운전자" if p == 0 else "동승자"}: {"맞았어요" if (v == 0) == answer else "다음에 도전해요"}' for p,v in self.answers.items()))
        self.note.setText('한 라운드 완료 · 다음 문제 또는 다른 모드를 선택하세요')
        self.say(self.body.text()); self.update_controls()

    def submit(self):
        text = self.input.text().strip(); self.input.clear()
        if not text: return
        if text in ('그만','중단','조용히','대화 중단'): self.stop(); return
        if self.permission_pending:
            if text.upper() in ('A','네','좋아요'): self.choose(0)
            elif text.upper() in ('B','아니요','괜찮아요'): self.choose(1)
            else: self.note.setText('A/좋아요 또는 B/아니요로 답해주세요.')
            return
        if text in ('다시 시작','계속','대화 시작'):
            self.ctx.quiet = False
            if self.ctx.blocked: self.update_controls(); return
            if self.mode == '대화': self.request_reply()
            else: self.read_current()
            self.update_controls(); return
        if self.ctx.blocked: return
        if text in ('대화','밸런스 게임','OX 퀴즈'):
            self.set_mode(text)
            if text == '대화': self.request_reply()
            else: self.read_current()
            return
        if text in ('건너뛰기','다음'): self.advance(); return
        if text in ('읽어줘','다시 읽어줘'): self.read_current(); return
        if '졸' in text: self.driving.setCurrentText('졸림 알림'); return
        if self.mode == '대화': self.request_reply(text)
        elif text.upper() in ('A','1','O','B','2','X'):
            self.choose(0 if text.upper() in ('A','1','O') else 1)
        else: self.note.setText('A/B 또는 O/X로 답해주세요. 음성 인식은 아직 연결되지 않았어요.')

    def stop(self):
        self.ctx.quiet = True; self.cancel(); self.badge.setText('일시정지 · 편하게 쉬어가세요'); self.update_controls()

    def configure_timer(self, *_):
        self.timer.stop()
        if self.auto.isChecked(): self.timer.start([60000,180000,300000][self.frequency.currentIndex()])

    def proactive(self):
        if self.auto.isChecked() and not self.busy and not self.permission_pending and self.mode == '대화' and not self.ctx.blocked and not self.input.text() and self.tts.state() != QTextToSpeech.State.Speaking:
            self.request_reply()

    def closeEvent(self, event):
        self.cancel(); self.timer.stop(); self.visual_timer.stop(); self.orb.clock.stop(); super().closeEvent(event)

if __name__ == '__main__':
    app = QApplication(sys.argv); app.setStyleSheet(STYLE); w = Window(); w.show()
    sys.exit(app.exec())
