"""
FSM-состояния для aiogram 3.x.

Каждое состояние — конкретный шаг диалога с ботом.

Система кредитов:
  • CreditsStates — ввод числа кредитов при пополнении баланса.
  • AdminStates:
      - edit_credit_price       — редактирование курса кредита.
      - edit_service_price      — редактирование цены услуги.
      - grant_credits_custom    — начисление кредитов вручную.
      - revoke_credits_custom   — списание кредитов вручную.

ИИ-генерация:
  • AIPhotoStates — FSM для генерации фото (выбор damage → загрузка фото → генерация).
  • AIVideoStates — FSM для генерации видео (загрузка фото → генерация).
"""

from aiogram.fsm.state import State, StatesGroup


# ═══════════════════════════════════════════════════════════════
# ПОЛЬЗОВАТЕЛЬ
# ═══════════════════════════════════════════════════════════════

class UserStates(StatesGroup):
    """Состояния пользователя."""

    # ─── Создание чека ───
    receipt_choose_store = State()
    """
    Юзеру показан список магазинов для чека.
    Ждём выбор магазина (inline-кнопка) или отмену.
    """

    receipt_waiting_data = State()
    """
    Магазин выбран (не реализован).
    Используется только как заглушка «в разработке».
    """

    # ─── Удаление метаданных (заглушка) ───
    uploading_file = State()
    """
    Юзер загружает файл для обработки (PDF/фото/видео).
    Пока используется только как заготовка.
    """


# ═══════════════════════════════════════════════════════════════
# КРЕДИТЫ (пользователь)
# ═══════════════════════════════════════════════════════════════

class CreditsStates(StatesGroup):
    """
    FSM для пополнения баланса кредитами через Crypto Pay.

    Шаги:
      1. enter_amount            — юзер вводит число кредитов.
      2. waiting_cryptopay_payment — инвойс создан, юзер на экране оплаты.
    """

    enter_amount = State()

    waiting_cryptopay_payment = State()
    """
    Инвойс Crypto Pay создан, юзер на экране оплаты.
    В FSM-данных: payment_id, invoice_id, pay_url, credits_amount.
    """


# ═══════════════════════════════════════════════════════════════
# ИИ-ГЕНЕРАЦИЯ: ФОТО
# ═══════════════════════════════════════════════════════════════

class AIPhotoStates(StatesGroup):
    """
    FSM-диалог генерации фото (Nano Banana).

    Шаги:
      1. choosing_damage — выбор типа дефекта (inline).
      2. waiting_photo   — ожидание загрузки фото.
      3. generating      — идёт генерация (показываем прогресс).
    """

    choosing_damage = State()
    """Юзеру показан выбор типа дефекта (транспорт / перегрев)."""

    waiting_photo = State()
    """Юзер должен загрузить фото устройства."""

    generating = State()
    """Идёт генерация фото (защита от повторных нажатий)."""


# ═══════════════════════════════════════════════════════════════
# ИИ-ГЕНЕРАЦИЯ: ВИДЕО
# ═══════════════════════════════════════════════════════════════

class AIVideoStates(StatesGroup):
    """
    FSM-диалог генерации видео (Omni Flash).

    Шаги:
      1. waiting_photo — ожидание загрузки фото.
      2. generating    — идёт генерация (показываем прогресс).
    """

    waiting_photo = State()
    """Юзер должен загрузить фото устройства."""

    generating = State()
    """Идёт генерация видео (защита от повторных нажатий)."""


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON DE
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonDEStates(StatesGroup):
    """
    FSM-диалог создания чека Amazon (DE).

    Шаги:
      1.  name            — полное имя (DE)
      2.  street          — улица + дом
      3.  city            — населённый пункт
      4.  zip             — PLZ (5 цифр)
      5.  product         — название товара
      6.  seller_name     — название продавца (Verkauft von)
      7.  seller_address  — адрес продавца (улица дом, город, PLZ)
      8.  seller_vat      — USt-IDNr. продавца
      9.  unit_price      — цена за единицу (€, с налогом)
     10.  qty             — количество
     11.  order_date      — дата покупки (DD.MM.YYYY)
     12.  shipping        — выбор «платная / бесплатная» (callback)
     13.  asin            — ввод ASIN вручную или генерация
     14.  preview         — превью + кнопка «Сгенерировать PDF»
    """

    name = State()
    street = State()
    city = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON BE
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonBEStates(StatesGroup):
    """FSM-диалог создания чека Amazon (BE)."""

    name = State()
    street = State()
    city = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON AE
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonAEStates(StatesGroup):
    """FSM-диалог создания чека Amazon (AE)."""

    name = State()
    street = State()
    city = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON CA
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonCAStates(StatesGroup):
    """FSM-диалог создания чека Amazon (CA)."""

    name = State()
    street = State()
    city = State()
    province = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()

    taxes_choice = State()
    seller_vat = State()

    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON IE
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonIEStates(StatesGroup):
    """FSM-диалог создания чека Amazon (IE)."""

    name = State()
    street = State()
    city_district = State()
    eircode = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON SE
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonSEStates(StatesGroup):
    """FSM-диалог создания чека Amazon (SE)."""

    name = State()
    street = State()
    city = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON ES
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonESStates(StatesGroup):
    """FSM-диалог создания чека Amazon (ES)."""

    name = State()
    street = State()
    city = State()
    province = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    vat_percent = State()
    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — AMAZON GB
# ═══════════════════════════════════════════════════════════════

class ReceiptAmazonGBStates(StatesGroup):
    """FSM-диалог создания чека Amazon (GB / UK)."""

    name = State()
    street = State()
    city = State()
    zip = State()
    product = State()

    seller_name = State()
    seller_address = State()
    seller_vat = State()

    vat_percent = State()
    unit_price = State()
    qty = State()
    order_date = State()

    shipping = State()
    asin = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — MEDIAMARKT DE
# ═══════════════════════════════════════════════════════════════

class ReceiptMediaMarktDEStates(StatesGroup):
    """FSM-диалог создания чека MediaMarkt DE."""

    name = State()
    street = State()
    city = State()
    zip = State()
    order_date = State()
    store = State()

    product = State()
    serial_number = State()
    article_number = State()
    qty = State()
    unit_price = State()

    payment_method = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — MEDIAMARKT NL
# ═══════════════════════════════════════════════════════════════

class ReceiptMediaMarktNLStates(StatesGroup):
    """FSM-диалог создания чека MediaMarkt NL."""

    name = State()
    street = State()
    zip = State()
    city = State()
    order_date = State()

    product = State()
    article_number = State()
    qty = State()
    unit_price = State()

    payment_method = State()
    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — SATURN DE
# ═══════════════════════════════════════════════════════════════

class ReceiptSaturnDEStates(StatesGroup):
    """FSM-диалог создания чека Saturn DE."""

    name = State()
    street = State()
    city = State()
    zip = State()
    order_date = State()
    store = State()

    product = State()
    article_number = State()
    qty = State()
    unit_price = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — OTTO DE
# ═══════════════════════════════════════════════════════════════

class ReceiptOttoDEStates(StatesGroup):
    """FSM-диалог создания чека OTTO DE."""

    name = State()
    street = State()
    zip_city = State()

    order_date = State()

    seller = State()

    product = State()
    article_number = State()
    qty = State()
    unit_price = State()

    payment_method = State()
    shipping = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — GALAXUS AT
# ═══════════════════════════════════════════════════════════════

class ReceiptGalaxusATStates(StatesGroup):
    """FSM-диалог создания чека Galaxus AT."""

    name = State()
    street = State()
    zip_city = State()
    country = State()

    order_date = State()

    product = State()
    article_number = State()
    qty = State()
    unit_price_incl = State()

    shipping_incl = State()
    payment_method = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — MEDIA EXPERT PL
# ═══════════════════════════════════════════════════════════════

class ReceiptMediaExpertPLStates(StatesGroup):
    """FSM-диалог создания чека Media Expert PL."""

    name = State()
    street = State()
    zip_city = State()

    invoice_date = State()

    product = State()
    qty = State()
    unit_price = State()

    payment_method = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — MIELECTRO ES
# ═══════════════════════════════════════════════════════════════

class ReceiptMiElectroESStates(StatesGroup):
    """FSM-диалог создания чека MiElectro ES."""

    name = State()
    street = State()
    zip_city = State()
    province = State()

    invoice_date = State()

    product = State()
    qty = State()
    unit_price = State()

    shipping = State()
    order_date = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# СОЗДАНИЕ ЧЕКА — FNAC ES
# ═══════════════════════════════════════════════════════════════

class ReceiptFnacESStates(StatesGroup):
    """FSM-диалог создания чека FNAC ES."""

    name = State()
    street = State()
    zip_city = State()
    province = State()

    invoice_date = State()

    product = State()
    article_code = State()
    unit_price = State()
    qty = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# ДОВЕРЕННОСТИ (POA)
# ═══════════════════════════════════════════════════════════════

class PoaChooseTypeStates(StatesGroup):
    """Выбор типа доверенности из списка."""

    choosing = State()


class PoaGlsVollmachtStates(StatesGroup):
    """FSM-диалог создания доверенности GLS Paketabholung."""

    paketnummer = State()
    bevolm_name = State()
    bevolm_street = State()
    bevolm_zip_city = State()

    vollmacht_name = State()
    vollmacht_street = State()
    vollmacht_zip_city = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# УДАЛЕНИЕ МЕТАДАННЫХ
# ═══════════════════════════════════════════════════════════════

class MetadataCleanerStates(StatesGroup):
    """FSM-диалог удаления метаданных."""

    choosing_type = State()
    waiting_file = State()
    processing = State()


# ═══════════════════════════════════════════════════════════════
# ПОЛИСЫ
# ═══════════════════════════════════════════════════════════════

class PolicyStates(StatesGroup):
    """FSM-диалог создания полиса (Германия)."""

    choosing_variant = State()
    choosing_country = State()

    name = State()
    gender = State()
    birth_date = State()

    address = State()
    police_address = State()
    tracking_number = State()
    order_number = State()

    product_name = State()
    product_category = State()
    product_brand = State()
    product_model = State()
    product_color = State()
    product_value = State()

    order_date = State()
    delivery_date = State()
    police_report_date = State()

    preview = State()


class PolicyNLStates(StatesGroup):
    """FSM-диалог создания полиса (Нидерланды)."""

    choosing_variant = State()
    choosing_country = State()

    name = State()
    gender = State()
    birth_date = State()

    address = State()
    police_address = State()
    tracking_number = State()
    order_number = State()

    product_name = State()
    product_category = State()
    product_brand = State()
    product_model = State()
    product_color = State()
    product_value = State()

    order_date = State()
    delivery_date = State()
    police_report_date = State()

    preview = State()


# ═══════════════════════════════════════════════════════════════
# АДМИН
# ═══════════════════════════════════════════════════════════════

class AdminStates(StatesGroup):
    """Состояния админ-панели."""

    # ─── Кредиты ───
    edit_credit_price = State()
    """Админ вводит новый курс 1 кредита в USDT."""

    edit_service_price = State()
    """Админ вводит новую цену услуги в кредитах.
    payload: resource ('checks' | 'poa' | 'policy' | 'photo' | 'video')."""

    grant_credits_custom = State()
    """Админ вводит число кредитов для начисления (ручной ввод).
    payload: target_user (int)."""

    revoke_credits_custom = State()
    """Админ вводит число кредитов для списания (ручной ввод).
    payload: target_user (int)."""

    # ─── Рассылка ───
    broadcast_text = State()
    """Админ вводит текст массовой рассылки всем юзерам."""

    broadcast_voice = State()
    """
    Админ пересылает боту голосовое сообщение для рассылки.
    Бот запомнит from_chat_id + message_id исходного ГС
    и разошлёт его через copy_message.
    """

    # ─── Контент ───
    edit_requisites = State()
    edit_instructions = State()
    edit_rules = State()
    edit_policy = State()

    # ─── Бан ───
    ban_user_reason = State()
    """Админ выбрал «Забанить», ждём ввод причины."""

    ban_user_duration = State()
    """Ждём выбор срока бана (inline-кнопки)."""

    # ─── Поиск юзера ───
    find_user = State()
    """Админ ищет юзера по ID или username."""

    # ─── Работа с заявкой на пополнение ───
    approve_payment = State()
    """
    Зарезервировано. Сейчас approve/reject обрабатываются inline.
    """

    # ─── Legit-полисы ───
    enter_legit_number = State()
    """
    Админ вводит Legit № для заявки на полис.
    payload: request_id (int).
    """
    
    # ─── Примеры работ (портфолио) ───
    example_waiting_file = State()
    """Ждём от админа фото или видео для добавления примера."""

    example_choosing_caption = State()
    """Спрашиваем: добавить подпись или нет."""

    example_entering_caption = State()
    """Админ вводит подпись к примеру."""


# ═══════════════════════════════════════════════════════════════
# КОНСТАНТЫ АДМИНКИ
# ═══════════════════════════════════════════════════════════════

# ─── Длительность бана ───
BAN_DURATIONS: dict[str, str] = {
    "1d": "1 день",
    "7d": "7 дней",
    "30d": "30 дней",
    "forever": "Навсегда",
}
"""Словарь: код → человекочитаемая длительность."""

BAN_DURATION_DAYS: dict[str, int] = {
    "1d": 1,
    "7d": 7,
    "30d": 30,
}
"""Длительность в днях для временных банов. 'forever' отсутствует — это навсегда."""

# ═══════════════════════════════════════════════════════════════
# ПОЧТОВЫЕ ЧЕКИ (DHL DE)
# ═══════════════════════════════════════════════════════════════

class PostalStates(StatesGroup):
    """
    FSM-состояния для генерации почтовых чеков (DHL DE).

    Флоу:
      1. choosing_service      — выбор сервиса (DHL DE).
      2. choosing_poststation  — выбор сохранённой Poststation или ввод вручную.
      3. entering_address      — ручной ввод адреса (2 строки: улица, индекс+город).
      4. entering_ust_id       — ручной ввод USt.ID (если не выбран из шаблона).
      5. entering_date         — ввод даты (ДД.ММ.ГГГГ).
      6. entering_time         — ввод времени (ЧЧ:ММ).
      7. entering_sendungsnummer — ввод или автогенерация Sendungsnummer.
      8. choosing_tariff       — выбор тарифа DHL.
      9. entering_tariff_manual — ручной ввод тарифа.
      10. confirming           — подтверждение всех данных.
      11. generating           — идёт генерация (блокировка ввода).
    """

    # ─── Выбор сервиса ───
    choosing_service = State()

    # ─── Poststation (адрес + USt.ID) ───
    choosing_poststation = State()
    entering_address = State()
    entering_ust_id = State()

    # ─── Дата и время ───
    entering_date = State()
    entering_time = State()

    # ─── Sendungsnummer ───
    entering_sendungsnummer = State()

    # ─── Тариф ───
    choosing_tariff = State()
    entering_tariff_manual = State()

    # ─── Подтверждение и генерация ───
    confirming = State()
    generating = State()