"""AI server skeleton. Vehicle state JSON in, one of speak / silent / ask_permission out."""
from fastapi import FastAPI

app = FastAPI(title="Seatmate AI")


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/decide")
def decide(state: dict):
    # ponytail: stub. B replaces this with the LLM call.
    return {"action": "silent", "text": None}
