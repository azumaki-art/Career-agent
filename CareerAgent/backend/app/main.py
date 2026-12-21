from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.auth import router

app = FastAPI(title="CareerAgent")
app.include_router(router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    # エラーの input や ctx にパスワードが入ることがある。
    details = [
        {"loc": error["loc"], "type": error["type"]}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": details})
