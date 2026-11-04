# 동승 모드 B 구현 계획

[동승 모드와 대화 모드](../../docs/passenger-mode.md)의 동작을 AI 서버(`ai/`)에 넣는 계획이다. 지금 코드 구조를 기준으로, 어느 파일에 무엇을 넣는지 적는다.

- 전제: 팀 문서의 "회의에서 정할 것" 1·2번(연속 인식 가능, 앱이 `passenger`를 보냄)이 정해진 뒤 시작한다.
- 예상: 7~10시간. 소재 품질 다듬기(8단계)가 가장 오래 걸릴 수 있다.

## 0. 지금 구조에서 바뀌는 범위

| 파일 | 바뀌는 것 |
|---|---|
| `seatmate/api/contract.py` | 새 요청 필드와 `type` 값 검사 |
| `seatmate/api/app.py` | `end` 응답에 `modeChange`, `topic` 추가, `trip/start`에 새 필드 |
| `seatmate/session.py` | 세션에 동승 상태, 소재 목록, 대화 구간(혼자·동승) 추가 |
| `seatmate/agent/respond.py` | 상태 변화 처리, `type`과 모드에 따라 나눠 보내기 |
| `seatmate/agent/passenger.py` (새 파일) | 동승 모드 규칙: 대답할지 고르기, 명령 알아듣기, 소재 미리 만들기·꺼내기 |
| `seatmate/agent/prompts.py` | 동승 모드 지시문 두 개, 관계별 규칙 |
| `seatmate/llm/schemas/topic_batch.py` (새 파일) | 소재 묶음 응답 형식과 검사 |
| `seatmate/agent/fixed_lines.py` (새 파일) | 마무리 한마디, 비상용 소재(관계별), 동승 모드 고정 응답 |
| `seatmate/agent/summarize_trip.py` | 동승 구간을 요약에서 빼기 |
| `tests/` | 아래 9장 |
| `docs/api-contract.md`, 회의용 페이지, README | 형식 반영 |

혼자 + 같이 얘기의 동작(지금 코드)은 바꾸지 않는다. 기존 테스트는 필드 이름만 바꾸고 그대로 통과해야 한다.

## 1. 요청 형식 (`contract.py`)

### `decide`

| 필드 | 검사 | 비고 |
|---|---|---|
| `tripId` | 지금과 같음 | |
| `type` | `heard` / `proactive` / `next_topic` / `farewell` | `reply`는 없앤다. 아직 앱이 붙지 않았으므로 호환 처리는 하지 않는다 |
| `text` | `heard`일 때 필수, 300자 이하 한 줄. 다른 `type`이면 보내면 안 됨 | 지금의 `driverSaid` |
| `canSpeak` | boolean 필수 | 지금과 같음 |
| `talkMode` | `together` / `off`. 없으면 `together` | |
| `passenger` | `null`, 없음, 또는 `{ "relationship": ... }` | 객체 안에 다른 키가 있으면 400 |
| `passenger.relationship` | `coworker` / `family` / `friend` / `partner` / `other` | |
| `vehicle` | 지금과 같음(A 형식) | |

`TurnRequest`에 `talk_mode`, `relationship`(`None`이면 혼자)을 더한다. `type`은 `heard`·`proactive`·`next_topic`·`farewell`로 바꾸고, `driver_said`는 `text`로 이름을 바꾼다.

### `trip/start`

`talkMode`, `passenger`를 선택으로 받는다. 받은 값으로 세션 상태를 정하고, 동승이면 소재를, 혼자면 먼저 걸 말을 미리 만든다.

## 2. 세션 상태 (`session.py`)

`Session`에 더하는 필드:

```python
relationship: Relationship | None = None      # None이면 혼자
talk_mode: Literal["together", "off"] = "together"
topics: list[Topic] = []                      # 미리 만든 소재(앞에서부터 쓴다)
topics_made_for: Relationship | None = None   # 소재를 만든 관계. 바뀌면 버린다
topics_made_at: int | None = None
topic_preparation: asyncio.Task | None = None # 소재를 만드는 중인 작업
offered_tags: list[str] = []                  # 이번 운행에서 낸 소재 주제(최근 20개)
last_topic_at: int | None = None              # 마지막으로 소재를 낸 시각(3분 간격)
last_question_at: int | None = None           # 옆자리가 마지막으로 질문한 시각(15초 대답 창)
```

`ConversationTurn`에 더하는 필드:

```python
speaker: Literal["driver", "occupant", "agent"]   # occupant: 동승 모드에서 들린 말(누가 했는지 모름)
segment: Literal["solo", "passenger"]             # 운행 끝 요약에서 동승 구간을 뺄 때 쓴다
```

`Topic`:

```python
@dataclass(frozen=True)
class Topic:
    text: str   # 말할 문장 1~2개, 100자 이하
    tag: str    # 주제 이름, 20자 이하. 예: "출근길 습관"
```

## 3. 상태가 바뀔 때 (`respond.py` → `apply_state`)

`decide`와 `trip/start`를 받을 때마다, 처리하기 전에 요청의 `relationship`·`talk_mode`를 세션과 비교한다.

| 바뀐 것 | 처리 |
|---|---|
| 혼자 → 동승 | 혼자 모드용으로 미리 만든 말(`prepared`)을 버린다. 소재를 미리 만들기 시작한다. `last_topic_at`을 지금으로 둔다(타자마자 소재를 던지지 않게) |
| 동승 → 혼자 | 소재 목록을 비운다. `last_proactive_at`을 지금으로 둔다(내리자마자 운전자에게 말을 걸지 않게). 먼저 걸 말을 미리 만들기 시작한다 |
| 관계가 바뀜 | 소재 목록을 비우고 다시 만든다 |
| `together` → `off` | 아무것도 버리지 않는다. 다시 켜면 이어서 쓴다 |

## 4. 나눠 보내기 (`respond.py` → `respond_stream`)

| 상태 | `heard` | `proactive` | `next_topic` | `farewell` |
|---|---|---|---|---|
| `off` (혼자·동승 모두) | 침묵 `talk_off`. 대화 기록에도 남기지 않음 | 침묵 `talk_off` | 침묵 `talk_off` | 마무리 한마디 |
| 혼자 + 같이 얘기 | 지금의 `reply` 처리 | 지금의 `proactive` 처리 | 400이 아니라 `proactive`처럼 처리하되 간격 제한은 무시 | 마무리 한마디 |
| 동승 + 같이 얘기 | 5장 규칙 | 6장 소재 내기 | 6장 소재 내기(간격 무시) | 마무리 한마디 |

`canSpeak: false`이면 지금처럼 말하지 않는다. 단, `heard`의 들린 말은 대화 기록에 남긴다(지금과 같음). 동승 모드에서 끄기 명령을 들었다면 말은 하지 않고 `modeChange`만 돌려준다.

## 5. 동승 모드에서 들린 말 처리 (`passenger.py` → `classify_heard`)

위에서부터 처음 맞는 규칙 하나를 쓴다. LLM은 부르지 않는다.

| 순서 | 규칙 | 판별 | 결과 |
|---|---|---|---|
| 1 | 졸음 | 기존 `DROWSY` 정규식 | 고정 응답. 동승 모드용 문장: "운전하시는 분이 졸리면 쉬어 가는 게 안전해요. 가까운 쉼터에서 잠깐 쉬었다 가요." 소재를 15분 쉰다 |
| 2 | 끄기 | `우리끼리\s?(얘기\|이야기)`, `옆자리\s?(야\|아)?\s?(꺼\|그만\|조용)`, 이름 + 기존 `QUIET` 정규식 | "알겠어요. 두 분 편하게 이야기하세요." + `modeChange: "off"` |
| 3 | 다른 소재 | `다른\s?(얘기\|이야기\|거\|주제)` + `해\s?줘\|없어\|해 봐` | 6장 소재 내기(간격 무시) |
| 4 | 이름 부름 | `옆자리(야\|아\|씨)?` | 대답(동승용 대답 지시문, 스트리밍) |
| 5 | 대답 창 | `last_question_at`에서 15초 안 | 짧게 반응(동승용 대답 지시문, `answeringQuestion: true`) |
| 6 | 그 밖 | | 침묵 `listening`. 대화 기록에는 남긴다 |

- 기존 `QUIET` 정규식("시끄러", "조용히" 등)은 두 사람끼리도 쓰는 말이라, 동승 모드에서는 이름과 함께 나왔을 때만 끄기로 본다.
- 동승 모드의 대답은 `expectReply`를 항상 `false`로 둔다. 질문으로 끝나도 마이크를 다시 열지 않는다.
- 대답할 때 쓰는 말 이력(`recentTurns`)에는 두 사람의 최근 대화도 들어간다. 소재와 반응이 흐름에 맞게 하려는 것이다.

## 6. 소재 (`passenger.py`)

### 미리 만들기 `prepare_topics(session, input)`

- realtime 작업, JSON 형식(`topic_batch.py`)으로 한 번에 3개를 만든다.
- 이미 만드는 중이면 그 작업을 돌려준다(`prepare_proactive`와 같은 방식).
- **넘기는 데이터:**

```python
{
  "currentDate", "currentTime", "dateHints",      # 지금과 같음
  "relationship": "coworker",
  "vehicle": {...},                               # destination, region, remainingMin, drivingMinutes 등
  "offeredTags": ["출근길 습관", ...],              # 이번 운행에서 이미 낸 주제
  "recentTurns": [...],                           # 최근 8개. 두 사람의 대화 포함
}
```

- **결과 검사:** 소재마다 아래를 검사하고, 통과한 것만 남긴다.
  - 문장 100자 이하, 주제 이름 20자 이하, 제어 문자 없음
  - 앱이 못 하는 일 제안(`offers_unavailable_action`)이 없을 것
  - 관계별 금지어(7장)가 없을 것
  - 이미 낸 주제(`offeredTags`)와 겹치지 않을 것
- 하나도 안 남거나 LLM이 실패하면 목록을 비워 둔다. 꺼낼 때 비상용 소재를 쓴다.

### 꺼내기 `take_topic(session, now, ignore_interval)`

1. `ignore_interval`이 아니면 `last_topic_at`에서 3분이 안 됐을 때 침묵 `topic_cooldown`을 돌려준다.
2. 목록이 신선하면(관계가 같고 15분 안) 맨 앞 소재를 꺼낸다.
3. 비어 있으면:
   - `proactive`: 침묵 `preparing`을 돌려주고 만들기 시작한다. 혼자 모드와 같은 방식이다.
   - `next_topic` 또는 "다른 소재" 음성: 사람이 기다리고 있으므로 **비상용 소재**(`fixed_lines.py`, 관계별 5개)에서 아직 안 낸 것을 바로 낸다.
4. 꺼낸 뒤 1개 이하로 남으면 뒤에서 다시 채운다.
5. `offered_tags`, `last_topic_at`을 남긴다. 질문으로 끝나면 `last_question_at`도 남긴다.
6. 응답의 `topic`에 주제 이름을 넣는다.

### 소재 응답 형식 `topic_batch.py`

```json
{
  "type": "object",
  "properties": {
    "topics": {
      "type": "array", "minItems": 0, "maxItems": 3,
      "items": {
        "type": "object",
        "properties": {
          "text": { "type": "string", "maxLength": 100 },
          "tag":  { "type": "string", "maxLength": 20 }
        },
        "required": ["text", "tag"]
      }
    }
  },
  "required": ["topics"]
}
```

`parse_topic_batch`는 구조가 틀리면 `None`을 돌려주고, 개별 소재가 틀리면 그 소재만 버린다(`parse_memory_candidates`와 같은 방식).

## 7. 지시문 (`prompts.py`)

### 공통으로 쓰는 것
`VOICE_RULES`(해요체, 두 문장 이내, 앱이 못 하는 일 제안 금지, 사람인 척하지 않기, 지어내지 않기)를 그대로 쓴다.

### `PASSENGER_TOPIC_SYSTEM_PROMPT` (소재 만들기)
- 역할: 차에 함께 탄 두 사람 사이에서 이야깃거리를 건네는 진행자. 대화의 주인공은 두 사람이다.
- 소재는 두 사람 모두 끼어들 수 있는 것으로 고른다. 질문은 동승자를 향하게 하고, 운전자가 깊이 생각해야 하는 질문은 하지 않는다.
- `offeredTags`와 겹치지 않게 하고, `recentTurns`에서 두 사람이 이미 이야기한 것을 이어 갈 수 있으면 이어 간다.
- 관계별 방향과 피할 것(아래 표)을 지킨다.
- `vehicle.region`, `vehicle.destination`, `vehicle.remainingMin`을 소재로 쓸 수 있다. 지역에 얽힌 역사·명소 같은 사실은 지어내지 않고, 지역 이름을 계기로 한 질문까지만 한다.

### `PASSENGER_REPLY_SYSTEM_PROMPT` (이름을 불렀을 때, 대답 창)
- 짧게 반응하고 빠진다. 한두 문장.
- `answeringQuestion`이면 공감하고 마무리하며, 새 질문을 하지 않는다.
- 이름을 불렀으면 물은 것에만 답한다.

### 관계별 규칙 (지시문에 넣는 표 + 서버 금지어 검사)

| 관계 | 방향 | 피할 것(지시문) | 서버 금지어 예시(정규식) |
|---|---|---|---|
| `coworker` | 출퇴근, 점심, 취미, 여행 | 연봉, 연애, 회사·상사 험담 | `연봉\|월급\|연애\|애인\|사귀` |
| `family` | 추억, 여행 계획, 음식 | 결혼·취업 재촉, 성적, 외모 | `결혼\s?(언제\|안\|해야)\|취업\|성적\|살\s?(쪘\|빠)` |
| `friend` | 요즘 관심사, 옛날 이야기, 여행 | 돈 문제, 연애 캐묻기 | `돈\s?(빌\|갚)\|애인\|연애` |
| `partner` | 데이트 장소, 음식, 여행, 취향 | 전 애인, 결혼·출산 재촉, 외모 평가 | `전\s?(애인\|남친\|여친)\|결혼\s?언제\|아이\s?(언제\|낳)\|살\s?(쪘\|빠)` |
| `other` | 목적지, 시간대, 계절 | 개인적인 질문 전부 | `나이\|결혼\|애인\|연봉\|사는\s?곳\|어디\s?살` |

모든 관계 공통 금지어: 정치·종교·성적인 표현(밸런스 게임 카드 검사에서 쓴 목록을 함께 쓴다).

금지어 검사는 지시문을 어긴 경우를 막는 마지막 장치다. 너무 넓게 잡으면 멀쩡한 소재까지 버리므로, 8단계에서 실제 결과를 보고 조정한다.

## 8. 고정 문장 (`fixed_lines.py`)

| 이름 | 내용 |
|---|---|
| `FAREWELL_SOLO` | "오늘도 수고 많으셨어요. 조심히 들어가세요." 등 3개 |
| `FAREWELL_PASSENGER[관계]` | "두 분 이야기 즐거웠어요. 조심히 들어가세요." 등 관계별 2개 |
| `BACKUP_TOPICS[관계]` | 관계별 5개. LLM이 실패하거나 소재가 없을 때 "다른 소재"에 바로 쓴다 |
| `PASSENGER_DROWSY` | 5장 규칙 1 |
| `PASSENGER_OFF_ACK` | "알겠어요. 두 분 편하게 이야기하세요." |

`farewell`은 LLM 없이 고른다. 이미 쓴 문장은 같은 운행에서 다시 쓰지 않는다.

## 9. 운행 끝 요약 (`summarize_trip.py`)

- `segment == "solo"`인 대화만 요약 모델에 넘긴다.
- 혼자 구간에 운전자 말이 없으면 지금처럼 LLM을 부르지 않고 빈 요약을 돌려준다.
- 동승 구간에서 운전자가 한 말도 넘기지 않는다. 동승 모드에서는 누가 한 말인지 모르기 때문이다.

## 10. 응답 (`app.py`)

`end_payload`에 더하는 것:

| 필드 | 언제 |
|---|---|
| `modeChange: "off"` | 끄기 명령을 들었을 때 |
| `topic: "출근길 습관"` | 소재를 냈을 때 |

새 `reason` 값: `listening`, `talk_off`, `topic`(소재를 냄), `backup_topic`(비상용 소재를 냄), `topic_cooldown`, `farewell`, `mode_off`(끄기 명령에 답함).

## 11. 테스트

| 파일 | 확인할 것 |
|---|---|
| `test_contract.py` | 새 `type`·`text`·`talkMode`·`passenger` 검사. `heard`인데 `text`가 없음, `passenger.relationship`이 틀림, `passenger`에 모르는 키 → 400 |
| `test_passenger_rules.py` (새 파일) | `classify_heard`: 졸음 / 끄기(이름 없는 "시끄러"는 끄기가 아님) / 다른 소재 / 이름 부름 / 15초 대답 창 안과 밖 / 그 밖 |
| `test_topics.py` (새 파일) | 소재 형식 검사, 관계별 금지어로 버리기, 이미 낸 주제 버리기, 3분 간격, `next_topic`은 간격 무시, 비었을 때 `proactive`는 `preparing`이고 `next_topic`은 비상용 소재, 1개 이하로 남으면 다시 채움, 관계가 바뀌면 버림 |
| `test_respond.py` | 상태 변화: 혼자→동승이면 `prepared`를 버림, 동승→혼자면 소재를 비움. `off`면 아무것도 안 하고 기록도 안 남김. 동승 모드 대답은 `expectReply`가 항상 `false` |
| `test_summarize_trip.py` | 동승 구간은 요약 데이터에서 빠짐. 혼자 구간이 없으면 LLM을 부르지 않음 |
| `test_api.py` | `modeChange`·`topic`이 응답에 들어감. `trip/start`에 `passenger`가 있으면 소재를 미리 만듦 |

## 12. 실제 Gemini로 확인 (`scripts/live_check.py`에 동승 시나리오 추가)

- 관계 다섯 가지 × 소재 3개를 2번씩 만들어 본다.
- 확인할 것:
  - 질문이 동승자를 향하는지
  - 피할 주제가 나오지 않는지(금지어 검사에 걸린 비율도 본다)
  - 두 문장 이내인지
  - 같은 주제가 반복되지 않는지
  - "기타"에서 개인적인 질문이 나오지 않는지
- 시연 시나리오(팀 문서 8장)를 처음부터 끝까지 돌려 본다.
- 결과를 보고 지시문과 금지어를 고친다.

## 13. 구현 순서

| 단계 | 내용 | 예상 | 끝난 기준 |
|---|---|---|---|
| 1 | 요청 형식 바꾸기(`reply`→`heard`, `driverSaid`→`text`, 새 필드), 기존 테스트 고치기 | 1시간 | 기존 동작 그대로 테스트 통과 |
| 2 | 세션 필드, 상태 변화 처리, `off` 처리 | 1시간 | 3장 표 테스트 통과 |
| 3 | `classify_heard`와 명령 규칙, 동승용 고정 문장 | 1시간 | 5장 표 테스트 통과 |
| 4 | 소재 형식·검사, 동승 지시문, 관계별 규칙 | 1~2시간 | 형식·금지어 테스트 통과 |
| 5 | 소재 미리 만들기·꺼내기·다시 채우기, 3분 간격, 비상용 소재 | 1~2시간 | 6장 테스트 통과 |
| 6 | `farewell`, 요약에서 동승 구간 빼기, 응답 필드 | 30분 | 9·10장 테스트 통과 |
| 7 | 실제 Gemini로 소재 품질 확인, 지시문·금지어 다듬기 | 1~2시간 | 12장 확인 항목 통과 |
| 8 | API 계약 문서, 회의용 페이지, README 반영 | 30분 | 문서와 코드의 필드 이름이 같음 |

단계마다 커밋한다. 1단계가 끝나면 앱 쪽에 바뀐 필드 이름(`heard`, `text`)을 먼저 알린다.

## 14. 위험과 대응

| 위험 | 대응 |
|---|---|
| 연속 인식이 안 되거나 끊김이 심함 | 같이 얘기 모드에서는 소재 던지기만 하고, 들린 말 처리는 이름 부름만 남긴다 |
| 동승 모드에서 옆자리가 너무 자주 끼어듦 | 5장 규칙 4·5만 대답하므로 기본은 조용하다. 대답 창 15초를 줄여 조정한다 |
| 소재가 뻔하거나 어색함 | 12장에서 관계별로 다듬는다. 비상용 소재는 사람이 직접 쓴다 |
| Gemini가 느려서 소재가 늦음 | 미리 만들어 두므로 소재 내기는 기다리지 않는다. "다른 소재"는 비상용 소재로 바로 낸다 |
| 누가 말했는지 몰라서 생기는 오해(동승자의 "졸려"에 운전자 쉬기 권유) | 동승 모드 졸음 문장을 "운전하시는 분이 졸리면"으로 쓴다 |
