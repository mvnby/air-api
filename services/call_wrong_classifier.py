"""Recognize short wrong-number exchanges, never an isolated brand mention."""

import re
from typing import Literal

# Require a question addressed to the shop at the start of the call. In particular,
# someone explaining why the phone numbers are similar is not a wrong caller.
_GREETING = re.compile(
    r"^(?:(?:алл?[ое]|да|слушаю(?: вас)?|здравствуйте|здрасьте|добрый день|доброе утро|"
    r"добрый вечер|добрый|ой|а|ну|скажите|подскажите|пожалуйста|извините|послушайте) )+"
)
_SHOP = re.compile(
    r"(?:(?:это|у вас|я попал[аи]? в|я дозвонил(?:ся|ась) в|куда я позвонила?) )?"
    r"(?:не )?(?:магазин )?(?:пятый|5 ?(?:й|ый)?) элемент(?: да)?"
)
_GENERIC = re.compile(r"(?:это |у вас )?магазин(?: техники| электроники)?(?: да)?")
# For product and order inquiries the caller must also be explicitly redirected
# to dial with the area code. Do not accept arbitrary text around a product name.
_RETAIL = re.compile(
    r"\b(?:телевизора?|пылесоса?|холодильника?|стиральн(?:ую|ой) машин[уы]|айпад|ipad|"
    r"заказ доставлен|доставк[аеу] заказа|в вашем магазине)\b"
)
_RETAIL_WORDS = frozenset("""
    а я ну вот по поводу у вас в вашем магазине купил купила брал брала сегодня
    вчера значит мне меня такой вопрос кому звонить остался последний месяц выплаты за
    хочу узнать кого могу подскажите скажите пожалуйста о ой простое слово забыла
    телевизор телевизора пылесос пылесоса холодильник холодильника стиральную
    стиральной машину машины айпад ipad во на гигов розовый сколько будет стоить
    заказ доставлен или нет доставка доставке доставку заказа
""".split())
# Match the reply separately, so a code mentioned by the caller is insufficient.
_REPLY = re.compile(
    r"\b(?:(?<!или )нет|(?:вы )?не туда|вы ошиблись|ошиблись номером|не тот номер|"
    r"неправильно набрали)\b"
)
_MISTAKE = re.compile(
    r"\b(?:(?:вы|нет) ошиблись|ошиблись номером|не тот номер|неправильно набрали|"
    r"не туда (?:вы )?(?:звоните|попали|набрали))\b"
)
_DIAL = re.compile(r"\b(?:набирайте|набирать|набираете|выбирать)\b")
_CODE = re.compile(r"\b(?:кодом|с кода|с восьмерки|с восьмеркой)\b")

# A second topic after the correction is a reason to keep the entire recording.
_REPLY_WORDS = frozenset("""
    а ах алло ой ну о вы я вас вам мы они у них это нет не да точно туда звоните
    позвонить попали неправильно набрали ошиблись тот номер номером телефон код кодом кода коду
    какой как як где куда тут там видите вместе с со надо нужно набирать набирайте
    набираете выбирайте выбирать полностью начиная начинай начинайте восьмерки восьмерку
    восьмеркой восемь ноль семнадцать минский городской домашний домашние
    указан указаны минские что значит написано дальше либо и так далее плюс
    один просто через ресепшн посмотрите подождите вот же хочу здесь должен должно
    быть на ага угу все ясно хорошо понял поняла понятно простите меня извините
    извиняюсь спасибо большое пожалуйста ничего до свидания всего доброго
""".split())


def classify_wrong_call(
    transcript: str | None, duration_seconds: float | None
) -> Literal["direct", "similar"] | None:
    """Return no decision whenever the audio length or dialogue is ambiguous."""
    if not transcript or len(transcript) > 900 or duration_seconds is None or not 0 < duration_seconds <= 45:
        return None
    text = " ".join(re.findall(r"\w+", transcript.casefold().replace("ё", "е")))
    text = _GREETING.sub("", text)
    split = _REPLY.search(text)
    if not split:
        return None
    inquiry, reply = text[:split.start()].strip(), text[split.start():]
    if re.search(r"\bне (?!туда\b|тот номер\b)", reply):
        return None
    if not all(word.isdecimal() or word in _REPLY_WORDS for word in reply.split()):
        return None
    mistake = bool(_MISTAKE.search(reply))
    dial_with_code = bool(_DIAL.search(reply) and _CODE.search(reply))
    if not mistake and not (reply.startswith("нет ") and dial_with_code):
        return None
    if _SHOP.fullmatch(inquiry):
        return "direct"
    if _GENERIC.fullmatch(inquiry):
        return "similar"
    if mistake and dial_with_code and _RETAIL.search(inquiry) and all(
        word.isdecimal() or word in _RETAIL_WORDS for word in inquiry.split()
    ):
        return "similar"
    return None
