"""Pure Python demo policy and content. Replace MockAgent with a server adapter."""
from dataclasses import dataclass

GAMES = [
    ('여행의 취향', '계획 없이 떠나는 여행', '하루 일정이 완벽한 여행'),
    ('나만의 휴식', '바다가 보이는 숙소', '숲속의 조용한 숙소'),
    ('음악의 선택', '좋아하는 한 곡 반복', '매번 새로운 노래 듣기'),
    ('작은 초능력', '모든 언어로 대화하기', '모든 악기 연주하기'),
    ('맛있는 고민', '평생 무료 커피', '평생 무료 디저트'),
    ('주말의 온도', '친구들과 새로운 곳 탐험', '집에서 느긋하게 쉬기'),
]
QUIZ = [('문어의 심장은 세 개다.', True), ('태양은 행성이다.', False),
        ('소리는 진공에서도 전달된다.', False), ('고래는 포유류다.', True)]

@dataclass
class Context:
    companion: str = '혼자'
    interest: str = '여행'
    driving: str = '주차 중'
    quiet: bool = False
    @property
    def blocked(self):
        return self.quiet or self.driving in ('내비 안내 중', '복잡한 구간', '졸림 알림')

class MockAgent:
    def reply(self, ctx, text=''):
        if '졸' in text or ctx.driving == '졸림 알림':
            return '졸릴 때는 대화나 게임보다 안전한 곳에서 쉬는 것이 우선이에요. 잠시 대화를 멈출게요.'
        if text:
            return f'“{text[:70]}”라고 하셨군요. 그중 가장 마음에 드는 점은 무엇인가요?'
        who = '나만의 취향을' if ctx.companion == '혼자' else f'{ctx.companion}와 서로의 취향을'
        topics = {'여행': '다음 여행에서 꼭 해보고 싶은 일이 있나요?',
                  '음악': '요즘 다시 듣고 싶은 노래가 있나요?',
                  '자동차': '차에서 가장 유용하다고 느끼는 기능은 무엇인가요?',
                  '음식': '오늘 먹고 싶은 음식은 무엇인가요?'}
        return f'{who} 알아볼까요? {topics[ctx.interest]}'
