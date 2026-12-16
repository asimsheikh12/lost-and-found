from pydantic import BaseModel, Field


class StaffLogin(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class StaffMe(BaseModel):
    username: str
    role: str
    operator_name: str
    counter_name: str | None  # None for supervisors, who cover every counter of their operator
