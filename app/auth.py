"""JWT-autentisering mot Supabase.

Frontend loggar in via Supabase Auth och får en access-token (JWT). Den
skickas med varje skyddat anrop i headern `Authorization: Bearer <token>`.

Här verifierar vi signaturen lokalt med Supabase JWT-secret (HS256) och
plockar ut användarens id (claim `sub`). Lokalt = inget extra nätverksanrop
per request, och vi lär oss hur JWT-verifiering faktiskt fungerar.

Teser kommer vara användarägda, så tes-endpoints ska bero på
`get_current_user_id`. Publik bolagsdata (companies, ask, metrics) är
fortsatt öppen och rör inte den här modulen.
"""
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

# auto_error=False: vi hanterar avsaknad av header själva för ett tydligt
# svenskt felmeddelande i stället för FastAPIs default.
_bearer = HTTPBearer(auto_error=False)


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """FastAPI-dependency: verifierar Supabase-JWT:n och returnerar user_id.

    Kastar 401 om token saknas, är ogiltig, har fel signatur eller har gått ut.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Saknar Authorization-header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.supabase_jwt_secret,
            algorithms=["HS256"],
            audience="authenticated",  # Supabase sätter aud="authenticated"
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ogiltig eller utgången token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token saknar användar-id",
        )
    return user_id


def get_optional_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str | None:
    """Som `get_current_user_id`, men None i stället för 401 utan giltig token.

    För öppna endpoints som bara vill känna igen en inloggad användare.
    """
    try:
        return get_current_user_id(credentials)
    except HTTPException:
        return None
