"""Agenda personalizável da coleta automática.

Tudo é configuração da instalação (dado no banco): dias da semana,
janela de horário, feriados próprios e, opcionalmente, feriados
nacionais brasileiros calculados localmente (sem rede). Nenhum dia,
horário ou feriado é regra do sistema; com a agenda desligada (padrão)
a coleta automática segue o intervalo, como sempre foi.

Janela que atravessa a meia-noite é suportada (ex.: início 22:00, fim
06:00): a madrugada pertence ao dia em que a janela começou, para
dias da semana e feriados valerem pelo dia de início.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

DEFAULT_SCHEDULE = {
    "enabled": False,
    "weekdays": [0, 1, 2, 3, 4, 5, 6],  # seg=0 ... dom=6
    "startTime": "00:00",
    "endTime": "23:59",
    "holidays": [],
    "useBrazilHolidays": False,
    "collectOnWindowStart": True,
}

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_time(value):
    match = _TIME_RE.match(str(value or "").strip())
    if not match:
        return None
    return time(int(match.group(1)), int(match.group(2)))


def normalize_schedule(raw, *, strict=False):
    """Config saneada; com strict=True, entrada inválida levanta ValueError."""
    raw = raw if isinstance(raw, dict) else {}
    schedule = dict(DEFAULT_SCHEDULE)

    for key in ("enabled", "useBrazilHolidays", "collectOnWindowStart"):
        if key in raw:
            if strict and not isinstance(raw[key], bool):
                raise ValueError("As opções da agenda de coleta precisam ser verdadeiras ou falsas.")
            schedule[key] = bool(raw[key])

    if "weekdays" in raw:
        weekdays = raw["weekdays"]
        if strict and (not isinstance(weekdays, list)
                       or any(not isinstance(d, int) or isinstance(d, bool)
                              or d < 0 or d > 6 for d in weekdays)):
            raise ValueError("Selecione os dias da semana da coleta automática.")
        if isinstance(weekdays, list):
            schedule["weekdays"] = sorted({d for d in weekdays
                                           if isinstance(d, int)
                                           and not isinstance(d, bool)
                                           and 0 <= d <= 6})
    if schedule["enabled"] and not schedule["weekdays"]:
        if strict:
            raise ValueError("Selecione pelo menos um dia da semana para a agenda de coleta.")
        schedule["weekdays"] = list(DEFAULT_SCHEDULE["weekdays"])

    for key in ("startTime", "endTime"):
        if key in raw:
            parsed = _parse_time(raw[key])
            if parsed is None:
                if strict:
                    raise ValueError("Informe os horários da janela de coleta no formato HH:MM.")
            else:
                schedule[key] = parsed.strftime("%H:%M")

    if "holidays" in raw:
        holidays = raw["holidays"]
        if strict and (not isinstance(holidays, list)
                       or any(not isinstance(h, str) for h in holidays)):
            raise ValueError("Informe os feriados como datas AAAA-MM-DD, uma por linha.")
        cleaned = []
        if isinstance(holidays, list):
            for item in holidays:
                text = str(item).strip()
                if not text:
                    continue
                valid = bool(_DATE_RE.match(text))
                if valid:
                    try:
                        date.fromisoformat(text)
                    except ValueError:
                        valid = False
                if not valid:
                    if strict:
                        raise ValueError(f"Data de feriado inválida: {text}. Use AAAA-MM-DD.")
                    continue
                if text not in cleaned:
                    cleaned.append(text)
        if strict and len(cleaned) > 366:
            raise ValueError("A lista de feriados aceita até 366 datas.")
        schedule["holidays"] = sorted(cleaned)
    return schedule


def _easter(year):
    """Domingo de Páscoa (computus gregoriano), sem fonte externa."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def brazil_holidays(year):
    """Feriados nacionais BR + pontos facultativos federais móveis.

    Fixos por lei e móveis calculados da Páscoa: segunda/terça de
    Carnaval e Corpus Christi são ponto facultativo federal (não
    feriado nacional); Sexta-feira Santa é feriado nacional. Feriados
    estaduais/municipais e mudanças futuras de lei não entram — para
    esses, a lista própria de datas da instalação.
    """
    easter = _easter(year)
    days = {
        date(year, 1, 1),    # Confraternização Universal
        easter - timedelta(days=48),  # segunda de Carnaval (facultativo)
        easter - timedelta(days=47),  # terça de Carnaval (facultativo)
        easter - timedelta(days=2),   # Sexta-feira Santa
        date(year, 4, 21),   # Tiradentes
        date(year, 5, 1),    # Dia do Trabalhador
        easter + timedelta(days=60),  # Corpus Christi (facultativo)
        date(year, 9, 7),    # Independência
        date(year, 10, 12),  # Nossa Senhora Aparecida
        date(year, 11, 2),   # Finados
        date(year, 11, 15),  # Proclamação da República
        date(year, 12, 25),  # Natal
    }
    if year >= 2024:
        days.add(date(year, 11, 20))  # Consciência Negra (lei de 2023)
    return days


def _is_holiday(schedule, day):
    if day.isoformat() in schedule["holidays"]:
        return True
    return bool(schedule["useBrazilHolidays"]
                and day in brazil_holidays(day.year))


def _window_start_day(schedule, moment):
    """Dia ao qual a janela vigente pertence, ou None fora da janela."""
    start = _parse_time(schedule["startTime"])
    end = _parse_time(schedule["endTime"])
    current = moment.time().replace(second=0, microsecond=0)
    if start == end:
        return moment.date()  # janela de 24h
    if start < end:
        return moment.date() if start <= current < end else None
    # Atravessa a meia-noite: madrugada pertence ao dia de início.
    if current >= start:
        return moment.date()
    if current < end:
        return moment.date() - timedelta(days=1)
    return None


def is_active(schedule, moment=None):
    """Coleta automática permitida neste instante (fuso local)."""
    schedule = normalize_schedule(schedule)
    if not schedule["enabled"]:
        return True
    moment = moment or datetime.now().astimezone()
    day = _window_start_day(schedule, moment)
    if day is None:
        return False
    return day.weekday() in schedule["weekdays"] and not _is_holiday(schedule, day)


def next_window_start(schedule, moment=None):
    """Próximo início de janela ativa (datetime local) ou None."""
    schedule = normalize_schedule(schedule)
    if not schedule["enabled"]:
        return None
    moment = moment or datetime.now().astimezone()
    start = _parse_time(schedule["startTime"])
    for offset in range(0, 370):
        day = moment.date() + timedelta(days=offset)
        if day.weekday() not in schedule["weekdays"] or _is_holiday(schedule, day):
            continue
        candidate = datetime.combine(day, start, tzinfo=moment.tzinfo)
        if candidate > moment:
            return candidate
    return None


def schedule_status(schedule, moment=None):
    schedule = normalize_schedule(schedule)
    moment = moment or datetime.now().astimezone()
    active = is_active(schedule, moment)
    upcoming = None if active else next_window_start(schedule, moment)
    return {
        **schedule,
        "activeNow": active,
        "nextWindowStart": upcoming.isoformat() if upcoming else None,
    }
