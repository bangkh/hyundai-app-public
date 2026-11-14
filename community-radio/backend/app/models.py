from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

TOPICS = ['일상', '직장', '연애', '자동차', '게임', 'IT', '미스터리', '반려동물', '군대', '역사소설', '잡학']
class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')
class Axes(Strict):
    profanity: int = Field(0, ge=0, le=4)
    sexual: int = Field(0, ge=0, le=4)
    violence: int = Field(0, ge=0, le=4)
    dark_humor: int = Field(0, ge=0, le=4)
class Profile(Strict):
    interests: list[Literal['일상','직장','연애','자동차','게임','IT','미스터리','반려동물','군대','역사소설','잡학']] = Field(default_factory=lambda:['일상','IT'], max_length=11)
    level: int = Field(1, ge=0, le=4)
    axes: Axes = Field(default_factory=lambda: Axes(profanity=4,sexual=1,violence=1,dark_humor=2))
    excluded_warnings: list[Literal['전쟁','강압·얼차려','음주운전','위험한 운전','직장 내 압박']] = Field(default_factory=list)
class Feedback(Strict):
    post_id: str
    action: Literal['like','dislike','skip','complete','report']
class SessionRequest(Strict):
    minutes: Literal[5,10,20,0] = 5
    post_id: str | None = None
class Progress(Strict):
    post_id: str | None
    char_index: int = Field(0, ge=0)
class AudioRequest(Strict):
    speed: float = Field(1, ge=.75, le=1.5)
    voice: str = 'ko-KR'

class PostView(BaseModel):
    id: str
    title: str
    body: str
    tags: list[str]
    source: str
    source_url: str | None
    source_author_display: str
    rights_status: str
    rights_reference: str
    severity: Axes
    safety_status: Literal['allow','review','block']
    classification_confidence: float
    score: float
    score_parts: dict[str,float]
    softened: bool
    duplicate_cluster_id: str
    content_kind: str = "fiction"
    content_warnings: list[str] = Field(default_factory=list)
    editorial_note: str = ""
    original_severity: Axes = Field(default_factory=Axes)
class FeedResponse(BaseModel):
    items: list[PostView]
    total: int
    sample_total: int
class SessionResponse(BaseModel):
    id: str
    queue: list[str]
    minutes: int
    estimated_seconds: int
    current_id: str | None
    char_index: int
    episodes: list[PostView]
class ScriptResponse(BaseModel):
    text: str
    provider: str
    fiction: bool
class AudioResponse(BaseModel):
    mode: str
    text: str
    voice: str
    speed: float
    duration_ms: int
    duration_is_estimate: bool
    audio_url: str | None
    timing: list[dict]
    notice: str

class FilterPreview(Strict):
    text: str = Field(min_length=1, max_length=20000)
