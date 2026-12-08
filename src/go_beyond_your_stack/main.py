from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Go Beyond Your Stack")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()


def run() -> None:  # pragma: no cover - thin launcher
    import uvicorn  # noqa: PLC0415

    uvicorn.run("go_beyond_your_stack.main:app", reload=True)
