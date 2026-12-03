from fastapi import APIRouter, File, UploadFile, status
from fastapi.responses import Response

from app.core.config import get_settings
from app.core.dependencies import CurrentUser, DbSession
from app.core.rate_limit import upload_limit
from app.routes.responses import BAD_REQUEST, NOT_FOUND, UNAUTHORIZED
from app.schemas.user import DeactivateAccountRequest, UserRead, UserUpdate
from app.services import user_service

router = APIRouter(prefix="/users", tags=["Users"])


async def _read_upload(file: UploadFile) -> bytes:
    limit = get_settings().media_max_upload_bytes

    return await file.read(limit + 1)


@router.patch(
    "/me",
    response_model=UserRead,
    summary="Update my profile",
    description=(
        "Change your name, or your password by sending `current_password` "
        "and `new_password`. Changing the password signs every device out."
    ),
    responses={**BAD_REQUEST, **UNAUTHORIZED},
)
def update_me(data: UserUpdate, user: CurrentUser, db: DbSession):
    return user_service.update_profile(db, user, data)


@router.put(
    "/me/avatar",
    response_model=UserRead,
    summary="Upload my profile image",
    description=(
        "JPEG, PNG or WebP up to the configured size limit. The image is "
        "uploaded to Cloudinary by the server; the previous image is removed."
    ),
    dependencies=[upload_limit],
    responses={**BAD_REQUEST, **UNAUTHORIZED, 503: {"description": "Image storage is not configured"}},
)
async def upload_avatar(
    user: CurrentUser,
    db: DbSession,
    file: UploadFile = File(description="The image to upload"),
):
    return user_service.set_avatar(
        db,
        user,
        await _read_upload(file),
        file.content_type,
    )


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Deactivate my account",
    description=(
        "Requires your password. The account is deactivated and its sessions "
        "are revoked; orders, tickets and payment history are kept."
    ),
    responses={**UNAUTHORIZED},
)
def deactivate_me(
    data: DeactivateAccountRequest,
    user: CurrentUser,
    db: DbSession,
):
    user_service.deactivate_account(db, user, data.password)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
