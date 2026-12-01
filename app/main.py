
from fastapi import FastAPI

app = FastAPI(
    title="SaveAnyMedia API",
    description="Universal Media Processing Platform",
    version="1.0.0"
)


@app.get("/")
def home():
    return {
        "message": "Welcome to SaveAnyMedia.com",
        "status": "running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }
