from typing import Annotated

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints

# One account per email in any letter case, so emails are compared lowercased everywhere.
Email = Annotated[EmailStr, AfterValidator(str.lower)]


class StaffLogin(BaseModel):
    # A supervisor's is their email. Stored lowercased, and phones like to capitalise.
    username: Annotated[
        str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=100)
    ]
    password: str = Field(min_length=1, max_length=200)


class StaffMe(BaseModel):
    username: str
    role: str
    # Both None for a supervisor, who covers every counter of every operator.
    operator_name: str | None
    counter_name: str | None


class PassengerCodeRequest(BaseModel):
    email: Email


class PassengerVerify(BaseModel):
    email: Email
    code: str = Field(pattern=r"^\d{6}$")


class PassengerMe(BaseModel):
    email: str
