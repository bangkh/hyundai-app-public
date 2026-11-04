"""Offscreen interaction regression tests; no vehicle or external API required."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['SEATMATE_MODE'] = 'mock'
import unittest
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from app import Window, STYLE

app = QApplication.instance() or QApplication([])
app.setStyleSheet(STYLE)

class FlowTests(unittest.TestCase):
    def setUp(self):
        self.w = Window(); self.w.mute.setChecked(True)
    def tearDown(self): self.w.close()
    def test_panel_toggle_preserves_context(self):
        w = self.w; self.assertTrue(w.panel_scroll.isHidden())
        w.toggle_panel(); self.assertFalse(w.panel_scroll.isHidden())
        w.companion.setCurrentText('친구'); w.toggle_panel()
        self.assertTrue(w.panel_scroll.isHidden()); self.assertEqual(w.ctx.companion, '친구')
    def test_voice_command_resume_and_mode(self):
        w = self.w; w.stop(); w.input.setText('계속'); w.submit()
        self.assertFalse(w.ctx.quiet)
        w.input.setText('밸런스 게임'); w.submit(); self.assertEqual(w.mode, '밸런스 게임')
        w.input.setText('A'); w.submit(); self.assertTrue(w.done)
    def test_two_player_and_next(self):
        w = self.w; w.companion.setCurrentText('친구'); w.set_mode('밸런스 게임')
        w.choose(0); self.assertEqual(w.turn, 1)
        w.choose(1); self.assertTrue(w.done); self.assertIn('다른 취향', w.body.text())
        w.advance(); self.assertFalse(w.done); self.assertEqual(w.answers, {})
    def test_pause_and_stale_reply(self):
        w = self.w; w.request_reply(); w.stop(); before = w.body.text()
        QTest.qWait(700); self.assertEqual(before, w.body.text()); self.assertTrue(w.ctx.quiet)
        w.advance(); QTest.qWait(700); self.assertFalse(w.ctx.quiet); self.assertNotEqual(before, w.body.text())
    def test_navigation_blocks_game(self):
        w = self.w; w.set_mode('밸런스 게임'); w.driving.setCurrentText('내비 안내 중')
        w.choose(0); self.assertEqual(w.answers, {}); self.assertFalse(w.a.isEnabled())
        w.driving.setCurrentText('일반 주행'); self.assertTrue(w.a.isEnabled())
    def test_fatigue_and_quiz(self):
        w = self.w; w.input.setText('졸려'); w.submit(); self.assertTrue(w.ctx.blocked)
        w.driving.setCurrentText('주차 중'); w.set_mode('OX 퀴즈'); w.choose(0)
        self.assertIn('맞았어요', w.body.text())
    def test_context_discards_response(self):
        w = self.w; w.request_reply(); w.set_mode('밸런스 게임'); before = w.body.text()
        QTest.qWait(700); self.assertEqual(before, w.body.text())
    def test_proactive_respects_opt_in_timer(self):
        w = self.w; self.assertFalse(w.timer.isActive()); w.auto.setChecked(True)
        self.assertEqual(w.timer.interval(), 60000); w.stop(); before = w.body.text()
        w.proactive(); QTest.qWait(700); self.assertEqual(before, w.body.text())

if __name__ == '__main__': unittest.main()
