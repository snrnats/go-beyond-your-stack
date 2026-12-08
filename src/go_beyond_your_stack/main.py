from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from go_beyond_your_stack.problems import add_problem_handlers
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_graph import router as skill_graph_router
from go_beyond_your_stack.skill_graph.loader import load_skill_graph
from go_beyond_your_stack.skills import router as skills_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        app.state.skill_graph = load_skill_graph(settings.skill_graph_path)
        engine = create_async_engine(settings.database_url)
        app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
        yield
        await engine.dispose()

    app = FastAPI(title="Go Beyond Your Stack", lifespan=lifespan)
    add_problem_handlers(app)
    app.include_router(skill_graph_router.router)
    app.include_router(skills_router.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()


def run() -> None:  # pragma: no cover - thin launcher
    import uvicorn  # noqa: PLC0415

    uvicorn.run("go_beyond_your_stack.main:app", reload=True)
