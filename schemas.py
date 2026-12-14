"""Request bodies (Pydantic models)."""
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2)
    email: EmailStr
    phone: str = Field(min_length=7)
    address: str | None = None
    password: str = Field(min_length=6)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TxIn(BaseModel):
    type: str = Field(pattern="^(deposit|withdraw)$")
    amount: float = Field(gt=0)


class ConfirmIn(BaseModel):
    approve: bool


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = None


class CommentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=2, max_length=500)
