"""Read facts out of a job ad: German level, real work mode, hours, pay, dates."""
import re
from datetime import date

I = re.IGNORECASE
NUMBER_RANGE = r"(\d{1,2})(?:\s*(?:-|–|bis(?: maximal)?|to)\s*(\d{1,2}))?"
PER_WEEK = (r"\s*(?:h\b|std\b\.?|stunden|hours?)\s*(?:/|pro|per|a|in der|die)?\s*(?:woche|week|wöchentlich)"
            r"|\s*wochenstunden")
MONTH_NAMES = (r"(?:januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember|"
               r"january|february|march|may|june|july|october|december)")


def _find(pattern, text):
    return re.search(pattern, text, I)


def is_english(text):
    """Guess the language of the ad from common small words."""
    english = len(re.findall(r"\b(?:and|the|for|with|we|you|your)\b", text, I))
    german = len(re.findall(r"\b(?:und|der|die|für|mit|wir|du|deine)\b", text, I))
    return english > german


def german_level(text):
    """'not needed', 'native', 'fluent', 'good' or '' (not mentioned)."""
    if _find(r"german (?:language )?(?:skills )?(?:is|are) (?:not|an? (?:advantage|plus|bonus)|optional)"
             r"|no german|deutsch (?:ist )?(?:nicht|von vorteil)", text):
        return "not needed"
    german = r"(?:deutsch\w*|german)"
    near = r"[^.\n]{0,40}?"
    top = r"(?:muttersprach\w*|verhandlungssicher\w*|\bnative\b|\bC2\b)"
    fluent = r"(?:fließend\w*|\bfluen\w+)"
    if _find(rf"{top}{near}{german}|{german}{near}{top}", text):
        return "native"
    if _find(rf"{fluent}{near}{german}|{german}{near}{fluent}", text):
        return "fluent"
    if _find(r"deutsch\w*[- ]*(?:und englisch\s*)?-?\s*kenntnis|\bdeutsch\b[^.\n]{0,30}(?:gut|[BC][12])|\bdeutsch\b[^\n]{0,12}[BC][12]"
             r"|(?:good|confident)[^.\n]{0,30}german", text):
        return "good"
    return ""


def real_work_mode(claimed, text):
    """Correct the source's label when the ad says something else (fake remote)."""
    if _find(r"100\s*%\s*on-?site", text):
        return "on-site"
    if _find(r"fully remote|100\s*%[^.\n]{0,15}(?:remote|home-?\s?office)"
             r"|(?:komplett|vollständig) (?:im home-?\s?office|remote)", text):
        return "remote"
    if claimed == "remote" and _find(
            r"\bhybrid|on-?site regularly"
            r"|\d\s*(?:-\s*\d\s*)?(?:days?|tagen?|x)\s*(?:per|a|pro|/|in der|die)\s*(?:week|woche)"
            r"[^.\n]{0,30}(?:office|on-?site|büro|vor ort)"
            r"|(?:office|on-?site|büro|vor ort)[^.\n]{0,30}\d\s*(?:days?|tagen?)\s*(?:per|a|pro|/)\s*(?:week|woche)",
            text):
        return "hybrid"
    return claimed


def hours_per_week(text):
    """(min, max) hours per week, or None."""
    match = _find(rf"\b{NUMBER_RANGE}(?:{PER_WEEK})", text)
    if not match:
        return None
    low, high = int(match[1]), int(match[2] or match[1])
    if not match[2] and _find(r"(?:max\.?|maximal|bis zu|up to)\s*$", text[max(0, match.start() - 12):match.start()]):
        low = 0
    return (low, high) if high <= 45 else None


def pay(claimed, job_type, text):
    """(paid / unpaid / unknown, amount as text)."""
    if claimed:
        return "paid", claimed
    if _find(r"\bunpaid\b|unvergütet|unbezahlt|unentgeltlich|keine (?:gesetzliche )?vergütung", text):
        return "unpaid", ""
    money = r"(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:€|eur\b|euro\b)"
    match = (_find(rf"{money}\s*(?:brutto\s*)?(?:/|pro|per|die)\s*(?:stunde|std|hour|h\b)", text)
             or _find(rf"stundenlohn[^.\n]{{0,25}}?{money}(?:\s*(?:und|bis|-|–)\s*{money})?", text))
    if match:
        high = match[2] if match.re.groups > 1 and match[2] else ""
        return "paid", f"{match[1]}{'-' + high if high else ''} €/hour"
    match = _find(r"(?:im monat|monatlich\w*)[^.\n]{0,30}?(\d[.,]?\d{3}|\d{3})\s*(?:€|eur)", text)
    if match:
        return "paid", f"{match[1]} €/month"
    if job_type == "Werkstudent" or _find(r"(?:attraktive|faire|wettbewerbsfähige|eine)[^.\n]{0,20}vergütung", text):
        return "paid", ""  # Werkstudent jobs fall under the minimum wage
    return "unknown", ""


def duration(claimed, text):
    """Like '6 months', '3-6 months' or 'min. 3 months'. The ad beats the source's label."""
    match = _find(r"(?:dauer|duration|zeitraum|praktikum\w*|internship|up to|mindestens|verfügbarkeit)[^.\n]{0,30}?"
                  r"\b(\d{1,2})(?:\s*(?:-|–|bis|to)\s*(\d{1,2}))?[- ]*(?:monat|month)", text)
    if not match:
        match = _find(r"\b(\d{1,2})(?:\s*(?:-|–|bis|to)\s*(\d{1,2}))?[- ]*(?:monat\w*|months?)[- ](?:\w+[- ])?"
                      r"(?:praktikum|internship|pflichtpraktikum)", text)
    if not match:
        return claimed
    prefix = "min. " if _find(r"mindest|at least", match[0]) else ""
    return f"{prefix}{match[1]}{'-' + match[2] if match[2] else ''} months"


def start_date(claimed, text):
    """A date from the ad, 'now', or the source's date."""
    lead = r"(?:\bzum|\bab(?: dem)?|\bstart\w*:?|\bbeginn:?|starting|from)\W{1,6}"
    match = _find(lead + r"(\d{1,2}\.\d{1,2}\.20\d\d|" + MONTH_NAMES + r" 20\d\d)", text)
    if match:
        day = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", match[1])
        if day and (int(day[3]), int(day[2]), int(day[1])) <= date.today().timetuple()[:3]:
            return "now"
        return match[1]
    if _find(r"ab sofort|as soon as possible|nächstmöglich|immediately", text):
        return "now"
    if claimed and claimed <= date.today().isoformat():
        return "now"
    return claimed or ""


def minimum_semester(text):
    """The lowest semester the ad accepts, or None."""
    match = _find(r"(?:ab dem|ab|mindestens(?: im)?|mind\.?(?: im)?)\s*(\d)\.\s*(?:bachelor-?|fach-?)?semester", text)
    return int(match[1]) if match else None


def only_mandatory(job_type, title, text):
    """True if only internships required by the degree are accepted."""
    if _find(r"(?:ausschließlich|nur|exclusively|only)[^.\n]{0,70}(?:pflichtpraktik|mandatory)", text):
        return True
    return job_type == "Pflichtpraktikum" and not _find(r"freiwillig|voluntary", f"{title} {text}")
