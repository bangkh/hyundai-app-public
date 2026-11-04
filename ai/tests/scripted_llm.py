"""테스트용 LLM. 정해 둔 순서대로 답하고, 받은 요청과 스트림이 중간에 닫혔는지 기록한다."""

from seatmate.llm.types import LlmFail, LlmOk, StreamDelta, StreamDone


class ScriptedLlm:
    provider = "mock"

    def __init__(self, json=(), streams=()):
        self.json = list(json)  # 각 항목: 모델이 낸 JSON 값, 또는 "FAIL"
        self.streams = list(streams)  # 각 항목: (글자 조각 목록, 오류 코드 또는 None)
        self.json_requests = []
        self.stream_requests = []
        self.closed_early = False

    async def generate(self, request):
        self.json_requests.append(request)
        reply = self.json.pop(0) if self.json else "FAIL"
        if reply == "FAIL":
            return LlmFail(error="TIMEOUT", model="test", latency_ms=0)
        value = request.parse(reply)
        return (
            LlmFail(error="SCHEMA_INVALID", model="test", latency_ms=0)
            if value is None
            else LlmOk(value=value, model="test", latency_ms=0)
        )

    async def stream_text(self, request):
        self.stream_requests.append(request)
        chunks, error = self.streams.pop(0) if self.streams else ([], "TIMEOUT")
        finished = False
        try:
            for text in chunks:
                yield StreamDelta(text)
            finished = True
            yield StreamDone(model="test", first_chunk_ms=1 if chunks else None, latency_ms=1, error=error)
        finally:
            if not finished:
                self.closed_early = True

    def last_stream_data(self):
        return self.stream_requests[-1].data
