import pytest

from seatmate.llm.config import LlmConfigError, read_llm_config


def test_defaults_to_mock_without_settings():
    config = read_llm_config({})
    assert config.provider == "mock"
    assert config.tasks["realtime"].model == "gemini-3.5-flash-lite"
    assert config.tasks["realtime"].first_chunk_hedge_ms == 1200
    assert config.tasks["summary"].model == "gemini-3.6-flash"
    assert config.tasks["summary"].first_chunk_hedge_ms is None


def test_gemini_requires_key():
    with pytest.raises(LlmConfigError, match="GEMINI_API_KEY"):
        read_llm_config({"LLM_PROVIDER": "gemini"})
    assert read_llm_config({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "k"}).gemini_api_key == "k"


@pytest.mark.parametrize(
    "env",
    [
        {"LLM_PROVIDER": "openai"},
        {"LLM_THINKING_REALTIME": "max"},
        {"LLM_TIMEOUT_MS_REALTIME": "0"},
        {"LLM_TIMEOUT_MS_REALTIME": "-1"},
        {"LLM_MOCK_FAIL": "BOOM"},
    ],
)
def test_rejects_invalid_values(env):
    with pytest.raises(LlmConfigError):
        read_llm_config(env)


def test_hedge_values_outside_limits_are_turned_off():
    config = read_llm_config(
        {"LLM_TIMEOUT_MS_REALTIME": "1000", "LLM_HEDGE_MS_REALTIME": "1500", "LLM_FIRST_CHUNK_HEDGE_MS_REALTIME": "0"}
    )
    task = config.tasks["realtime"]
    assert task.hedge_delay_ms is None
    assert task.first_chunk_hedge_ms is None
    assert task.first_chunk_timeout_ms == 1000  # 전체 제한 시간보다 길 수 없다
