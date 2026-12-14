import asyncio

from fastapi import APIRouter, Request

from axon_takehome.store import Report, read_report

router = APIRouter()


@router.get("/v1/report", response_model=Report)
async def get_report(request: Request) -> Report:
    return await asyncio.to_thread(read_report, request.app.state.db_path)
