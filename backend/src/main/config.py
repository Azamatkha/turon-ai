from functools import lru_cache
import json
import logging
import os
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

logger = logging.getLogger(__name__)


class BroadcastingConfig(BaseModel):
    EMAIL_SERVER: str
    EMAIL_PORT: int
    EMAIL_PASSWORD: str
    EMAIL_USER: str
    EMAIL_FROM: str
    EMAIL_FROM_NAME: str
    EMAIL_USE_TLS: bool
    EMAIL_STARTTLS: bool
    VALIDATE_CERTS: bool

    model_config = ConfigDict(extra="ignore")


class RedisConfig(BaseModel):
    REDIS_HOST: str
    REDIS_PORT: int
    REDIS_PASSWORD: str
    REDIS_DATABASE: str
    REDIS_CELERY_DATABASE: str = "1"

    model_config = ConfigDict(extra="ignore")

    @property
    def dsn(self) -> str:
        return (
            f"redis://:"
            f"{self.REDIS_PASSWORD}@"
            f"{self.REDIS_HOST}:"
            f"{self.REDIS_PORT}/"
            f"{self.REDIS_DATABASE}"
        )

    @property
    def celery_dsn(self) -> str:
        return (
            f"redis://:"
            f"{self.REDIS_PASSWORD}@"
            f"{self.REDIS_HOST}:"
            f"{self.REDIS_PORT}/"
            f"{self.REDIS_CELERY_DATABASE}"
        )


class RabbitMQConfig(BaseModel):
    RABBITMQ_HOST: str
    RABBITMQ_PORT: int
    RABBITMQ_USER: str
    RABBITMQ_PASSWORD: str

    model_config = ConfigDict(extra="ignore")

    @property
    def dsn(self) -> str:
        return (
            f"amqp://"
            f"{self.RABBITMQ_USER}:"
            f"{self.RABBITMQ_PASSWORD}@"
            f"{self.RABBITMQ_HOST}:"
            f"{self.RABBITMQ_PORT}//"
        )


class JWTConfig(BaseModel):
    JWT_USER_SECRET_KEY: str
    JWT_VERIFY_SECRET_KEY: str
    JWT_ADMIN_SECRET_KEY: str
    JWT_RESET_PASSWORD_SECRET_KEY: str

    ALGORITHM: str

    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(gt=0)
    REFRESH_TOKEN_EXPIRE_MINUTES: int = Field(gt=0)
    REFRESH_TOKEN_USED_TTL_SECONDS: int = Field(1_209_600, gt=0)
    VERIFICATION_TOKEN_EXPIRE_MINUTES: int = Field(gt=0)
    RESET_PASSWORD_TOKEN_EXPIRE_MINUTES: int = Field(gt=0)
    # Face-ID (register / tasdiqlanmagan login) tokeni — oddiy access tokendan
    # alohida va qisqa: GSI hujjati 7.1 namunasi va 6.2 dagi sertifikat
    # muddati bilan bir xil (20 daqiqa). `verificationId` ham shuncha yashaydi.
    FACE_ID_TOKEN_EXPIRE_MINUTES: int = Field(20, gt=0)
    # Bitta user GSI'ga shuncha soniyada 1 tadan ko'p verify so'rovi yubora
    # olmaydi (GSI hujjati 12, 16.3). Proxy GSI'ga yuborishdan OLDIN tekshiradi.
    FACE_ID_RATE_LIMIT_SECONDS: int = Field(15, gt=0)

    # GSI Face-ID natijasini imzolaydigan HMAC (HS256) kaliti — bankka USB'da
    # beriladi. Bo'sh bo'lsa `/auth/save` imzoni TEKSHIRMAYDI, faqat o'qiydi:
    # bu faqat test uchun, productionda kalit albatta qo'yilishi shart.
    GSI_HMAC_KEY: str = ""

    model_config = ConfigDict(extra="ignore")


class PostgresConfig(BaseModel):
    DB_ECHO: bool

    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int
    POSTGRES_DB: str

    model_config = ConfigDict(extra="ignore")

    @property
    def dsn_async(self) -> str:
        return (
            f"postgresql+asyncpg://"
            f"{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@"
            f"{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/"
            f"{self.POSTGRES_DB}"
        )

    @property
    def dsn_sync(self) -> str:
        return (
            f"postgresql://"
            f"{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@"
            f"{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/"
            f"{self.POSTGRES_DB}"
        )


class AdministrationConfig(BaseModel):
    SUPER_ADMIN_USERNAME: str
    SUPER_ADMIN_PASSWORD: str
    SUPER_ADMIN_EMAIL: str
    SUPER_ADMIN_PHONE: str

    model_config = ConfigDict(extra="ignore")


class AIConfig(BaseModel):
    # "ollama" — eski Ollama (/api/chat); "vllm" — OpenAI-mos server
    # (/v1/chat/completions, API-kalit bilan). 2026-12-02 dan GPU serveri vLLM.
    AI_PROVIDER: str = "ollama"
    # Zaxira provayder: asosiysi ishlamasa so'rov shunga o'tadi
    # (masalan AI_PROVIDER=vllm, AI_FALLBACK_PROVIDER=ollama). Bo'sh — zaxirasiz.
    # Embedding ham shu qoida bilan Ollama'ga (OLLAMA_BASE_URL) o'tadi.
    AI_FALLBACK_PROVIDER: str = ""
    # --- vLLM (OpenAI-mos API) ---
    # Manzil /v1 bilan tugaydi: http://<server>:8997/v1
    LLM_BASE_URL: str = ""
    # Kalit faqat .env da turadi — kodga, logga, git'ga yozilmaydi
    LLM_API_KEY: str = ""
    # /v1/models javobidagi nom (masalan "qwen3.5-122b")
    LLM_MODEL: str = ""
    # Model rasm o'qiy oladimi (vLLM buni API orqali aytmaydi)
    LLM_VISION: bool = False
    # Embedding serveri alohida portda: http://<server>:8996/v1.
    # Bo'sh bo'lsa — eski yo'l (OLLAMA_BASE_URL + /v1). Kalit bo'sh
    # bo'lsa LLM_API_KEY ishlatiladi.
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_API_KEY: str = ""
    OLLAMA_BASE_URL: str = ""
    OLLAMA_MODEL: str = "qwen3.5:latest"
    # Kontekst oynasi (token). Ollama'ning standarti atigi 2048 — RAG kontekst +
    # system prompt + suhbat tarixi shunga sig'may, oldingi qismi (system prompt!)
    # jimgina kesilib qolardi. Qwen kattaroq oynani bemalol ko'taradi.
    #
    # 8192 -> 16384: model GPU'da (RTX 5070, 12 GB) ishlaydi, ya'ni oynani
    # kengaytirish narxi faqat KV-kesh VRAM'i (~144 KB/token bu model uchun):
    #   model ~5 GB + bge-m3 ~1.2 GB + KV 16k ~2.4 GB = ~8.6 GB / 12 GB.
    # 8192 da prompt byudjeti shu qadar tor ediki, mahsulot konteksti va suhbat
    # tarixi muntazam KESILARDI — "shartlarni to'liq bermayapti" va "oldingi
    # mavzuni unutdi" muammolarining bir qismi aynan shundan edi
    # (byudjet hisobi: knowledge/usecases.py, AnswerQuestionUseCase).
    #
    # DIQQAT: 32768 ham sig'adi (~11 GB), lekin zaxira qolmaydi — Ollama
    # modelni qisman CPU'ga tushirib yuborishi mumkin (o'shanda javob keskin
    # sekinlashadi). Oshirishdan oldin `ollama ps` da 100% GPU ekanini
    # tekshiring.
    #
    # 16384 -> 32768: server RTX PRO 6000 Blackwell (96 GB) ga almashtirildi.
    # 27B model (~17 GB) + 32k KV-kesh + bge-m3 bemalol sig'adi, zaxira katta.
    # Yuqoridagi 12 GB hisobi endi tarix uchun qoldirilgan.
    # 2026-11-18: bu qiymat endi Ollama'ga YUBORILMAYDI (qara:
    # OllamaClient._resolve_num_ctx) — model serverdagi oyna bilan (amalda
    # 65536) ishlaydi. Qoldirilgan: .env da bor bo'lsa xato bermasin.
    OLLAMA_NUM_CTX: int = 32768
    # Moslashuvchan oyna (qara: OllamaClient._resolve_num_ctx). Ollama
    # serveridan boshqa mijozlar ham foydalanadi va bitta modelni bir vaqtda
    # faqat BITTA num_ctx bilan ushlab turadi: boshqa qiymat so'ralsa model
    # VRAM'dan chiqarilib qayta yuklanadi (122B uchun ~60 s, router timeout
    # bo'lib "ma'lumot yo'q" chiqardi — 2026-10-22 loglari). Shuning uchun
    # model allaqachon yuklangan bo'lsa, o'sha oynani ishlatamiz — faqat u
    # shu minimumdan kichik bo'lmasa. 16384: usecases.py dagi prompt byudjeti
    # aynan shu oyna uchun hisoblangan.
    # OLLAMA_NUM_CTX esa endi model YUKLANMAGAN holatdagi boshlang'ich qiymat.
    OLLAMA_MIN_NUM_CTX: int = 16384
    # False — so'rovga num_ctx UMUMAN yuborilmaydi: Ollama serverda qaysi
    # oyna sozlangan bo'lsa (OLLAMA_CONTEXT_LENGTH yoki Modelfile'dagi
    # PARAMETER num_ctx), o'sha ishlatiladi. Shunda turli mijozlar turli
    # qiymat yuborib, modelni qayta yuklatib yubormaydi.
    # SHART: serverdagi oyna OLLAMA_MIN_NUM_CTX dan kichik bo'lmasin — aks
    # holda Ollama promptning boshini (system prompt) jimgina kesadi. Kichik
    # bo'lsa logga ogohlantirish yoziladi.
    # True — num_ctx YUKLANGAN modelning oynasiga moslab yuboriladi (qara:
    # _resolve_num_ctx) — amalda bu ham "serverdagi qiymat", lekin model
    # qayta yuklanmaydi.
    # DIQQAT (2026-11-11): False'da yuborilmagan num_ctx o'rniga Ollama
    # serverning standart qiymatini qo'yadi; yuklangan model boshqa oyna bilan
    # tursa (boshqa mijoz yuborgan), model qayta yuklanib (~60 s) router
    # timeout bo'ldi. False faqat BARCHA mijozlar num_ctx yubormaganda xavfsiz.
    OLLAMA_SEND_NUM_CTX: bool = True
    # Javob TEKSHIRUVI: har javob foydalanuvchiga chiqishidan oldin model uni
    # "shu savolga javobmi, kontekstda yo'q fakt to'qilmaganmi" deb baholaydi;
    # rad etilsa qayta yozadi (qara: src/knowledge/verifier.py). Javob oqim
    # o'rniga tekshirilgach birdan chiqadi. Muammo bo'lsa .env da
    # ANSWER_VERIFY=false bilan o'chiriladi.
    ANSWER_VERIFY: bool = True
    # TOOL-CALLING: savol yo'nalishini kod emas, model o'zi tanlaydi —
    # qidiruv, katalog, kurs, xodim va kalkulyator asboblarini chaqiradi
    # (qara: src/knowledge/agent.py). Agent javob bera olmasa eski yo'l
    # ishlaydi. Sinov uchun .env da AGENT_TOOLS_ENABLED=true bilan yoqiladi.
    AGENT_TOOLS_ENABLED: bool = False
    # Model oxirgi so'rovdan keyin VRAM'da qancha turadi. Ollama standarti
    # atigi 5 daqiqa: 9 daqiqa jimlikdan keyin model tushirilib, keyingi
    # savolda 27B modelni qayta yuklash router timeout'idan (20 s) uzoq
    # davom etardi — router yiqilib, javob noto'g'ri yo'lga ketardi.
    # 96 GB VRAM'da modelni doim ushlab turishning hech qanday narxi yo'q.
    # 2026-11-24: endi Ollama'ga YUBORILMAYDI — model qancha turishini Ollama
    # serverining o'z sozlamasi belgilaydi (boshqa mijozlar bilan kelishmovchilik
    # bo'lmasin). Qoldirilgan: .env da bor bo'lsa xato bermasin.
    OLLAMA_KEEP_ALIVE: str = "24h"
    # Javob tagidagi "keyingi savol" takliflari (src/chat/usecases.py ->
    # SuggestFollowupsUseCase). Har javobga bitta qisqa LLM chaqiruvi qo'shadi;
    # GPU band bo'lsa o'chirib qo'yish mumkin.
    FOLLOWUP_SUGGESTIONS_ENABLED: bool = True
    # Tez-tez beriladigan savollar uchun javob keshi (src/chat/answer_cache.py).
    # Bilim bazasi o'zgarsa kesh o'zi eskiradi; TTL — qo'shimcha xavfsizlik.
    ANSWER_CACHE_ENABLED: bool = True
    ANSWER_CACHE_TTL_HOURS: int = 12

    # Embedding (matn -> vektor). Same Ollama server, different model.
    EMBEDDING_MODEL: str = "bge-m3:567m"
    # RAG: eng yaqin bo'lakning cosine balli shundan past bo'lsa, savol
    # bazaga aloqasiz deb hisoblanadi. Loglardagi "Qidiruv ballari"
    # qatoriga qarab sozlanadi: ko'tarilsa javob aniqroq, lekin "ma'lumot
    # topilmadi" ko'proq chiqadi.
    RAG_MIN_SCORE: float = 0.15
    EMBEDDING_DIM: int = 1024

    TIMEOUT_SECONDS: int
    MAX_RETRIES: int
    DEFAULT_TEMPERATURE: float
    DEFAULT_MAX_TOKENS: int

    model_config = ConfigDict(extra="ignore")

    @property
    def is_vllm(self) -> bool:
        return self.AI_PROVIDER.lower() in ("vllm", "openai")

    @property
    def chat_model(self) -> str:
        """Hozir ishlatilayotgan chat modeli nomi (provayderga qarab)."""
        return (self.LLM_MODEL or self.OLLAMA_MODEL) if self.is_vllm else self.OLLAMA_MODEL

    @property
    def embedding_url(self) -> str:
        """Embedding manzili /v1 bilan tugagan holda."""
        if self.EMBEDDING_BASE_URL:
            return self.EMBEDDING_BASE_URL.rstrip("/")
        return self.OLLAMA_BASE_URL.rstrip("/") + "/v1"

    @property
    def embedding_key(self) -> str:
        return self.EMBEDDING_API_KEY or self.LLM_API_KEY


class ScrapingConfig(BaseModel):
    # Bank tarmog'i tashqi HTTPS'ni to'g'ridan-to'g'ri bloklashi mumkin —
    # shu holatda korporativ proxy manzili shu yerga qo'yiladi:
    # PROXY_URL=http://<proxy-ip>:<port>
    # Bo'sh bo'lsa, scraper proxy'siz to'g'ridan-to'g'ri ulanadi.
    PROXY_URL: str = ""
    # Saytdan olingan hujjatlarni haftalik avtomatik qayta tekshirish
    # (src/knowledge/rescrape.py). O'chirilsa — faqat qo'lda ishga tushadi.
    RESCRAPE_ENABLED: bool = True
    # Rasmiy saytning Yangiliklar va E'lonlar bo'limlarini kuniga ikki marta
    # bilim bazasiga yuklash (src/knowledge/press_scraper.py). Bazada har
    # bo'limdan faqat OXIRGI shuncha maqola turadi, eskilari o'chiriladi.
    PRESS_ENABLED: bool = True
    PRESS_KEEP_LATEST: int = 10

    model_config = ConfigDict(extra="ignore")


class WebSearchConfig(BaseModel):
    """Bazada javob topilmasa — ruxsat etilgan saytlardan qidirish.

    Qidiruv o'z serverimizdagi SearXNG orqali (src/knowledge/web_search.py).
    Natija faqat ALLOWED_DOMAINS dagi saytlardan olinadi; bazaga avtomatik
    qo'shilmaydi — admin "Savollar tahlili"dan o'zi qo'shadi.
    """

    WEB_SEARCH_ENABLED: bool = False
    SEARXNG_URL: str = "http://searxng:8080"
    # Vergul bilan: "cbu.uz,lex.uz,turonbank.uz". Subdomenlar ham ruxsat.
    # Rasmiy manbalar + yangilik saytlari (2026-11-16: lex.uz'da faqat qonun
    # matni bor, islohot haqidagi yangiliklar uza.uz / kun.uz kabi saytlarda)
    WEB_SEARCH_ALLOWED_DOMAINS: str = (
        "cbu.uz,lex.uz,turonbank.uz,gov.uz,mf.uz,soliq.uz,"
        "uza.uz,president.uz,kun.uz,gazeta.uz,daryo.uz,uz.wikipedia.org"
    )
    # Ko'proq sahifa — to'liqroq javob (bitta sahifa ochilmasa ham qolganlari bor)
    WEB_SEARCH_MAX_RESULTS: int = 5
    WEB_SEARCH_TIMEOUT_SECONDS: float = 8.0
    # Bir sahifadan modelga beriladigan matn chegarasi (belgi)
    # 65k kontekstda 5 x 8000 belgi (~12k token) bemalol sig'adi
    WEB_SEARCH_PAGE_CHARS: int = 8000
    # Qaysi SearXNG dvigatellari ishlatiladi (vergul bilan, masalan
    # "mojeek,startpage"). Bo'sh — settings.yml dagi barcha yoqilganlar.
    # 2026-11-16: bing `site:` ni e'tiborsiz qoldirib begona sahifalar
    # qaytardi — yaxshi ishlaydiganlarni .env da tanlab qo'yish uchun.
    WEB_SEARCH_ENGINES: str = ""

    model_config = ConfigDict(extra="ignore")

    @property
    def allowed_domains(self) -> list[str]:
        return [
            d.strip().lower().lstrip(".")
            for d in self.WEB_SEARCH_ALLOWED_DOMAINS.split(",")
            if d.strip()
        ]


class EmployeeApiConfig(BaseModel):
    # Xodimlar bazasi (EDO): PINFL bo'yicha xodimni tekshiradi
    EMPLOYEE_API_URL: str = "https://edo.turonbank.uz/api/is-user"
    EMPLOYEE_API_TIMEOUT_SECONDS: float = 10.0

    model_config = ConfigDict(extra="ignore")


class EdoLoginConfig(BaseModel):
    """EDO login/parol tekshiruvi — Turon ID (SSO) orqali ochilgan akkauntlar
    mobil ilovaga yoki saytga EDO paroli bilan kirishi uchun.

    Turon ID bazasiga FAQAT O'QISH uchun ulanish. URL BO'SH bo'lsa, tekshiruv
    o'chiq: bunday userlar faqat SSO orqali kiradi.
    Masalan: postgresql+asyncpg://turon_id_ro:<parol>@<host>:5432/turon_id
    (docker ichidan host mashina — odatda 172.17.0.1 yoki host.docker.internal).
    Baza foydalanuvchisiga faqat SELECT ruxsati berilsin."""

    EDO_LOGIN_DB_URL: str = ""
    # Turon ID'dagi userlar jadvali: `username` va `password_hash` (bcrypt) ustunlari
    EDO_LOGIN_USERS_TABLE: str = Field("users", pattern=r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
    EDO_LOGIN_TIMEOUT_SECONDS: float = Field(10.0, gt=0)

    model_config = ConfigDict(extra="ignore")


class EdoSyncConfig(BaseModel):
    """EDO tarkibiy tuzilmasini olish (src/edo_structure). Sirlar faqat .env da.

    Bo'sh bo'lsa — sinx o'chiq (jadval ham, tugma ham ishlamaydi)."""

    EDO_BASE_URL: str = Field("https://edo.turonbank.uz", pattern=r"^https://[^/]+/?$")
    EDO_LOGIN: str = ""
    EDO_PASSWORD: SecretStr = SecretStr("")
    # Tugun ochilganda chaqiriladigan GET manzil (2026-12-01 da EDO'da ko'rildi).
    # EDO manzilni o'zgartirsa, .env orqali almashtiriladi.
    EDO_TREE_NODE_PATH: str = Field(
        "/departments/children/{id}", pattern=r"^/[^#]*\{id\}[^#]*$"
    )
    EDO_SYNC_TIMEOUT_SECONDS: float = Field(20.0, gt=0)

    model_config = ConfigDict(extra="ignore")

    @property
    def configured(self) -> bool:
        return bool(self.EDO_LOGIN and self.EDO_PASSWORD.get_secret_value())


class CertificateConfig(BaseModel):
    # mTLS proxy (Face-ID SDK) ishonadigan CA. Backend har register/login'da shu
    # CA bilan userga alohida, qisqa muddatli client p12 imzolaydi.
    # `.crt` ochiq; `.key` MAXFIY — faqat serverda turadi, repoga tushmaydi.
    CLIENT_CA_CERT_PATH: str = "certs/mobile-ca.crt"
    CLIENT_CA_KEY_PATH: str = "certs/mobile-ca.key"
    # Kalit shifrlanmagan bo'lsa bo'sh
    CLIENT_CA_KEY_PASSWORD: str = ""
    # GSI hujjati 6.2: client sertifikat 20 daqiqadan uzoq amal qilmasin
    CLIENT_CERT_TTL_MINUTES: int = Field(20, gt=0, le=20)

    model_config = ConfigDict(extra="ignore")


class QdrantConfig(BaseModel):
    QDRANT_HOST: str = "qdrant"
    QDRANT_PORT: int = 6333
    QDRANT_COLLECTION: str = "knowledge"

    model_config = ConfigDict(extra="ignore")


class TuronIdConfig(BaseModel):
    """Sign-in through Turon ID (the bank's SSO), for the web app.

    The browser brings a one-time code from the Turon ID portal; the backend
    exchanges it server-side with this platform's client secret.
    """

    TURON_ID_ENABLED: bool = False
    # Turon ID API as this backend reaches it (inside the bank network / docker).
    TURON_ID_API_URL: str = ""
    TURON_ID_CLIENT_ID: str = "chat"
    TURON_ID_CLIENT_SECRET: str = ""
    # Turon ID public key: inline PEM, literal "\n" escapes allowed.
    TURON_ID_JWT_PUBLIC_KEY: str = ""
    TURON_ID_JWT_ALGORITHM: Literal["RS256", "ES256"] = "RS256"
    TURON_ID_TIMEOUT_SECONDS: float = Field(10.0, gt=0)

    model_config = ConfigDict(extra="ignore")


class TelegramBotConfig(BaseModel):
    """Telegram yordam boti (aihelp) o'z ma'lumotlarini push qiladi.

    Bot `X-Bot-Key` headerida shu kalitni yuboradi. Bo'sh bo'lsa sync endpoint yopiq.
    """

    TELEGRAM_BOT_API_KEY: str = ""

    # Bot shu backendda ishlaydi (`python -m src.telegram_bot.bot`).
    # Token bo'sh bo'lsa bot konteyneri hech narsa qilmay kutib turadi.
    TELEGRAM_BOT_TOKEN: str = ""
    # Murojaatlar keladigan adminlarning Telegram ID lari: "111,222"
    TELEGRAM_BOT_ADMIN_IDS: str = ""
    # Server Telegram'ga faqat proxy orqali chiqsa: http://host:port
    TELEGRAM_BOT_PROXY: str = ""

    model_config = ConfigDict(extra="ignore")

    @property
    def admin_ids(self) -> list[int]:
        parts = (x.strip() for x in self.TELEGRAM_BOT_ADMIN_IDS.split(","))
        return [int(x) for x in parts if x.isdigit()]


class AppConfig(BaseModel):
    VERSION: str
    DEBUG: bool = False
    TESTING: bool = False

    LOCAL_TIMEZONE: str

    LOG_LEVEL: str
    LOG_LEVEL_FILE: str

    CORS_ALLOWED_ORIGINS: list[str] = Field(["*"])
    CORS_ALLOWED_CREDENTIALS: bool = True
    CORS_ALLOWED_METHODS: list[str] = Field(["*"])
    CORS_ALLOWED_HEADERS: list[str] = Field(["*"])
    CORS_EXPOSE_HEADERS: list[str] = Field(["*"])

    TRUST_PROXY_HEADERS: bool
    TRUST_PROXY_HOSTS: list[str] = Field(
        [
            "127.0.0.1",
            "::1",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "fc00::/7",
        ]
    )

    PROJECT_NAME: str
    PROJECT_SECRET_KEY: str

    PING_INTERVAL: int
    CONNECTION_TTL: int

    # Foydalanuvchi yuklagan fayllar (murojaat skrinshotlari) shu papkaga
    # yoziladi. Prodda Docker volume'ga ulanadi, aks holda konteyner
    # o'chirilganda fayllar yo'qoladi. Fayllar statik mount orqali emas,
    # faqat huquq tekshiriladigan endpoint orqali beriladi.
    MEDIA_ROOT: str = "media"
    # Zaxira nusxalar papkasi (docker-compose'da `backups` volume'i). Ichida
    # postgres/ (pg_dump — alohida `backup` konteyneri yozadi) va qdrant/
    # (snapshot — Celery vazifasi yozadi). Shuncha kundan eskilari o'chiriladi.
    BACKUP_DIR: str = "/backups"
    BACKUP_KEEP_DAYS: int = 14
    # Bitta skrinshot uchun cheklov (bayt). nginx client_max_body_size = 10m,
    # ya'ni bu limit undan past turishi kerak.
    REPORT_MAX_BYTES: int = 5 * 1024 * 1024
    # Bilimlar bazasiga yuklanadigan hujjat (PDF / xodimlar Excel) uchun
    # cheklov. Ilgari `await file.read()` faylni butunlay xotiraga o'qirdi va
    # ilova darajasida HECH QANDAY tekshiruv yo'q edi — himoya faqat nginx
    # `client_max_body_size` da edi. U esa INFRATUZILMA sozlamasi: nginx'siz
    # ishga tushirilgan dev/test muhitida himoya butunlay yo'qolardi.
    KNOWLEDGE_MAX_BYTES: int = 20 * 1024 * 1024
    # PDF konvertor (Word/Excel/PowerPoint/rasm -> PDF): bitta so'rovdagi
    # BARCHA fayllar yig'indisi. nginx client_max_body_size = 10m — multipart
    # ustamasiga joy qolishi uchun 9 MB.
    CONVERT_MAX_BYTES: int = 9 * 1024 * 1024
    # Chatdagi hujjat tahlilchisi: bitta fayl (nginx 10m, multipart ustamasi bilan)
    DOC_ANALYZE_MAX_BYTES: int = 9 * 1024 * 1024
    # EDO yo'riqnomasi videosi (MP4) — butun fayl uchun cheklov.
    GUIDE_VIDEO_MAX_BYTES: int = 200 * 1024 * 1024
    # Video BO'LAKLAB yuklanadi: nginx client_max_body_size = 10m, nginx
    # sozlamasiga tegmaslik uchun har bir bo'lak shundan kichik bo'lishi shart.
    # Frontend 8 MB dan yuboradi, 9 MB — zaxira bilan yuqori chegara.
    GUIDE_CHUNK_MAX_BYTES: int = 9 * 1024 * 1024
    # Video havolasidagi imzoli token qancha amal qiladi (soniya)
    GUIDE_VIDEO_URL_TTL_SECONDS: int = 6 * 60 * 60
    # LibreOffice bitta hujjatni shuncha soniyadan ko'p o'girsa — to'xtatiladi
    CONVERT_TIMEOUT_SECONDS: int = 120

    model_config = ConfigDict(extra="ignore")

    @field_validator(
        "CORS_ALLOWED_ORIGINS",
        "CORS_ALLOWED_METHODS",
        "CORS_ALLOWED_HEADERS",
        "CORS_EXPOSE_HEADERS",
        "TRUST_PROXY_HOSTS",
        mode="before",
    )
    @classmethod
    def parse_cors_list(cls, v: Any) -> list[str]:
        if isinstance(v, list):
            return v
        if isinstance(v, str) and v.strip().startswith("[") and v.strip().endswith("]"):
            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return [str(item) for item in parsed]
            except json.JSONDecodeError:
                pass
        sep = "," if "," in v else ";"
        return [item.strip() for item in v.split(sep) if item.strip()]


class Config(BaseModel):
    _project_root: Path | None = None

    app: AppConfig
    jwt: JWTConfig
    redis: RedisConfig
    postgres: PostgresConfig
    rabbitmq: RabbitMQConfig
    broadcasting: BroadcastingConfig
    administration: AdministrationConfig
    ai: AIConfig
    qdrant: QdrantConfig
    scraping: ScrapingConfig
    web_search: WebSearchConfig = WebSearchConfig()
    employee_api: EmployeeApiConfig = EmployeeApiConfig()
    edo_login: EdoLoginConfig = EdoLoginConfig()
    edo_sync: EdoSyncConfig = EdoSyncConfig()
    certificate: CertificateConfig = CertificateConfig()
    turon_id: TuronIdConfig = TuronIdConfig()
    telegram_bot: TelegramBotConfig = TelegramBotConfig()

    model_config = ConfigDict(extra="ignore")

    @property
    def project_root(self) -> Path:
        if self._project_root is None:
            self._project_root = find_project_root_robust()
        return self._project_root


@lru_cache
def get_settings() -> Config:
    """
    Cached settings factory. Override in tests via monkeypatching or dependency overrides.
    """
    env_filename = ".env.test" if os.getenv("TESTING") == "true" else ".env"
    env_file_values = dotenv_values(env_filename)
    merged_env: dict[str, Any] = {
        k: v
        for k, v in {**env_file_values, **dict(os.environ)}.items()
        if v is not None
    }

    return Config(
        app=AppConfig(**merged_env),
        jwt=JWTConfig(**merged_env),
        redis=RedisConfig(**merged_env),
        postgres=PostgresConfig(**merged_env),
        rabbitmq=RabbitMQConfig(**merged_env),
        broadcasting=BroadcastingConfig(**merged_env),
        administration=AdministrationConfig(**merged_env),
        ai=AIConfig(**merged_env),
        qdrant=QdrantConfig(**merged_env),
        scraping=ScrapingConfig(**merged_env),
        web_search=WebSearchConfig(**merged_env),
        employee_api=EmployeeApiConfig(**merged_env),
        edo_login=EdoLoginConfig(**merged_env),
        edo_sync=EdoSyncConfig(**merged_env),
        certificate=CertificateConfig(**merged_env),
        turon_id=TuronIdConfig(**merged_env),
        telegram_bot=TelegramBotConfig(**merged_env),
    )


config = get_settings()


# ----- Config utils ----- #
def find_project_root_robust(
    start_path: Path | None = None, max_depth: int = 10
) -> Path:
    """
    A more robust version of find_project_root with configurable parameters.

    Args:
        start_path: Starting path to search from (defaults to current working directory)
        max_depth: Maximum number of parent directories to traverse

    Returns:
        Path: The project root directory if found, otherwise the starting path
    """
    if start_path is None:
        start_path = Path.cwd()

    markers = {
        ".git": 100,
        "pyproject.toml": 90,
        "setup.py": 80,
        "setup.cfg": 75,
        "requirements": 70,
        "Pipfile": 70,
        "poetry.lock": 70,
        "README.md": 50,
        "Makefile": 60,
    }

    best_match = None
    best_score = 0

    current_path = start_path
    depth = 0

    while current_path != current_path.parent and depth < max_depth:
        score = 0
        for marker, weight in markers.items():
            if (current_path / marker).exists():
                score += weight

        if score > best_score:
            best_score = score
            best_match = current_path

        current_path = current_path.parent
        depth += 1

    if best_match and best_score > 0:
        logger.info(
            f"Project root found: {best_match} (confidence score: {best_score})"
        )
        return best_match

    logger.error(
        "No project root found within %s parent directories from %s",
        max_depth,
        start_path,
    )
    return start_path
