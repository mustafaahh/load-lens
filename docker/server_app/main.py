import asyncio
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

SERVER_NAME = os.getenv("SERVER_NAME", "srv-01")
CAPACITY_RPS = float(os.getenv("CAPACITY_RPS", "80"))
BASE_LATENCY_MS = float(os.getenv("BASE_LATENCY_MS", "15"))

sem_size = max(1, round(CAPACITY_RPS * BASE_LATENCY_MS / 1000))
semaphore = asyncio.Semaphore(sem_size)

failure_mode = False
slow_factor = 1.0
request_count = 0

app = FastAPI()


class SlowRequest(BaseModel):
    factor: float = 0.5


@app.get("/work")
async def work():
    global request_count
    if failure_mode:
        raise HTTPException(status_code=503, detail="server failed")
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=2.0)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=503, detail="capacity exceeded")
    try:
        latency_s = (BASE_LATENCY_MS / 1000.0) * slow_factor
        await asyncio.sleep(latency_s)
        request_count += 1
        return JSONResponse(
            content={"server": SERVER_NAME},
            headers={"X-Server": SERVER_NAME},
        )
    finally:
        semaphore.release()


@app.get("/health")
async def health():
    if failure_mode:
        raise HTTPException(status_code=503)
    return {"status": "ok"}


@app.post("/admin/fail")
async def admin_fail():
    global failure_mode
    failure_mode = True
    return {"failure_mode": True}


@app.post("/admin/restore")
async def admin_restore():
    global failure_mode, slow_factor
    failure_mode = False
    slow_factor = 1.0
    return {"failure_mode": False, "slow_factor": 1.0}


@app.post("/admin/slow")
async def admin_slow(body: SlowRequest):
    global slow_factor
    slow_factor = body.factor
    return {"slow_factor": slow_factor}


@app.get("/stats")
async def stats():
    return {"server": SERVER_NAME, "requests_handled": request_count}
