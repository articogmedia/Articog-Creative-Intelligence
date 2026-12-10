from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Articog Creative Intelligence API", version="0.1.0")

class ReviewRequest(BaseModel):
    use_case: str
    objective: str
    territory: str
    language: str
    platform: str

@app.get("/health")
def health():
    return {"status": "ok", "service": "articog-review-api", "processing": "not_implemented"}

@app.post("/api/reviews")
def create_review(payload: ReviewRequest):
    # TODO: validate authorized upload, persist project/review, enqueue processing job.
    return {"status": "not_implemented", "message": "Connect private upload storage and the asynchronous processing queue before enabling reviews.", "received": payload.model_dump()}
