"""밸런스 게임 카드.

형식과 일부 카드(HB-*)는 llmgame(AI피셜)의 BAL 덱에서 가져왔다.
운전 중에 쓰므로 연애·전애인·술 관련 카드는 빼고, 차 안에 맞는 카드(SM-*)를 새로 썼다.
좋은 카드의 기준: 둘 다 괴로워서 고민되고, 장면이 구체적이고, "나도 그런 적 있다"는 이야기로 이어진다.
카드 내용 규칙은 tests/test_balance_game.py가 검사한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

BalanceCardCategory = Literal[
    "ROAD_TRIP",  # 여행·드라이브
    "FOOD",  # 음식·휴게소
    "CAR_LIFE",  # 차·이동
    "WORK_LIFE",  # 일·출퇴근
    "DAILY",  # 일상
    "MONEY_LOYALTY",  # 돈·의리
    "PRIVACY_REPUTATION",  # 사생활·평판
    "ABSURD_SOCIAL",  # 황당한 인간관계
]


@dataclass(frozen=True)
class BalanceCard:
    id: str
    version: int
    category: BalanceCardCategory
    option_a: str
    option_b: str


BALANCE_CARDS: tuple[BalanceCard, ...] = (
    BalanceCard("SM-T01", 1, "ROAD_TRIP", "휴가 첫날 고속도로에 8시간 갇히기", "휴가 마지막 날 귀경길에 8시간 갇히기"),
    BalanceCard("SM-T02", 1, "ROAD_TRIP", "여행 일정을 혼자 다 짜고 불평까지 듣기", "남이 짠 최악의 일정을 불평 없이 따르기"),
    BalanceCard("SM-T03", 1, "ROAD_TRIP", "사진 담당이라 여행 사진에 내가 한 장도 없기", "내 사진은 많은데 전부 눈 감고 찍히기"),
    BalanceCard("SM-T04", 1, "ROAD_TRIP", "3시간 달려간 맛집이 하필 오늘 휴무", "1시간 줄 서서 먹은 맛집이 맛없기"),
    BalanceCard("SM-T05", 1, "ROAD_TRIP", "여행 첫날 휴대폰 잃어버리기", "여행 첫날 지갑 잃어버리기"),
    BalanceCard("SM-T06", 1, "ROAD_TRIP", "숙소가 예약 사진과 완전히 다르기", "여행 내내 비가 오기"),
    BalanceCard("SM-T07", 1, "ROAD_TRIP", "친구들 여행에서 영원한 운전 담당", "친구들 여행에서 영원한 계산 담당"),
    BalanceCard("SM-FD01", 1, "FOOD", "휴게소마다 꼭 들러야 하는 일행", "화장실이 급해도 휴게소를 안 들르는 일행"),
    BalanceCard(
        "SM-FD02", 1, "FOOD", "내가 고른 식당이 매번 실패하고 다들 기억하기", "남이 고른 식당이 매번 실패하는데 맛있는 척하기"
    ),
    BalanceCard("SM-FD03", 1, "FOOD", "평생 탕수육 부어 먹기", "평생 탕수육 찍어 먹기"),
    BalanceCard("SM-FD04", 1, "FOOD", "1년 동안 라면 금지", "1년 동안 치킨 금지"),
    BalanceCard("SM-FD05", 1, "FOOD", "배고파 죽겠는데 다음 휴게소가 30km 뒤", "휴게소에 왔는데 먹고 싶던 메뉴가 품절"),
    BalanceCard("SM-FD06", 1, "FOOD", "2시간 기다려야 하는 맛집", "바로 들어가지만 평점 2점인 식당"),
    BalanceCard("SM-FD07", 1, "FOOD", "평생 아이스크림은 민트초코만 먹기", "평생 아이스크림 못 먹기"),
    BalanceCard("SM-C01", 1, "CAR_LIFE", "주차 자리를 찾아 30분 동안 돌기", "뒤에 차 다섯 대를 세워 두고 평행주차하기"),
    BalanceCard("SM-C02", 1, "CAR_LIFE", "주유 경고등이 켜졌는데 주유소가 10km 뒤", "화장실이 급한데 휴게소가 10km 뒤"),
    BalanceCard("SM-C03", 1, "CAR_LIFE", "뒷좌석에서 계속 ‘아직 멀었어?’ 묻는 조카", "조수석에서 계속 운전 훈수 두는 친구"),
    BalanceCard("SM-C04", 1, "CAR_LIFE", "세차한 지 10분 만에 새똥 맞기", "1년 동안 세차 못 하기"),
    BalanceCard("SM-C05", 1, "CAR_LIFE", "늘 지름길로 가지만 말이 많은 내비", "말이 없지만 늘 돌아가는 내비"),
    BalanceCard(
        "SM-C06", 1, "CAR_LIFE", "혼자 노래 부른 블랙박스 영상이 친구들에게 공개되기", "차에서 한 통화가 가족 단톡방에 공유되기"
    ),
    BalanceCard("SM-C07", 1, "CAR_LIFE", "평생 차에서 동요만 듣기", "평생 차에서 아무 노래도 못 듣기"),
    BalanceCard("HB-F15", 1, "WORK_LIFE", "최저임금을 받으며 평생 꿈꾸던 일 하기", "연봉 세 배를 받으며 아무 관심 없는 일 하기"),
    BalanceCard("SM-W01", 1, "WORK_LIFE", "팀장님과 매일 카풀로 출근하기", "매일 지옥철에서 1시간 서서 출근하기"),
    BalanceCard("SM-W02", 1, "WORK_LIFE", "회사 단톡방에 친구한테 보낼 메시지 보내기", "친구 단톡방에 회사 보고서 보내기"),
    BalanceCard(
        "SM-W03", 1, "WORK_LIFE", "회의 중 마이크가 켜진 줄 모르고 혼잣말하기", "회의 중 카메라가 켜진 줄 모르고 하품하기"
    ),
    BalanceCard("SM-W04", 1, "WORK_LIFE", "출근길 30분 꽉 막힌 도로", "출근길 1시간 뻥 뚫린 도로"),
    BalanceCard("SM-W05", 1, "WORK_LIFE", "퇴근 5분 전에 떨어지는 급한 업무", "휴가 첫날 아침에 오는 팀장님 전화"),
    BalanceCard("SM-D01", 1, "DAILY", "평생 휴대폰 배터리가 20%에서 시작하기", "평생 와이파이가 느린 곳에서 살기"),
    BalanceCard("SM-D02", 1, "DAILY", "보던 드라마 결말을 스포당하기", "보던 드라마 마지막 화를 영원히 못 보기"),
    BalanceCard("SM-D03", 1, "DAILY", "모든 사람 말이 0.5배속으로 들리기", "모든 사람 말이 1.5배속으로 들리기"),
    BalanceCard("SM-D04", 1, "DAILY", "평생 헬륨가스 마신 목소리로 말하기", "평생 속삭이는 목소리로만 말하기"),
    BalanceCard("SM-D05", 1, "DAILY", "샤워할 때마다 갑자기 찬물 나오기", "잘 때마다 귓가에 모기 소리 들리기"),
    BalanceCard("SM-D06", 1, "DAILY", "하루 세 번 산책해야 하는 강아지 키우기", "매일 새벽 4시에 깨우는 고양이 키우기"),
    BalanceCard("SM-D07", 1, "DAILY", "택배가 매번 옆집으로 가기", "택배가 매번 하루씩 늦게 오기"),
    BalanceCard("HB-F01", 1, "MONEY_LOYALTY", "나 1억·절친 10억 받기", "나 5억·절친 0원 받기"),
    BalanceCard(
        "HB-F10",
        1,
        "MONEY_LOYALTY",
        "모임마다 한 시간 늦지만 항상 전액 계산하는 친구",
        "항상 정시에 오지만 10원 단위까지 더치페이하는 친구",
    ),
    BalanceCard(
        "HB-F14", 1, "MONEY_LOYALTY", "부모님 집에 무료로 살지만 매일 밤 10시 통금", "월급 절반을 월세로 내고 완전한 자유 누리기"
    ),
    BalanceCard(
        "HB-F18",
        1,
        "MONEY_LOYALTY",
        "친구 다섯 명에게 내 한 달 카드 결제 내역 공개하기",
        "친구 다섯 명에게 내 통장 잔액 공개하기",
    ),
    BalanceCard(
        "HB-F19",
        1,
        "MONEY_LOYALTY",
        "오랜 친구에게 큰돈을 빌려주고 끝내 못 받기",
        "오랜 친구에게 큰돈을 빌려 다 갚았는데 안 갚았다고 소문나기",
    ),
    BalanceCard(
        "HB-F20", 1, "MONEY_LOYALTY", "모임 회비를 늘 먼저 내고 아무도 정산하지 않기", "총무를 맡아 평생 1원 단위로 독촉하기"
    ),
    BalanceCard(
        "HB-F25", 1, "MONEY_LOYALTY", "친구가 추천한 주식으로 내 돈이 반토막 나기", "내가 추천한 주식으로 친구 돈이 반토막 나기"
    ),
    BalanceCard(
        "HB-P01", 1, "PRIVACY_REPUTATION", "내 전체 검색 기록이 친구들에게 공개되기", "내 전체 단톡방 기록이 친구들에게 공개되기"
    ),
    BalanceCard(
        "HB-P06", 1, "PRIVACY_REPUTATION", "내가 남을 험담한 기록만 전부 공개되기", "남들이 나를 험담한 기록만 전부 보이기"
    ),
    BalanceCard(
        "HB-P11",
        1,
        "PRIVACY_REPUTATION",
        "중학생 때 쓴 글이 전부 복구돼 지금 친구들에게 공개되기",
        "오늘 보낸 메시지가 전부 10년 뒤 공개되기",
    ),
    BalanceCard(
        "HB-P14", 1, "PRIVACY_REPUTATION", "엄마가 내 인스타 게시물마다 댓글 달기", "아빠가 내 친구 단톡방에 들어와 있기"
    ),
    BalanceCard(
        "HB-P16", 1, "PRIVACY_REPUTATION", "내 인스타 부계정이 친구들에게 들키기", "친구 부계정을 몰래 보고 있던 게 들키기"
    ),
    BalanceCard(
        "HB-X01",
        1,
        "PRIVACY_REPUTATION",
        "내가 거짓말할 때마다 3초 뒤 주변에 자막 뜨기",
        "내 속마음이 하루 한 번 무작위로 낭독되기",
    ),
    BalanceCard(
        "HB-X07",
        1,
        "ABSURD_SOCIAL",
        "진심으로 하는 칭찬이 항상 비꼬는 말투로 들리기",
        "비꼬는 말이 항상 진심 어린 칭찬처럼 들리기",
    ),
    BalanceCard(
        "HB-X10",
        1,
        "ABSURD_SOCIAL",
        "모든 약속에 30분 일찍 도착해 늘 혼자 기다리기",
        "모든 약속에 30분 늦고 매번 그 자리 계산하기",
    ),
    BalanceCard(
        "HB-X11", 1, "ABSURD_SOCIAL", "내가 빠진 단톡방이 따로 있다는 걸 알게 되기", "내가 만든 단톡방에서 나만 빼고 전부 나가기"
    ),
    BalanceCard(
        "HB-X12", 1, "ABSURD_SOCIAL", "평생 사진이 실물보다 훨씬 못 나오기", "사진은 완벽한데 실물을 본 사람마다 실망하기"
    ),
)
