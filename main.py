"""Compatibility entry point: run with ``uvicorn main:app`` or ``python main.py``."""

import os

from app.main import app

__all__ = ["app"]


if __name__ == "__main__":
    # Lets PyCharm/VS Code "Debug" this file directly, like a Spring Boot
    # main class: the IDE starts the debugger and this block starts the server.
    # Set PORT to run on another port when 8000 is already in use.
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), reload=False)
