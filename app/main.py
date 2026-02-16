from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import app.core.config
from app.api.routes import router

app = FastAPI(title="ADI Microservice")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

@app.get("/")
async def root():
    return {"message": "ADI Microservice ready ✅"}
