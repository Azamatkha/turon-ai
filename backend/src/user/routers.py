from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.audit.actions import AuditAction
from src.audit.usecases import AuditRecorder, get_audit_recorder
from src.core.database.session import get_session
from src.core.limiter.depends import RateLimiter
from src.core.schemas import SuccessResponse
from src.user.auth.dependencies import (
    get_current_user,
    get_current_user_allow_unverified,
    get_user_id_from_token,
)
from src.user.auth.permissions.checker import require_permission
from src.user.auth.permissions.enum import Permission
from src.user.auth.routers import router as auth_router
from src.user.auth.schemas import UserNewPassword
from src.user.dependencies import get_user_service
from src.user.models import User
from src.user.schemas import (
    AdminCreateUserModel,
    AdminUpdateUserModel,
    DirectoryEntryModel,
    DirectoryStaffModel,
    DirectoryUnitModel,
    UpdateContactsModel,
    UpdateOwnProfileModel,
    UserAdminListItem,
    UserPlaceModel,
    UserProfileViewModel,
    UserSummaryViewModel,
    VerificationEmploymentModel,
    VerificationIdentityModel,
)
from src.user.services import UserService
from src.user.usecases.admin_create_user import (
    AdminCreateUserUseCase,
    get_admin_create_user_use_case,
)
from src.user.usecases.admin_delete_user import (
    AdminDeleteUserUseCase,
    get_admin_delete_user_use_case,
)
from src.user.usecases.admin_update_user import (
    AdminUpdateUserUseCase,
    get_admin_update_user_use_case,
)
from src.user.usecases.directory import DirectoryUseCase, get_directory_use_case
from src.user.usecases.list_users import ListUsersUseCase, get_list_users_use_case
from src.user.usecases.staff_directory import (
    StaffDirectoryUseCase,
    get_staff_directory_use_case,
)
from src.user.usecases.update_contacts import (
    UpdateOwnContactsUseCase,
    get_update_own_contacts_use_case,
)
from src.user.usecases.update_own_profile import (
    UpdateOwnProfileUseCase,
    get_update_own_profile_use_case,
)
from src.user.usecases.update_password import (
    UpdateUserPasswordUseCase,
    get_update_user_password_use_case,
)
from src.user.usecases.user_places import (
    UserPlacesUseCase,
    get_user_places_use_case,
)
from src.user.usecases.verification import (
    SaveEmploymentUseCase,
    SaveIdentityUseCase,
    get_save_employment_use_case,
    get_save_identity_use_case,
)

router = APIRouter()

router.include_router(auth_router, prefix="/auth")


@router.get(
    "/me",
    response_model=UserProfileViewModel,
)
async def get_user_profile(
    current_user: Annotated[User, Depends(get_current_user_allow_unverified)],
) -> UserProfileViewModel:
    """
    Returns the current user's information.

    Tasdiqlanmagan userga ham ochiq — web/mobil `is_verified` ni shu yerdan bilib oladi.
    """
    return UserProfileViewModel.model_validate(current_user)


# DIQQAT: bu marshrut `PATCH /{user_id}` DAN OLDIN turishi shart.
# FastAPI marshrutlarni yozilish tartibida tekshiradi; agar `/{user_id}`
# oldinroq bo'lsa, "me" satri UUID sifatida o'qilmoqchi bo'lib 422 qaytarardi.
@router.patch(
    "/me",
    response_model=UserProfileViewModel,
    dependencies=[
        Depends(RateLimiter(times=10, minutes=60, identifier=get_user_id_from_token))
    ],
)
async def update_own_profile(
    user_form_data: UpdateOwnProfileModel,
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[
        UpdateOwnProfileUseCase, Depends(get_update_own_profile_use_case)
    ],
) -> UserProfileViewModel:
    """
    Foydalanuvchi o'z ismini va loginini o'zgartiradi.

    `user_id` tanadan emas, TOKENDAN olinadi — shuning uchun bu endpoint orqali
    boshqa foydalanuvchining profiliga tegib bo'lmaydi.
    """
    return await use_case.execute(user_id=current_user.id, data=user_form_data)


# DIQQAT: bu ham `PATCH /{user_id}` DAN OLDIN turishi shart (yuqoridagi izohga qarang).
@router.patch(
    "/me/contacts",
    response_model=UserProfileViewModel,
    dependencies=[
        Depends(RateLimiter(times=20, minutes=60, identifier=get_user_id_from_token))
    ],
)
async def update_own_contacts(
    form_data: UpdateContactsModel,
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[
        UpdateOwnContactsUseCase, Depends(get_update_own_contacts_use_case)
    ],
) -> UserProfileViewModel:
    """
    Foydalanuvchi o'z telefon va IP (ichki) raqamini kiritadi yoki o'zgartiradi.

    Ikkalasi ham ixtiyoriy: yuborilmagan maydon o'zgarmaydi, bo'sh satr ("")
    raqamni o'chiradi. phone_number — +998 va 9 ta raqam (bo'shliq/defis
    bilan yozsa ham bo'ladi); ip_number — 1-4 xonali son.
    """
    return await use_case.execute(user_id=current_user.id, data=form_data)


# Verifikatsiya endpointlari `get_current_user` bilan (require_permission EMAS):
# ularni aynan tasdiqlanmagan user chaqiradi.
@router.post(
    "/me/verification/identity",
    response_model=UserProfileViewModel,
    dependencies=[
        Depends(RateLimiter(times=10, minutes=60, identifier=get_user_id_from_token))
    ],
)
async def save_verification_identity(
    form_data: VerificationIdentityModel,
    current_user: Annotated[User, Depends(get_current_user_allow_unverified)],
    use_case: Annotated[SaveIdentityUseCase, Depends(get_save_identity_use_case)],
) -> UserProfileViewModel:
    """
    Mobil: Face-ID tasdiqlagan shaxs ma'lumotlarini saqlash (1-save).
    """
    return await use_case.execute(user_id=current_user.id, data=form_data)


@router.post(
    "/me/verification/employment",
    response_model=UserProfileViewModel,
    dependencies=[
        Depends(RateLimiter(times=10, minutes=60, identifier=get_user_id_from_token))
    ],
)
async def save_verification_employment(
    form_data: VerificationEmploymentModel,
    current_user: Annotated[User, Depends(get_current_user_allow_unverified)],
    use_case: Annotated[SaveEmploymentUseCase, Depends(get_save_employment_use_case)],
) -> UserProfileViewModel:
    """
    Mobil: xodimlar bazasidan kelgan lavozim/bo'lim/filialni saqlash (2-save).
    Muvaffaqiyatli bo'lsa user `is_verified=true` bo'ladi.
    """
    return await use_case.execute(user_id=current_user.id, data=form_data)


# --- Xodimlar ma'lumotnomasi (IP raqam qidiruvi) ---------------------------
# DIQQAT: `GET /{user_id}` DAN OLDIN turishi shart — aks holda "directory"
# satri UUID sifatida o'qilib 422 qaytarardi.
@router.get(
    "/directory/departments",
    response_model=list[str],
    dependencies=[
        Depends(RateLimiter(times=120, minutes=1, identifier=get_user_id_from_token))
    ],
)
async def directory_departments(
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[DirectoryUseCase, Depends(get_directory_use_case)],
    session: AsyncSession = Depends(get_session),
) -> list[str]:
    """
    Ma'lumotnomadagi bo'limlar ro'yxati (alifbo tartibida) — birinchi qadam:
    foydalanuvchi shundan bo'limni tanlaydi.
    """
    return await use_case.departments(session)


@router.get(
    "/directory/structure",
    response_model=list[DirectoryUnitModel],
    dependencies=[
        Depends(RateLimiter(times=120, minutes=1, identifier=get_user_id_from_token))
    ],
)
async def directory_structure(
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[StaffDirectoryUseCase, Depends(get_staff_directory_use_case)],
) -> list[DirectoryUnitModel]:
    """Tarkibiy tuzilma: xodimi bor bo'limlar (tekis ro'yxat, EDO tartibida)."""
    return await use_case.units()


@router.get(
    "/directory/staff",
    response_model=list[DirectoryStaffModel],
    dependencies=[
        Depends(RateLimiter(times=120, minutes=1, identifier=get_user_id_from_token))
    ],
)
async def directory_staff(
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[StaffDirectoryUseCase, Depends(get_staff_directory_use_case)],
    unit: str | None = None,
    q: str | None = None,
) -> list[DirectoryStaffModel]:
    """
    Bo'lim xodimlari (`unit`) yoki ism/lavozim/IP bo'yicha qidiruv (`q`, kamida
    2 belgi; `unit` bilan birga — shu bo'lim va quyi bo'limlari ichida).
    """
    return await use_case.staff(unit=unit, q=q)


@router.get(
    "/directory",
    response_model=list[DirectoryEntryModel],
    dependencies=[
        Depends(RateLimiter(times=120, minutes=1, identifier=get_user_id_from_token))
    ],
)
async def directory_search(
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[DirectoryUseCase, Depends(get_directory_use_case)],
    session: AsyncSession = Depends(get_session),
    department: str | None = None,
    q: str | None = None,
) -> list[DirectoryEntryModel]:
    """
    Tanlangan bo'lim xodimlari va/yoki ism/familiya/IP raqam bo'yicha qidiruv.
    Har qatorda faqat: F.I.Sh., lavozim, bo'lim, ichki IP raqam.
    `department` yoki kamida 2 belgili `q` shart (aks holda 400).
    """
    return await use_case.search(session, department=department, q=q)


# Bu ham `GET /{user_id}` dan OLDIN turishi shart
@router.get("/structure", response_model=list[UserPlaceModel])
async def user_places(
    current_user: Annotated[User, Depends(require_permission(Permission.VIEW_USERS))],
    use_case: Annotated[UserPlacesUseCase, Depends(get_user_places_use_case)],
    session: AsyncSession = Depends(get_session),
) -> list[UserPlaceModel]:
    """
    Foydalanuvchilarning tarkibiy tuzilmadagi departamenti va lavozimi (ism-familiya
    bo'yicha). Tuzilmada aniq topilmaganlar qaytmaydi. Faqat VIEW_USERS huquqi bilan.
    """
    return await use_case.execute(session)


@router.get("/{user_id}", response_model=UserSummaryViewModel)
async def get_user_info_by_id(
    user_id: UUID,
    # Permission check: this dependency ensures the caller has the VIEW_USERS permission.
    # In most real-world cases you'll also want a domain-specific checker - for example,
    # verifying that the requested user belongs to the same company/group as the requester.
    # Implement such logic as a separate dependency (custom checker) and compose it here.
    current_user: Annotated[User, Depends(require_permission(Permission.VIEW_USERS))],
    user_service: Annotated[UserService, Depends(get_user_service)],
    session: AsyncSession = Depends(get_session),
) -> UserSummaryViewModel:
    user = await user_service.get_single_or_404(session, id=user_id)
    return UserSummaryViewModel.model_validate(user)


@router.patch(
    "/me/password",
    response_model=SuccessResponse,
    dependencies=[
        Depends(RateLimiter(times=5, minutes=60, identifier=get_user_id_from_token))
    ],
)
async def update_user_password(
    user_form_data: UserNewPassword,
    current_user: Annotated[User, Depends(get_current_user)],
    use_case: Annotated[
        UpdateUserPasswordUseCase, Depends(get_update_user_password_use_case)
    ],
) -> SuccessResponse:
    """
    Updates the user password.
    """
    return await use_case.execute(data=user_form_data, user_id=current_user.id)

@router.get("", response_model=list[UserAdminListItem])
async def list_users(
    current_user: Annotated[User, Depends(require_permission(Permission.VIEW_USERS))],
    use_case: Annotated[ListUsersUseCase, Depends(get_list_users_use_case)],
    session: AsyncSession = Depends(get_session),
    search: str | None = None,
    department: str | None = None,
) -> list[UserAdminListItem]:
    """
    Foydalanuvchilar ro'yxati (qidiruv + bo'lim filtri). Faqat VIEW_USERS huquqi bilan.
    """
    return await use_case.execute(session, search=search, department=department)


@router.post("", status_code=201, response_model=UserAdminListItem)
async def create_user(
    current_user: Annotated[User, Depends(require_permission(Permission.CREATE_USER))],
    user_form_data: AdminCreateUserModel,
    use_case: Annotated[AdminCreateUserUseCase, Depends(get_admin_create_user_use_case)],
    audit: Annotated[AuditRecorder, Depends(get_audit_recorder)],
) -> UserAdminListItem:
    """
    Admin tomonidan yangi foydalanuvchi yaratish.
    """
    result = await use_case.execute(data=user_form_data)
    await audit.log(
        current_user, AuditAction.USER_CREATE, "user", result.id, result.username,
        details={"role": result.role, "department": result.department},
    )
    return result

@router.patch("/{user_id}", response_model=UserAdminListItem)
async def update_user_admin(
    user_id: UUID,
    current_user: Annotated[User, Depends(require_permission(Permission.EDIT_USER))],
    user_form_data: AdminUpdateUserModel,
    use_case: Annotated[AdminUpdateUserUseCase, Depends(get_admin_update_user_use_case)],
    audit: Annotated[AuditRecorder, Depends(get_audit_recorder)],
) -> UserAdminListItem:
    """
    Admin tomonidan foydalanuvchi ma'lumotlari yoki rolini yangilash.
    """
    result = await use_case.execute(user_id=user_id, data=user_form_data)
    # Faqat yuborilgan maydonlar; parol qiymati audit'da "***" bo'lib qoladi
    await audit.log(
        current_user, AuditAction.USER_UPDATE, "user", user_id, result.username,
        details=user_form_data.model_dump(exclude_unset=True),
    )
    return result


@router.delete("/{user_id}", response_model=SuccessResponse)
async def delete_user_admin(
    user_id: UUID,
    current_user: Annotated[User, Depends(require_permission(Permission.DELETE_USER))],
    use_case: Annotated[AdminDeleteUserUseCase, Depends(get_admin_delete_user_use_case)],
    audit: Annotated[AuditRecorder, Depends(get_audit_recorder)],
) -> SuccessResponse:
    """
    Foydalanuvchini (yumshoq) o'chirish.
    """
    result = await use_case.execute(user_id=user_id)
    await audit.log(current_user, AuditAction.USER_DELETE, "user", user_id)
    return result