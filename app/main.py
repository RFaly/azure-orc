from fastapi import FastAPI
from app.api.routes import router

app = FastAPI(title="ADI Microservice")

app.include_router(router)

@app.get("/")
async def root():
    return {"message": "ADI Microservice ready ✅"}
