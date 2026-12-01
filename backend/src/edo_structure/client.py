"""EDO saytidan o'qiydigan mijoz (login -> daraxt -> logout).

XAVFSIZLIK:
* Login/parol faqat `.env` dan (EDO_LOGIN, EDO_PASSWORD).
* Cookie faqat xotirada (httpx mijozida), faylga yozilmaydi.
* Logga so'rov tanasi, cookie, token va javob matni YOZILMAYDI.
* Login so'rovi QAYTA URINILMAYDI — akkaunt bloklanib qolmasin.
* Daraxt uchun faqat GET; so'rovlar ketma-ket, orasida 0.5-1 s pauza.
"""

import asyncio
from collections.abc import Awaitable, Callable
import random
from urllib.parse import quote, urljoin, urlsplit

import httpx

from loggers import get_logger
from src.edo_structure.parser import (
    ParsedFragment,
    csrf_token,
    is_login_page,
    parse_fragment,
    parse_root,
)
from src.main.config import EdoSyncConfig

logger = get_logger(__name__)

LOGIN_PATH = "/login"
COMPOSE_PATH = "/fe/new/compose"
LOGOUT_PATH = "/logout"
MAX_ATTEMPTS = 3
MAX_REDIRECTS = 3


class EdoError(Exception):
    """EDO bilan ishlashda xato. Matni adminga ko'rsatiladi — sirsiz yoziladi."""


class EdoAuthError(EdoError):
    """EDO login/parolni qabul qilmadi. Qayta urinilmaydi."""


class _SessionExpired(Exception):
    pass


class EdoClient:
    def __init__(
        self,
        settings: EdoSyncConfig,
        http: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._http = http
        self._sleep = sleep
        self._relogin_used = False
        self._login_sent = False
        self._authenticated = False
        self._csrf: str | None = None

    def _url(self, path: str) -> str:
        return self._settings.EDO_BASE_URL.rstrip("/") + path

    @staticmethod
    def _is_login_url(location: str) -> bool:
        return urlsplit(location).path.rstrip("/") == LOGIN_PATH

    async def _pause(self) -> None:
        await self._sleep(random.uniform(0.5, 1.0))

    async def _get(self, url: str, ajax: bool = False) -> httpx.Response:
        """Pauza + timeout + 3 martagacha urinish (faqat GET)."""
        headers: dict[str, str] = {}
        if ajax:
            headers = {
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/html;q=0.9",
                "Referer": self._url(COMPOSE_PATH),
            }
        path = urlsplit(url).path
        reason = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            await self._pause()
            try:
                resp = await self._http.get(url, headers=headers)
                if resp.status_code < 500 and resp.status_code != 429:
                    return resp
                reason = f"HTTP {resp.status_code}"
            except httpx.HTTPError as exc:
                reason = type(exc).__name__
            logger.warning("[EDO] %s: %s (%d/%d)", path, reason, attempt, MAX_ATTEMPTS)
            if attempt < MAX_ATTEMPTS:
                await self._sleep(2.0 * attempt)
        raise EdoError(f"EDO javob bermadi: {path} ({reason})")

    async def login(self) -> None:
        page = await self._get(self._url(LOGIN_PATH))
        token = csrf_token(page.text)
        if page.status_code != 200 or not token:
            raise EdoError("EDO login sahifasi o'qilmadi (CSRF token topilmadi)")
        await self._pause()
        self._login_sent = True
        try:
            resp = await self._http.post(
                self._url(LOGIN_PATH),
                data={
                    "_token": token,
                    "username": self._settings.EDO_LOGIN,
                    "password": self._settings.EDO_PASSWORD.get_secret_value(),
                },
                headers={"Referer": self._url(LOGIN_PATH)},
            )
        except httpx.HTTPError as exc:
            # `from None`: so'rov obyekti (parol bilan) traceback'ka tushmasin
            raise EdoError(f"EDO'ga kirib bo'lmadi: {type(exc).__name__}") from None
        if resp.is_redirect:
            if self._is_login_url(resp.headers.get("location", "")):
                raise EdoAuthError("EDO login yoki parolni qabul qilmadi")
            return
        if resp.status_code in (401, 403, 422) or (
            resp.status_code == 200 and is_login_page(resp.text)
        ):
            raise EdoAuthError("EDO login yoki parolni qabul qilmadi")
        if resp.status_code != 200:
            raise EdoError(f"EDO login kutilmagan javob berdi: HTTP {resp.status_code}")

    async def _fetch(self, url: str, ajax: bool) -> httpx.Response:
        """Bitta sahifa; sessiya tugagan bo'lsa _SessionExpired."""
        base_host = urlsplit(self._settings.EDO_BASE_URL).netloc
        for _ in range(MAX_REDIRECTS + 1):
            resp = await self._get(url, ajax=ajax)
            if resp.status_code in (401, 419):
                raise _SessionExpired
            if resp.is_redirect:
                location = urljoin(url, resp.headers.get("location", ""))
                if self._is_login_url(location):
                    raise _SessionExpired
                # Boshqa hostga ergashmaymiz
                if urlsplit(location).netloc != base_host:
                    raise EdoError("EDO boshqa saytga yo'naltirdi — to'xtatildi")
                url = location
                continue
            if resp.status_code != 200:
                raise EdoError(
                    f"EDO kutilmagan javob berdi: {urlsplit(url).path} — "
                    f"HTTP {resp.status_code}"
                )
            is_json = "json" in resp.headers.get("content-type", "")
            if not is_json and is_login_page(resp.text):
                raise _SessionExpired
            return resp
        raise EdoError("EDO juda ko'p yo'naltirdi")

    async def _fetch_logged_in(self, url: str, ajax: bool = False) -> httpx.Response:
        """Sessiya tugasa BUTUN SINXDA bir marta qayta kiradi, keyin to'xtaydi."""
        while True:
            try:
                resp = await self._fetch(url, ajax)
                self._authenticated = True
                return resp
            except _SessionExpired:
                # Login'dan keyin biror sahifa ham ochilmagan — bu sessiya
                # uzilishi emas, parol rad etilgani: ikkinchi marta yubormaymiz
                if not self._authenticated:
                    raise EdoAuthError("EDO login yoki parolni qabul qilmadi") from None
                if self._relogin_used:
                    raise EdoError("EDO sessiyasi qayta uzildi — to'xtatildi") from None
                self._relogin_used = True
                logger.warning("[EDO] Sessiya tugadi — bir marta qayta kirilmoqda")
                await self.login()

    async def roots(self) -> ParsedFragment:
        resp = await self._fetch_logged_in(self._url(COMPOSE_PATH))
        self._csrf = csrf_token(resp.text)
        return parse_root(resp.text)

    async def children(self, edo_id: str) -> ParsedFragment:
        path = self._settings.EDO_TREE_NODE_PATH.replace("{id}", quote(edo_id, safe=""))
        resp = await self._fetch_logged_in(self._url(path), ajax=True)
        try:
            html = resp.json().get("html")
        except (ValueError, AttributeError):
            html = None
        if not isinstance(html, str):
            raise EdoError(f"EDO tugun javobi kutilgan ko'rinishda emas (tugun {edo_id})")
        return parse_fragment(html)

    async def logout(self) -> None:
        """Har doim chaqiriladi; xatosi sinx xatosini yashirmasin — faqat log."""
        if not self._login_sent:
            return
        try:
            resp = await self._http.get(self._url(LOGOUT_PATH))
            # Laravel'da logout ba'zan faqat POST bo'ladi
            if resp.status_code in (404, 405) and self._csrf:
                resp = await self._http.post(
                    self._url(LOGOUT_PATH), data={"_token": self._csrf}
                )
            if resp.status_code >= 400:
                logger.warning("[EDO] Logout: HTTP %d", resp.status_code)
            else:
                logger.info("[EDO] Tizimdan chiqildi")
        except httpx.HTTPError as exc:
            logger.warning("[EDO] Logout bajarilmadi: %s", type(exc).__name__)
