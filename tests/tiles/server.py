import asyncio
import os
from pathlib import Path

import uvicorn


async def main() -> None:
    stop = Path(os.environ["TG26_SERVER_STOP_FILE"])
    server = uvicorn.Server(
        uvicorn.Config(
            "src.api.main:app",
            host="127.0.0.1",
            port=int(os.environ["TG26_SERVER_PORT"]),
            log_level="critical",
            access_log=False,
        )
    )
    task = asyncio.create_task(server.serve())
    while not task.done():
        if stop.exists():
            server.should_exit = True
        await asyncio.sleep(0.05)
    await task


if __name__ == "__main__":
    asyncio.run(main())
