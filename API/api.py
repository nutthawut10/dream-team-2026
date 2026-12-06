import os
import hmac
import logging
from datetime import date
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Header, Depends, Query, Request
from pydantic import BaseModel

from server import get_db_connection, close_db_connection

logger = logging.getLogger(__name__)


def _verify_api_key(x_api_key: Optional[str] = Header(default=None)):
    expected = (os.environ.get("DREAMTEAM_API_KEY") or "").strip()
    if not expected:
        raise HTTPException(status_code=403, detail="API access is disabled")
    if not x_api_key or not hmac.compare_digest(x_api_key.strip(), expected):
        raise HTTPException(status_code=401, detail="Invalid API key")


class WorkoutActivity(BaseModel):
    id: int
    wo_date: Optional[date] = None
    wo_time: Optional[float] = None
    wo_distance: Optional[float] = None
    wo_fname: Optional[str] = None
    mem_user: Optional[str] = None
    wo_checking: Optional[int] = None

    class Config:
        from_attributes = True


class Member(BaseModel):
    mem_id: int
    mem_user: str
    mem_fname: Optional[str] = None
    mem_lname: Optional[str] = None
    mem_company: Optional[str] = None
    mem_class: Optional[str] = None
    mem_status: Optional[int] = None

    class Config:
        from_attributes = True


app = FastAPI(
    title="Dream Team API",
    description="API for Dream Team Management System",
    version="2.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def api_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store, no-cache, must-revalidate")
    return response


@app.get("/", tags=["General"], include_in_schema=False)
def read_root():
    return {"status": "ok", "service": "Dream Team API"}


@app.get("/all_activity", tags=["Activity"], response_model=List[WorkoutActivity], dependencies=[Depends(_verify_api_key)])
def get_all_activity(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise HTTPException(status_code=503, detail="Database unavailable")
        with con.cursor() as cur:
            cur.execute("""
                SELECT id, wo_date, wo_time, wo_distance, wo_fname, mem_user, wo_checking
                FROM tb_workout_inputdata
                ORDER BY wo_datetimestamp DESC
                LIMIT %s OFFSET %s
            """, (limit, offset))
            return cur.fetchall() or []
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"FastAPI get_all_activity error: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        if con:
            close_db_connection(con)


@app.get("/member", tags=["Member"], response_model=List[Member], dependencies=[Depends(_verify_api_key)])
def get_all_members(
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise HTTPException(status_code=503, detail="Database unavailable")
        with con.cursor() as cur:
            cur.execute("""
                SELECT mem_id, mem_user, mem_fname, mem_lname, mem_company, mem_class, mem_status
                FROM tb_member
                WHERE mem_status = 1
                ORDER BY mem_id ASC
                LIMIT %s OFFSET %s
            """, (limit, offset))
            return cur.fetchall() or []
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"FastAPI get_all_members error: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        if con:
            close_db_connection(con)
