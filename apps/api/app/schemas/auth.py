from typing import Annotated

from pydantic import AfterValidator, BaseModel, EmailStr, Field

# One account per email in any letter case, so emails are compared lowercased everywhere.
Email = Annotated[EmailStr, AfterValidator(str.lower)]


class StaffLogin(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class StaffMe(BaseModel):
    username: str
    role: str
    operator_name: str
    counter_name: str | None  # None for supervisors, who cover every counter of their operator


class PassengerCodeRequest(BaseModel):
    email: Email


class PassengerVerify(BaseModel):
    email: Email
    code: str = Field(pattern=r"^\d{6}$")


class PassengerMe(BaseModel):
    email: str
