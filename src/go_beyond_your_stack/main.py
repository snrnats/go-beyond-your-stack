from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from procrastinate.connector import BaseConnector
from pydantic_ai.models import Model
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from go_beyond_your_stack.goals import router as goals_router
from go_beyond_your_stack.goals.commands import recalculate_outdated_goals
from go_beyond_your_stack.observability import configure_observability
from go_beyond_your_stack.problems import add_problem_handlers
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks import router as skill_checks_router
from go_beyond_your_stack.skill_checks.questions import CheckLength
from go_beyond_your_stack.skill_checks.tasks import create_queue, running_queue
from go_beyond_your_stack.skill_graph import router as skill_graph_router
from go_beyond_your_stack.skill_graph.loader import load_skill_graph
from go_beyond_your_stack.skills import router as skills_router
from go_beyond_your_stack.users import router as users_router


def create_app(
    settings: Settings | None = None,
    *,
    grader_model: Model | None = None,
    queue_connector: BaseConnector | None = None,
) -> FastAPI:
    """The service. `grader_model` and `queue_connector` are seams for tests: the LLM that
    grades, and where the grading queue keeps its jobs (see `create_queue`).
    """
    settings = settings or Settings()
    configure_observability("go-beyond-your-stack", settings.phoenix_collector_endpoint)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        app.state.skill_graph = load_skill_graph(settings.skill_graph_path)
        app.state.check_length = CheckLength(settings.check_length_mc, settings.check_length_eb)
        engine = create_async_engine(settings.database_url)
        try:
            app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
            if settings.recalculate_outdated_goals_on_startup:
                # C9: paths built from another graph version follow the one just loaded.
                await recalculate_outdated_goals(app.state.sessionmaker, app.state.skill_graph)
            app.state.queue = create_queue(
                settings,
                app.state.sessionmaker,
                app.state.skill_graph,
                model=grader_model,
                connector=queue_connector,
            )
            async with running_queue(app.state.queue, worker=settings.run_worker):
                yield
        finally:
            await engine.dispose()

    app = FastAPI(title="Go Beyond Your Stack", lifespan=lifespan)
    add_problem_handlers(app)
    app.include_router(skill_graph_router.router)
    app.include_router(skills_router.router)
    app.include_router(goals_router.goal_templates_router)
    app.include_router(goals_router.router)
    app.include_router(skill_checks_router.router)
    app.include_router(skill_checks_router.question_bank_router)
    app.include_router(users_router.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()


def run() -> None:  # pragma: no cover - thin launcher
    import uvicorn  # noqa: PLC0415

    uvicorn.run("go_beyond_your_stack.main:app", reload=True)
