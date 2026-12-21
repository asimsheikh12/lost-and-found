from typing import Annotated

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints

# One account per email in any letter case, so emails are compared lowercased everywhere.
Email = Annotated[EmailStr, AfterValidator(str.lower)]
NewPassword = Annotated[str, Field(min_length=12, max_length=200)]


class StaffLogin(BaseModel):
    # Their email, or a plain name on older accounts. Stored lowercased, and phones capitalise.
    username: Annotated[
        str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=254)
    ]
    password: str = Field(min_length=1, max_length=200)


class StaffMe(BaseModel):
    username: str
    role: str
    # Both None for a supervisor, who covers every counter of every operator.
    operator_name: str | None
    counter_name: str | None
    must_change_password: bool  # nothing else opens until they do


class StaffNewPassword(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: NewPassword


class StaffForgotPassword(BaseModel):
    email: Email


class StaffResetPassword(BaseModel):
    token: str = Field(min_length=1, max_length=100)  # from the emailed link
    new_password: NewPassword


class PassengerCodeRequest(BaseModel):
    email: Email


class PassengerVerify(BaseModel):
    email: Email
    code: str = Field(pattern=r"^\d{6}$")


class PassengerMe(BaseModel):
    email: str
