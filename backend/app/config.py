"""All credentials are operator-supplied. No live execution configuration exists."""

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", hide_input_in_errors=True
    )
    database_url: str = "sqlite:///./pivot.sqlite"
    redis_url: str = ""
    operator_name: str = "Trader"
    password_hash: SecretStr | None = None
    secure_cookie: bool = False
    enable_scheduler: bool = True
    fyers_client_id: str = ""
    fyers_redirect_uri: str = ""
    fyers_secret: SecretStr | None = None
    fyers_access_token: SecretStr | None = None
    telegram_token: SecretStr | None = None
    telegram_chat_id: str = ""
    telegram_session: SecretStr | None = None
    session_key: SecretStr | None = None
    ai_key: SecretStr | None = None
    ai_model: str = ""

    @model_validator(mode="after")
    def external_access_requires_login(self):
        if self.password_hash and not self.password_hash.get_secret_value().startswith(
            "$argon2id$"
        ):
            raise ValueError("Expected an Argon2id password hash")
        if (
            self.fyers_access_token
            or self.fyers_secret
            or self.telegram_token
            or self.telegram_session
            or self.ai_key
        ) and not self.password_hash:
            raise ValueError(
                "Configure PASSWORD_HASH before adding provider credentials"
            )
        return self
