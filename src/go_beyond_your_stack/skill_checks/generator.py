"""The generator and the solver: the LLM calls that draft Questions for the Question Bank (V2)
and answer a drafted multiple-choice one without its key (V3).

The pydantic-ai edge of filling the bank. What becomes of a draft is decided by the pure rules
of `question_bank.py`; an explain-back draft is tested with the grader of `grader.py`.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models import Model
from pydantic_ai.profiles.anthropic import AnthropicEffort

from go_beyond_your_stack.skill_checks.answers import OPTIONS
from go_beyond_your_stack.skill_checks.llm import Llm, LlmUnavailableError
from go_beyond_your_stack.skill_checks.question_bank import ExplainBackDraft, MultipleChoiceDraft
from go_beyond_your_stack.skill_graph.graph import Topic

# Drafts questions of one kind: `(what to write about, how many)` → the drafts, which may be
# fewer or more than asked. Raises `LlmUnavailableError`.
type Generator[Draft] = Callable[[GenerationRequest, int], Awaitable[list[Draft]]]
# Answers one multiple-choice question: `(its prompt, the texts of its options)` → the index of
# the option chosen. It is given no key and no misconception. Raises `LlmUnavailableError`.
type Solver = Callable[[str, Sequence[str]], Awaitable[int]]

_SKILL_CHECK = """\
The questions are for a skill check: a short self-evaluation in which a software developer \
proves they have reached a level of a skill. You are given the skill, the level to reach, and \
the topics that lead to that level when there are any.\
"""

MULTIPLE_CHOICE_INSTRUCTIONS = f"""\
You write multiple-choice questions. {_SKILL_CHECK}

Write exactly the number of questions asked for, each about a different idea, spread over the \
topics given. Every question:
- tests understanding that a developer at that level has and one below it lacks: not trivia, \
and not recall of exact syntax;
- stands alone: its prompt holds everything needed to answer it;
- has exactly 4 options, exactly one of them correct, with no doubt among experts which one;
- has 3 wrong options that a developer below the level would plausibly choose. Each wrong \
option carries `misconception`: one sentence that names the mistaken belief behind it, written \
so that it teaches the person who chose it. The correct option's `misconception` is null;
- gives nothing away: options of similar length and form, no "all of the above" or "none of \
the above", and no option that refers to another by its position, because their order changes.

Never repeat or rephrase a question listed as already in the bank.
"""

EXPLAIN_BACK_INSTRUCTIONS = f"""\
You write explain-back questions: the developer explains an idea in their own words, in a few \
sentences, and the answer is graded against a rubric, one criterion at a time. {_SKILL_CHECK}

Write exactly the number of questions asked for, each about a different idea, spread over the \
topics given. Every question has:
- `prompt`: asks for an explanation (why, how, when, what goes wrong) that fits a short \
paragraph and needs no code to be run. It doesn't list the ideas the rubric looks for.
- `criteria`: the rubric, 3 to 5 criteria. Each is one single idea that a good answer states, \
never two ideas joined by "and", phrased so that a grader can tell from the answer alone \
whether it is there. `points` is a whole number, 1 or more: more for the ideas that matter most.
- `strong_answer`: an answer a developer at the level could write: a short paragraph of plain \
prose that states the idea of every criterion, correctly.
- `weak_answer`: an answer a developer below the level could plausibly write, at least one \
full sentence: it leaves out or gets wrong one or more of the criteria.

The two answers are used to test the question before it is stored. Nobody taking a skill check \
sees them.

Never repeat or rephrase a question listed as already in the bank.
"""

SOLVER_INSTRUCTIONS = """\
You answer one multiple-choice question of a skill check for software developers. Exactly one \
of its options is correct. Work out which one, and return its number.
"""


@dataclass(frozen=True)
class GenerationRequest:
    """What a batch of questions is written about (V2): a Skill Increment, by the skill's name
    and the level's number, name and description (when there is one), its Topics, and the
    prompts of the questions the bank already holds for it.
    """

    skill: str
    level: int
    level_name: str
    level_description: str = ""
    topics: tuple[Topic, ...] = ()
    banked_prompts: tuple[str, ...] = ()


class Drafts[Draft](BaseModel):
    """What the model returns to a request for questions of one kind."""

    # The schema the model is given is named plainly, whatever the kind of draft.
    model_config = ConfigDict(title="Drafts")

    questions: list[Draft]


class Choice(BaseModel):
    """What the model returns for one multiple-choice question: the number of an option."""

    option: int = Field(ge=OPTIONS[0], le=OPTIONS[-1])


# Without a model: it is given with each run, so importing this needs no provider or API key.
# One retry for output that fails the declared schema, as the grader has (V11).
multiple_choice_agent = Agent(
    output_type=Drafts[MultipleChoiceDraft],
    instructions=MULTIPLE_CHOICE_INSTRUCTIONS,
    retries={"output": 1},
)
explain_back_agent = Agent(
    output_type=Drafts[ExplainBackDraft],
    instructions=EXPLAIN_BACK_INSTRUCTIONS,
    retries={"output": 1},
)
_solver = Agent(output_type=Choice, instructions=SOLVER_INSTRUCTIONS, retries={"output": 1})


def make_generator[Draft](  # noqa: PLR0913 - the agent, its model, and how every LLM call is made
    agent: Agent[None, Drafts[Draft]],
    model: Model | str,
    *,
    effort: AnthropicEffort,
    timeout: float,
    attempts: int,
    retry_delay: float,
) -> Generator[Draft]:
    """A generator of the drafts `agent` writes, `multiple_choice_agent` or
    `explain_back_agent`, that asks `model` as `make_grader` does: at `effort`, within
    `timeout` seconds a call, and up to `attempts` calls when there is no response (V18).
    """
    llm = Llm(model, effort, timeout, attempts, retry_delay)

    async def generate(request: GenerationRequest, count: int) -> list[Draft]:
        output = await _usable(llm.ask(agent, generation_prompt(request, count), deps=None))
        return output.questions

    return generate


def make_solver(
    model: Model | str,
    *,
    effort: AnthropicEffort,
    timeout: float,
    attempts: int,
    retry_delay: float,
) -> Solver:
    """A solver that asks `model` as `make_grader` does (V18). Each question is a call of its
    own, with nothing of the call that drafted it (V3).
    """
    llm = Llm(model, effort, timeout, attempts, retry_delay)

    async def solve(prompt: str, options: Sequence[str]) -> int:
        request = solver_prompt(prompt, options)
        output = await _usable(llm.ask(_solver, request, deps=None))
        return output.option

    return solve


def generation_prompt(request: GenerationRequest, count: int) -> str:
    """The request to write `count` questions (V2): from the increment's Topics, their titles
    and summaries, or with no Topics from the skill and the level alone; the level's
    description when there is one; and the prompts already in the bank, which are not to be
    repeated.
    """
    lines = [
        f"Write {count} question{'s' if count != 1 else ''} for this skill increment.",
        "",
        f"Skill: {request.skill}",
        f"Level to reach: {request.level} ({request.level_name})",
    ]
    if request.level_description:
        lines.append(f"What a developer at this level can do: {request.level_description}")
    lines.append("")
    if request.topics:
        lines.append("Topics that lead to this level; write the questions from them:")
        lines += [
            f"- {topic.title}: {topic.summary}" if topic.summary else f"- {topic.title}"
            for topic in request.topics
        ]
    else:
        lines.append(
            "No topics are curated for this increment: write the questions from the skill and"
            " the level alone."
        )
    if request.banked_prompts:
        lines += ["", "Questions already in the bank; don't repeat or rephrase them:"]
        lines += [f"- {prompt}" for prompt in request.banked_prompts]
    return "\n".join(lines)


def solver_prompt(prompt: str, options: Sequence[str]) -> str:
    """The request to answer one multiple-choice question (V3): its prompt and the texts of
    its options, numbered by their index.
    """
    numbered = "\n".join(f"{index}: {text}" for index, text in enumerate(options))
    return f"Question:\n{prompt}\n\nOptions:\n{numbered}"


async def _usable[Output](asked: Awaitable[Output]) -> Output:
    """The output of one call (`Llm.ask`). Output that fails the declared schema twice (V2) is
    no more to go on than no response: it raises `LlmUnavailableError` too.
    """
    try:
        return await asked
    except UnexpectedModelBehavior as error:
        msg = f"The output was unusable twice: {error}"
        raise LlmUnavailableError(msg) from error
