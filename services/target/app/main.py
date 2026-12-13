import os
from hashlib import sha256
from socket import gethostname

from fastapi import FastAPI, Response


def read_iterations() -> int:
    try:
        value = int(os.getenv("WORK_ITERATIONS", "58000"))
        if value > 0:
            return value
    except ValueError:
        pass
    raise ValueError("WORK_ITERATIONS должно быть положительным целым числом")


ITERATIONS = read_iterations()
INSTANCE = gethostname()
app = FastAPI()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/work")
def work(response: Response) -> dict[str, str | int]:
    digest = bytes(32)
    for _ in range(ITERATIONS):
        digest = sha256(digest).digest()
    response.headers["X-Instance-Id"] = INSTANCE
    return {"instance": INSTANCE, "iterations": ITERATIONS}
