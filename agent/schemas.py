from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from fem.materials import Case, Input
from fem.studies import Refinement, Sweep

Id = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class Message(Input):
    conversation: Id
    request: Id
    text: str = Field(min_length=1, max_length=600)
    case: Case
    run: Id | None = None
    provider: Literal["api"] = "api"
    profile: Id | Literal["default"] | None = None
    stage: Literal["geometry", "material", "grid", "support", "load", "view", "checks",
                   "studies", "history"] = "geometry"
    grid: Annotated[str, StringConstraints(pattern=r"^(import|(run:)?[a-f0-9]{32})$")] | None = None
    field: Literal["mises", "sigma_xx", "sigma_yy", "tau_xy", "u", "shape"] | None = None

    @field_validator("text")
    @classmethod
    def check_text(cls, value):
        if "sk-" in value.lower() or "API_KEY" in value.upper():
            raise ValueError("Не вставляйте ключи API в чат. Сообщение не сохранено.")
        return value


class Reply(Input):
    tool: Literal["reply"] = "reply"
    text: str = Field(min_length=1, max_length=16000)


class Action(Input):
    tool: Literal["preview_case", "solve_case", "build_quality_mesh", "inspect_mesh", "restore_mesh", "get_current_model", "get_result",
                  "get_history", "compare_results", "help"]
    case: Case
    compare: bool = False
    parameter: str | None = None
    template: bool = False
    version: int | None = None


class Experiment(Input):
    tool: Literal["run_sweep", "check_convergence"]
    plan: Sweep | Refinement


class Clarify(ValueError):
    """The request cannot be interpreted without more user input."""
