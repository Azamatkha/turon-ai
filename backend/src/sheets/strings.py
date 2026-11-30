"""Hisobotda KOD yozadigan matnlar (uz, ru; uz_cyrl lotindan o'giriladi).

Fayldan kelgan nomlar (ustun, filial) o'girilmaydi — jadvalda qanday bo'lsa,
shunday ko'rsatiladi.
"""

from src.core.utils.uzbek_script import to_cyrillic

_UZ = {
    "sum": "jami",
    "avg": "o‘rtacha",
    "avg_simple": "oddiy o‘rtacha",
    "ratio": "umumiy",
    "max": "eng katta",
    "min": "eng kichik",
    "count": "soni",
    "rows": "Qatorlar soni",
    "by": "{x} bo‘yicha",
    "top": "eng katta {n} tasi ({total} tadan)",
    "last": "oxirgi {n} tasi ({total} tadan)",
    "others": "Boshqalar",
    "empty": "(ko‘rsatilmagan)",
    "periods": "Davrlar",
    "period": "Davr",
    "note_labels": "Ustun nomlari tushunarli qilib yozildi: {names}.",
    "groups": "Ko‘rsatkichlar",
    "fact_top": "{y}: eng katta qiymat — {name}, {value}.",
    "fact_top_share": "{y}: eng katta qiymat — {name}, {value} (jamining {share}).",
    "fact_bottom": "{y}: eng kichik qiymat — {name}, {value}.",
    "fact_top3": "{y}: eng katta uchtasi ({names}) jamining {share} qismini beradi.",
    "fact_up": "{y}: {first} – {last} oralig‘ida {pct} oshgan ({a} → {b}).",
    "fact_down": "{y}: {first} – {last} oralig‘ida {pct} kamaygan ({a} → {b}).",
    "fact_same": "{y}: {first} – {last} oralig‘ida deyarli o‘zgarmagan ({a} → {b}).",
    "fact_peak": "{y}: eng yuqori davr — {name}, {value}.",
    "fact_plan": "{fact} / {plan}: bajarilishi {pct} ({a} / {b}).",
    "note_rows": "Hisob {n} ta qator bo‘yicha.",
    "note_totals": "Jami qatorlari hisobga qo‘shilmadi ({n} ta): {names}.",
    "note_sections": "Bo‘lim sarlavhalari hisobga olinmadi: {n} ta.",
    "note_mismatch": "{y}: fayldagi jami {a}, qatorlar yig‘indisi {b} — tekshirib ko‘ring.",
    "note_truncated": "Fayl juda katta: faqat dastlabki 50 000 qator hisoblandi.",
    "note_uncomputed": (
        "Ayrim formulalarning qiymati faylda saqlanmagan — ular hisobga kirmadi. "
        "Faylni jadval dasturida ochib, saqlab, qayta yuboring."
    ),
    "note_bad": "{y}: {n} ta katak o‘qilmadi va hisobga kirmadi.",
    "err_no_data": "Faylda hisoblash uchun ma’lumot qatorlari topilmadi.",
    "err_no_charts": "Bu jadvaldan diagramma tuzib bo‘lmadi: taqqoslanadigan ma’lumot yo‘q.",
    "err_failed": "Hisobot tayyorlashda xatolik yuz berdi. Bir oz kutib, qayta urinib ko‘ring.",
    "mln": "mln",
    "mlrd": "mlrd",
    "trln": "trln",
}

_RU = {
    "sum": "всего",
    "avg": "в среднем",
    "avg_simple": "простое среднее",
    "ratio": "общий показатель",
    "max": "максимум",
    "min": "минимум",
    "count": "количество",
    "rows": "Количество строк",
    "by": "по «{x}»",
    "top": "{n} крупнейших из {total}",
    "last": "последние {n} из {total}",
    "others": "Прочие",
    "empty": "(не указано)",
    "periods": "Периоды",
    "period": "Период",
    "note_labels": "Названия столбцов переведены: {names}.",
    "groups": "Показатели",
    "fact_top": "{y}: наибольшее значение — {name}, {value}.",
    "fact_top_share": "{y}: наибольшее значение — {name}, {value} ({share} от общего).",
    "fact_bottom": "{y}: наименьшее значение — {name}, {value}.",
    "fact_top3": "{y}: три крупнейших ({names}) дают {share} от общего.",
    "fact_up": "{y}: с {first} по {last} рост на {pct} ({a} → {b}).",
    "fact_down": "{y}: с {first} по {last} снижение на {pct} ({a} → {b}).",
    "fact_same": "{y}: с {first} по {last} почти без изменений ({a} → {b}).",
    "fact_peak": "{y}: самый высокий период — {name}, {value}.",
    "fact_plan": "{fact} / {plan}: выполнение {pct} ({a} / {b}).",
    "note_rows": "Расчёт по {n} строкам.",
    "note_totals": "Итоговые строки не включены в расчёт ({n}): {names}.",
    "note_sections": "Заголовки разделов не учтены: {n}.",
    "note_mismatch": "{y}: итог в файле {a}, сумма строк {b} — проверьте.",
    "note_truncated": "Файл слишком большой: рассчитаны только первые 50 000 строк.",
    "note_uncomputed": (
        "Значения некоторых формул не сохранены в файле и не вошли в расчёт. "
        "Откройте файл в Excel, сохраните и отправьте снова."
    ),
    "note_bad": "{y}: {n} ячеек не удалось прочитать, в расчёт не вошли.",
    "err_no_data": "В файле не найдены строки данных для расчёта.",
    "err_no_charts": "По этой таблице нельзя построить диаграмму: нет сопоставимых данных.",
    "err_failed": "Ошибка при подготовке отчёта. Подождите немного и попробуйте снова.",
    "mln": "млн",
    "mlrd": "млрд",
    "trln": "трлн",
}

_MONTHS_UZ = [
    "Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun",
    "Iyul", "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr",
]
_MONTHS_RU = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]


def _cyr(template: str) -> str:
    """{o'rinlar} ga tegmasdan kirillga o'giradi."""
    out, rest = "", template
    while "{" in rest:
        head, tail = rest.split("{", 1)
        key, rest = tail.split("}", 1)
        out += to_cyrillic(head) + "{" + key + "}"
    # Umumiy o'girgich so'z boshidagi "e" ni "е" qiladi; bu yerda "энг" to'g'ri
    return (out + to_cyrillic(rest)).replace("енг ", "энг ")


_CYRL = {k: _cyr(v) for k, v in _UZ.items()}
_STRINGS = {"uz": _UZ, "uz_cyrl": _CYRL, "ru": _RU}


def t(lang: str, key: str, **kw: object) -> str:
    return _STRINGS.get(lang, _UZ)[key].format(**kw)


def month_name(lang: str, month: int) -> str:
    # Kirillcha o'zbekda oy nomlari ruscha bilan bir xil yoziladi
    return (_MONTHS_UZ if lang == "uz" else _MONTHS_RU)[month - 1]


def fmt_number(value: float, lang: str, *, unit: str = "", compact: bool = True) -> str:
    """1234567.8 -> "1,23 mln". `compact=False` — ustunning o'zi "mln so'm"da:
    qisqartirilsa "1,2 mln mln so'm" chiqardi."""
    suffix = ""
    v = value
    if compact:
        for limit, key in ((1e12, "trln"), (1e9, "mlrd"), (1e6, "mln")):
            if abs(v) >= limit:
                v, suffix = v / limit, " " + t(lang, key)
                break
    digits = 2 if suffix else (0 if abs(v) >= 1000 else 1 if abs(v) >= 10 else 2)
    text = f"{v:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    text = text.replace(",", " ").replace(".", ",")
    if text == "-0":
        text = "0"
    tail = unit if unit == "%" else f" {unit}" if unit else ""
    return f"{text}{suffix}{tail}"
