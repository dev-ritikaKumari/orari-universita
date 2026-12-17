from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

API_URL = "https://unibs-public.prod.up.cineca.it/api/Impegni/getImpegniPublic"
CORSO_ID = "67325b3cfbdc9e001eb3290e"
ANNO_ACCADEMICO_ID = "65aa44f34b1d790019440311"
ANNO_CORSO = "1"
FINE_PERIODO = datetime(2027, 6, 30, 23, 59, 59)

ROME_TZ = ZoneInfo("Europe/Rome")
ICS_FILE = "orari.ics"
STATE_FILE = "stato_orari.json"
DEFAULT_NTFY_SERVER = "https://ntfy.sh"
CHUNK_DAYS = 28

# Codici ufficiali dei corsi seguiti (includono automaticamente Lezioni, Esercitazioni e Laboratori)
CODICI_CORSI_SEGUITI = {
    "ECO0063": "ECONOMIC HISTORY",
    "ECO0064": "EUROPEAN AND ITALIAN PUBLIC LAW",
    "ECO0065": "FINANCIAL ACCOUNTING",
    "ECO0066": "FRENCH LANGUAGE",
    "ECO0069": "MATHEMATICS",
    "ECO0070": "MICROECONOMICS",
    "ECO0071": "PRINCIPLES OF MANAGEMENT",
    "ECO0106": "DIGITAL SKILLS LAB",
}

# Fallback per eventoId (Lezioni ed Esercitazioni conosciute)
CORSI_SEGUITI = {
    "69e7cdf54fadab001ec39e71": "MATHEMATICS",
    "69faf6f054ecaf0019bad032": "MATHEMATICS",
    "69e7cdf64fadab001ec39e75": "ECONOMIC HISTORY",
    "69e7cdf44fadab001ec39e69": "DIGITAL SKILLS LAB",
    "69faf6ed54ecaf0019bad01a": "DIGITAL SKILLS LAB",
    "69e7cdf54fadab001ec39e6f": "PRINCIPLES OF MANAGEMENT",
    "69e7cdf54fadab001ec39e73": "EUROPEAN AND ITALIAN PUBLIC LAW",
    "69e7cdf44fadab001ec39e6b": "MICROECONOMICS",
    "69faf6f654ecaf0019bad060": "MICROECONOMICS",
    "69e7cdf74fadab001ec39e7d": "FINANCIAL ACCOUNTING",
    "69e7cdf64fadab001ec39e79": "FRENCH LANGUAGE",
}


@dataclass(frozen=True)
class Lezione:
    id: str
    materia: str
    tipo: str
    data_inizio: str  # ISO-8601 UTC normalizzato (es. 2026-12-23T08:00:00Z)
    data_fine: str    # ISO-8601 UTC normalizzato
    aula: str
    docenti: str
    note: str = ""
    link_online: str = ""

    def content_key(self) -> tuple:
        return (
            self.materia,
            self.tipo,
            self.data_inizio,
            self.data_fine,
            self.aula,
            self.docenti,
            self.note,
            self.link_online,
        )


@dataclass(frozen=True)
class Notifica:
    titolo: str
    messaggio: str
    tags: tuple[str, ...] = ()
    priorita: int = 3


def escape_ics(text: str) -> str:
    """Escapa i caratteri speciali secondo lo standard RFC 5545."""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def parse_iso_utc(iso_str: str) -> datetime:
    """Parsa un timestamp ISO-8601 e lo converte in datetime aware UTC."""
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ROME_TZ)
    return dt.astimezone(timezone.utc)


def normalize_iso_utc(iso_str: str) -> str:
    """Normalizza un timestamp ISO-8601 in formato UTC consistente."""
    return parse_iso_utc(iso_str).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_ics_datetime(iso_str: str) -> str:
    """Converte un timestamp ISO-8601 in formato UTC iCalendar (YYYYMMDDTHHMMSSZ)."""
    return parse_iso_utc(iso_str).strftime("%Y%m%dT%H%M%SZ")


def format_rome_range(data_inizio_iso: str, data_fine_iso: str) -> tuple[str, str, str]:
    """Restituisce (data_it, ora_inizio, ora_fine) in ora locale italiana (Europe/Rome)."""
    start_rome = parse_iso_utc(data_inizio_iso).astimezone(ROME_TZ)
    end_rome = parse_iso_utc(data_fine_iso).astimezone(ROME_TZ)
    giorni = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]
    giorno_str = f"{giorni[start_rome.weekday()]} {start_rome.strftime('%d/%m/%Y')}"
    ora_inizio = start_rome.strftime("%H:%M")
    ora_fine = end_rome.strftime("%H:%M")
    return giorno_str, ora_inizio, ora_fine


def fetch_impegni(data_inizio: datetime, data_fine: datetime) -> list[dict]:
    """Interroga l'API Cineca AgendaWeb per ottenere gli impegni in un singolo intervallo."""
    start_rome = (
        data_inizio.replace(tzinfo=ROME_TZ)
        if data_inizio.tzinfo is None
        else data_inizio.astimezone(ROME_TZ)
    ).replace(hour=0, minute=0, second=0, microsecond=0)
    end_rome = (
        data_fine.replace(tzinfo=ROME_TZ)
        if data_fine.tzinfo is None
        else data_fine.astimezone(ROME_TZ)
    ).replace(hour=23, minute=59, second=59, microsecond=0)

    params = {
        "ricerca": "attivitaDidattica",
        "corso": CORSO_ID,
        "annoAccademico": ANNO_ACCADEMICO_ID,
        "annoCorso": ANNO_CORSO,
        "dataInizio": start_rome.isoformat(),
        "dataFine": end_rome.isoformat(),
    }
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "it",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"Risposta API Cineca inattesa: atteso list, ricevuto {type(data).__name__}")
        return data


def fetch_impegni_chunked(data_inizio: datetime, data_fine: datetime) -> list[dict]:
    """
    Scarica gli impegni suddividendo l'intervallo in blocchi da CHUNK_DAYS giorni
    per evitare il limite massimo di 150 risultati per richiesta dell'API Cineca.
    """
    impegni_by_id: dict[str, dict] = {}
    ordine_chiavi: list[str] = []

    cur = data_inizio.date() if isinstance(data_inizio, datetime) else data_inizio
    end = data_fine.date() if isinstance(data_fine, datetime) else data_fine

    while cur <= end:
        chunk_end = min(cur + timedelta(days=CHUNK_DAYS - 1), end)
        chunk = fetch_impegni(
            datetime.combine(cur, datetime.min.time(), tzinfo=ROME_TZ),
            datetime.combine(chunk_end, datetime.max.time().replace(microsecond=0), tzinfo=ROME_TZ),
        )
        for item in chunk:
            item_id = item.get("id")
            if not item_id:
                continue
            if item_id not in impegni_by_id:
                ordine_chiavi.append(item_id)
            impegni_by_id[item_id] = item
        cur = chunk_end + timedelta(days=1)

    return [impegni_by_id[k] for k in ordine_chiavi]


def is_impegno_attivo(item: dict) -> bool:
    """
    Restituisce True solo se l'impegno è attivo/pubblicato.
    Su Cineca gli impegni annullati restano nella risposta con stato == 'A' (o indisponibilita == True).
    """
    if item.get("indisponibilita"):
        return False
    stato = item.get("stato")
    if stato is not None and str(stato).strip().upper() != "P":
        return False
    return True


def _find_matching_dettaglio(item: dict) -> dict | None:
    """Trova il dettaglio didattico corrispondente a uno dei corsi seguiti."""
    evento = item.get("evento") or {}
    dettagli = evento.get("dettagliDidattici") or []
    # 1. Cerca corrispondenza esatta sul codice del corso seguito (preferendo il nostro CORSO_ID)
    fallback_match = None
    for det in dettagli:
        if not isinstance(det, dict):
            continue
        codice = (det.get("codice") or det.get("codiceAF") or "").strip()
        if codice in CODICI_CORSI_SEGUITI:
            if det.get("corsoId") == CORSO_ID:
                return det
            if fallback_match is None:
                fallback_match = det
    if fallback_match is not None:
        return fallback_match
    # 2. Altrimenti restituisce il dettaglio del nostro CORSO_ID o il primo disponibile
    for det in dettagli:
        if isinstance(det, dict) and det.get("corsoId") == CORSO_ID:
            return det
    if dettagli and isinstance(dettagli[0], dict):
        return dettagli[0]
    return None


def is_corso_seguito(item: dict) -> bool:
    """Verifica se l'impegno appartiene a uno dei corsi seguiti (Lezioni, Esercitazioni, Laboratori)."""
    evento = item.get("evento") or {}
    dettagli = evento.get("dettagliDidattici") or []
    for det in dettagli:
        if not isinstance(det, dict):
            continue
        codice = (det.get("codice") or det.get("codiceAF") or "").strip()
        if codice in CODICI_CORSI_SEGUITI:
            return True

    evento_id = item.get("eventoId") or evento.get("id")
    return evento_id in CORSI_SEGUITI


def extract_aule(item: dict) -> str:
    """Estrae l'elenco ordinato e deterministico delle aule (o 'Online' per teledidattica)."""
    aule = item.get("aule") or []
    risultati = []
    for aula in aule:
        if isinstance(aula, dict):
            nome = (aula.get("descrizione") or aula.get("nome") or "").strip()
            edificio = aula.get("edificio")
            if isinstance(edificio, dict):
                ed_nome = (edificio.get("descrizione") or edificio.get("nome") or "").strip()
                if ed_nome and ed_nome not in nome:
                    nome = f"{nome} - {ed_nome}" if nome else ed_nome
            if nome and nome not in risultati:
                risultati.append(nome)
    if risultati:
        risultati.sort()
        return ", ".join(risultati)
    if item.get("teledidattica"):
        return "Online"
    return ""


def extract_docenti(item: dict) -> str:
    """Estrae l'elenco ordinato dei docenti dall'impegno."""
    docenti = item.get("docenti") or []
    risultati = []
    for doc in docenti:
        if isinstance(doc, dict):
            cognome = (doc.get("cognome") or "").strip()
            nome = (doc.get("nome") or "").strip()
            full = f"{cognome} {nome}".strip()
            if full and full not in risultati:
                risultati.append(full)
    risultati.sort()
    return ", ".join(risultati)


def extract_nome_corso(item: dict) -> str:
    """Estrae il nome del corso dall'impegno o usa il fallback."""
    det = _find_matching_dettaglio(item)
    if det:
        codice = (det.get("codice") or det.get("codiceAF") or "").strip()
        nome = (det.get("nome_EN") or det.get("nome") or det.get("descrizione") or "").strip()
        if nome:
            return nome
        if codice in CODICI_CORSI_SEGUITI:
            return CODICI_CORSI_SEGUITI[codice]

    evento = item.get("evento") or {}
    evento_id = item.get("eventoId") or evento.get("id")
    return CORSI_SEGUITI.get(evento_id, "Lezione")


def extract_tipo_attivita(item: dict) -> str:
    """Estrae il tipo di attività (es. Lezione, Esercitazione, Laboratorio)."""
    evento = item.get("evento") or {}
    tipo = evento.get("tipoAttivita")
    if isinstance(tipo, dict):
        desc = (tipo.get("descrizione") or "").strip()
        if desc:
            return desc
        codice = (tipo.get("codice") or "").strip().upper()
        mappa = {"LEZ": "Lezione", "ESE": "Esercitazione", "LAB": "Laboratorio"}
        if codice in mappa:
            return mappa[codice]
    elif isinstance(tipo, str) and tipo.strip():
        return tipo.strip()
    return "Lezione"


def parse_lezioni(impegni: list[dict]) -> dict[str, Lezione]:
    """Converte gli impegni Cineca attivi dei corsi seguiti in una mappa id -> Lezione."""
    lezioni: dict[str, Lezione] = {}
    for item in impegni:
        if not is_impegno_attivo(item):
            continue
        if not is_corso_seguito(item):
            continue

        data_inizio = item.get("dataInizio")
        data_fine = item.get("dataFine")
        if not data_inizio or not data_fine:
            continue

        evento_id = item.get("eventoId") or (item.get("evento") or {}).get("id") or ""
        imp_id = str(item.get("id") or evento_id).strip()
        if not imp_id:
            continue

        lezioni[imp_id] = Lezione(
            id=imp_id,
            materia=extract_nome_corso(item),
            tipo=extract_tipo_attivita(item),
            data_inizio=normalize_iso_utc(data_inizio),
            data_fine=normalize_iso_utc(data_fine),
            aula=extract_aule(item),
            docenti=extract_docenti(item),
            note=(item.get("notePubbliche") or "").strip(),
            link_online=(item.get("linkTeledidattica") or "").strip(),
        )
    return lezioni


def load_state(path: str = STATE_FILE) -> tuple[dict[str, Lezione], dict[str, dict]] | None:
    """
    Carica lo stato precedente dal file JSON.
    Restituisce None se il file non esiste (primo avvio / bootstrap).
    """
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    lezioni: dict[str, Lezione] = {}
    meta: dict[str, dict] = {}
    for imp_id, entry in (raw.get("lezioni") or {}).items():
        lezioni[imp_id] = Lezione(
            id=imp_id,
            materia=entry["materia"],
            tipo=entry.get("tipo", "Lezione"),
            data_inizio=entry["data_inizio"],
            data_fine=entry["data_fine"],
            aula=entry.get("aula", ""),
            docenti=entry.get("docenti", ""),
            note=entry.get("note", ""),
            link_online=entry.get("link_online", ""),
        )
        meta[imp_id] = {
            "sequence": int(entry.get("sequence", 0)),
            "dtstamp": entry.get("dtstamp", ""),
        }
    return lezioni, meta


def save_state(
    lezioni: dict[str, Lezione],
    meta: dict[str, dict],
    path: str = STATE_FILE,
) -> None:
    """Salva lo stato corrente delle lezioni (con sequence e dtstamp per iCalendar)."""
    payload = {
        "version": 1,
        "lezioni": {},
    }
    for imp_id in sorted(lezioni.keys()):
        lez = lezioni[imp_id]
        entry = asdict(lez)
        entry_meta = meta.get(imp_id, {})
        entry["sequence"] = int(entry_meta.get("sequence", 0))
        entry["dtstamp"] = entry_meta.get("dtstamp", "")
        payload["lezioni"][imp_id] = entry

    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def compute_metadata(
    old_lezioni: dict[str, Lezione],
    old_meta: dict[str, dict],
    new_lezioni: dict[str, Lezione],
    now_utc: datetime,
) -> dict[str, dict]:
    """
    Calcola SEQUENCE e DTSTAMP stabili per ogni lezione:
    - se la lezione è invariata, mantiene SEQUENCE e DTSTAMP (niente diff inutili)
    - se è stata modificata, incrementa SEQUENCE e aggiorna DTSTAMP (così Apple Calendar la aggiorna)
    - se è nuova, imposta SEQUENCE=0 e DTSTAMP corrente
    """
    now_stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    new_meta: dict[str, dict] = {}
    for imp_id, new_lez in new_lezioni.items():
        if imp_id in old_lezioni:
            prev_meta = old_meta.get(imp_id, {})
            prev_seq = int(prev_meta.get("sequence", 0))
            prev_stamp = prev_meta.get("dtstamp") or now_stamp
            if old_lezioni[imp_id].content_key() == new_lez.content_key():
                new_meta[imp_id] = {"sequence": prev_seq, "dtstamp": prev_stamp}
            else:
                new_meta[imp_id] = {"sequence": prev_seq + 1, "dtstamp": now_stamp}
        else:
            new_meta[imp_id] = {"sequence": 0, "dtstamp": now_stamp}
    return new_meta


def _notifica_annullamento(lez: Lezione) -> Notifica:
    giorno, inizio, fine = format_rome_range(lez.data_inizio, lez.data_fine)
    return Notifica(
        titolo=f"annullamento {lez.materia}",
        messaggio=f"Data: {giorno}\nOrario: {inizio} - {fine}",
        tags=("x", "calendar"),
        priorita=4,
    )


def _notifica_aggiunta(lez: Lezione) -> Notifica:
    giorno, inizio, fine = format_rome_range(lez.data_inizio, lez.data_fine)
    righe = [
        f"Tipo: {lez.tipo}",
        f"Data: {giorno}",
        f"Orario: {inizio} - {fine}",
    ]
    if lez.aula:
        righe.append(f"Aula: {lez.aula}")
    return Notifica(
        titolo=f"aggiunta {lez.materia}",
        messaggio="\n".join(righe),
        tags=("heavy_plus_sign", "calendar"),
        priorita=3,
    )


def _notifica_modifica_aula(lez: Lezione) -> Notifica:
    giorno, inizio, fine = format_rome_range(lez.data_inizio, lez.data_fine)
    nuova_aula = lez.aula if lez.aula else "Da definire"
    return Notifica(
        titolo=f"modifica aula {lez.materia}",
        messaggio=f"Nuova aula: {nuova_aula}\nData: {giorno}\nOrario: {inizio} - {fine}",
        tags=("round_pushpin", "calendar"),
        priorita=4,
    )


def compute_notifications(
    old_lezioni: dict[str, Lezione],
    new_lezioni: dict[str, Lezione],
    now_utc: datetime,
) -> list[Notifica]:
    """
    Calcola le notifiche push da inviare confrontando stato precedente e nuovo.
    Ignora le lezioni già terminate (data_fine <= now_utc) per evitare falsi
    annullamenti quando scorre la finestra temporale a mezzanotte.

    Tipi di notifica supportati:
    1. "annullamento NOME_MATERIA" -> data, ora inizio e fine della lezione annullata
    2. "aggiunta NOME_MATERIA"     -> tipo, data, ora inizio e fine (e aula)
    3. "modifica aula NOME_MATERIA"-> nuova aula, data, ora inizio e fine

    Spostamenti di orario/giorno o cambi di tipo sullo stesso ID vengono gestiti
    come annullamento della vecchia lezione + aggiunta della nuova.
    """
    notifiche: list[Notifica] = []
    oggi_roma = now_utc.astimezone(ROME_TZ).date()

    def is_rilevante(lez: Lezione) -> bool:
        end_utc = parse_iso_utc(lez.data_fine)
        start_roma_date = parse_iso_utc(lez.data_inizio).astimezone(ROME_TZ).date()
        return end_utc > now_utc and start_roma_date >= oggi_roma

    # 1. Annullamenti (presenti prima, sparite o annullate ora)
    removed_ids = sorted(
        set(old_lezioni.keys()) - set(new_lezioni.keys()),
        key=lambda k: (old_lezioni[k].data_inizio, k),
    )
    for imp_id in removed_ids:
        old_lez = old_lezioni[imp_id]
        if is_rilevante(old_lez):
            notifiche.append(_notifica_annullamento(old_lez))

    # 2. Aggiunte (nuovi ID)
    added_ids = sorted(
        set(new_lezioni.keys()) - set(old_lezioni.keys()),
        key=lambda k: (new_lezioni[k].data_inizio, k),
    )
    for imp_id in added_ids:
        new_lez = new_lezioni[imp_id]
        if is_rilevante(new_lez):
            notifiche.append(_notifica_aggiunta(new_lez))

    # 3. Modifiche sullo stesso ID
    common_ids = sorted(
        set(old_lezioni.keys()) & set(new_lezioni.keys()),
        key=lambda k: (new_lezioni[k].data_inizio, k),
    )
    for imp_id in common_ids:
        old_lez = old_lezioni[imp_id]
        new_lez = new_lezioni[imp_id]
        if not (is_rilevante(old_lez) or is_rilevante(new_lez)):
            continue

        orario_cambiato = (
            old_lez.data_inizio != new_lez.data_inizio
            or old_lez.data_fine != new_lez.data_fine
        )
        tipo_cambiato = old_lez.tipo != new_lez.tipo
        materia_cambiata = old_lez.materia != new_lez.materia
        aula_cambiata = old_lez.aula != new_lez.aula

        if orario_cambiato or tipo_cambiato or materia_cambiata:
            # Spostamento orario/giorno o cambio tipo -> annullamento + aggiunta
            if is_rilevante(old_lez):
                notifiche.append(_notifica_annullamento(old_lez))
            if is_rilevante(new_lez):
                notifiche.append(_notifica_aggiunta(new_lez))
        elif aula_cambiata:
            if is_rilevante(new_lez):
                notifiche.append(_notifica_modifica_aula(new_lez))

    return notifiche


def send_ntfy_notification(
    notifica: Notifica,
    topic: str,
    server: str = DEFAULT_NTFY_SERVER,
    timeout: int = 15,
) -> None:
    """Invia una singola notifica push via ntfy.sh usando payload JSON UTF-8."""
    url = server.rstrip("/")
    payload = {
        "topic": topic,
        "title": notifica.titolo,
        "message": notifica.messaggio,
        "priority": notifica.priorita,
    }
    if notifica.tags:
        payload["tags"] = list(notifica.tags)

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "orari-universita-sync/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status >= 400:
            raise RuntimeError(f"ntfy.sh ha risposto con status {resp.status}")


def send_notifications(
    notifiche: list[Notifica],
    topic: str,
    server: str = DEFAULT_NTFY_SERVER,
    delay_seconds: float = 0.2,
) -> int:
    """Invia tutte le notifiche push via ntfy.sh. Restituisce il numero di invii riusciti."""
    if not notifiche:
        return 0
    if not topic:
        print(
            f"[AVVISO] {len(notifiche)} notifiche rilevate ma NTFY_TOPIC non configurato; invio saltato."
        )
        return 0

    inviate = 0
    for idx, notifica in enumerate(notifiche):
        try:
            send_ntfy_notification(notifica, topic=topic, server=server)
            inviate += 1
            print(f"[ntfy] Inviata: {notifica.titolo}")
        except (urllib.error.URLError, RuntimeError, OSError) as exc:
            print(f"[ERRORE ntfy] Invio fallito per '{notifica.titolo}': {exc}", file=sys.stderr)
        if delay_seconds > 0 and idx < len(notifiche) - 1:
            time.sleep(delay_seconds)
    return inviate


def build_ics_from_lezioni(
    lezioni: dict[str, Lezione],
    meta: dict[str, dict] | None = None,
    now_utc: datetime | None = None,
) -> str:
    """Genera il contenuto del file orari.ics in formato RFC 5545 ottimizzato per Apple Calendar."""
    default_stamp = (now_utc or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//orari-universita//aggiorna_orari//IT",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Orari Università",
        "X-WR-TIMEZONE:Europe/Rome",
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]

    lezioni_ordinate = sorted(
        lezioni.values(),
        key=lambda x: (x.data_inizio, x.id),
    )

    for lez in lezioni_ordinate:
        entry_meta = (meta or {}).get(lez.id, {})
        sequence = int(entry_meta.get("sequence", 0))
        dtstamp = entry_meta.get("dtstamp") or default_stamp

        uid = f"{lez.id}@unibs-orari"
        summary = f"{lez.materia} ({lez.tipo})" if lez.tipo else lez.materia

        desc_parts = [f"Tipo: {lez.tipo}"]
        if lez.docenti:
            desc_parts.append(f"Docente: {lez.docenti}")
        if lez.note:
            desc_parts.append(f"Note: {lez.note}")
        if lez.link_online:
            desc_parts.append(f"Link: {lez.link_online}")
        description = "\n".join(desc_parts)

        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{escape_ics(uid)}")
        lines.append(f"DTSTAMP:{dtstamp}")
        lines.append(f"LAST-MODIFIED:{dtstamp}")
        lines.append(f"SEQUENCE:{sequence}")
        lines.append(f"DTSTART:{format_ics_datetime(lez.data_inizio)}")
        lines.append(f"DTEND:{format_ics_datetime(lez.data_fine)}")
        lines.append(f"SUMMARY:{escape_ics(summary)}")
        lines.append(f"CATEGORIES:{escape_ics(lez.tipo)}")
        if lez.aula:
            lines.append(f"LOCATION:{escape_ics(lez.aula)}")
        if description:
            lines.append(f"DESCRIPTION:{escape_ics(description)}")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def build_ics(impegni: list[dict]) -> str:
    """Compatibilità: genera orari.ics direttamente da una lista grezza di impegni Cineca."""
    lezioni = parse_lezioni(impegni)
    return build_ics_from_lezioni(lezioni)


def _applica_simulazione_test_e2e(impegni: list[dict]) -> list[dict]:
    """[TEST E2E TEMPORANEO] Simula 3 edge case reali sulla risposta Cineca."""
    risultato = []
    for item in impegni:
        copia = json.loads(json.dumps(item))
        imp_id = copia.get("id")
        if imp_id == "6ae9b789f488cc0014c6e7e4":
            # Edge case 1: spostamento mattina -> pomeriggio + cambio aula insieme (stesso ID)
            copia["dataInizio"] = "2027-01-08T14:00:00.000Z"  # 15:00 CET
            copia["dataFine"] = "2027-01-08T16:15:00.000Z"    # 17:15 CET
            copia["aule"] = [{"descrizione": "Aula TEST-99"}]
        elif imp_id == "6a3ba554c1a33b00c2771dbe":
            # Edge case 2: passaggio ad aula Online (teledidattica=True, aule=[])
            copia["aule"] = []
            copia["teledidattica"] = True
            copia["linkTeledidattica"] = "https://meet.unibs.it/test-e2e"
        risultato.append(copia)

    # Edge case 3: nuova Esercitazione domani con eventoId sconosciuto (riconosciuta via codice ECO0069)
    risultato.append(
        {
            "id": "test-e2e-20261218",
            "eventoId": "test-evento-id-sconosciuto",
            "dataInizio": "2026-12-18T09:00:00.000Z",  # 10:00 CET
            "dataFine": "2026-12-18T11:00:00.000Z",    # 12:00 CET
            "stato": "P",
            "indisponibilita": False,
            "aule": [{"descrizione": "Aula TEST-LAB"}],
            "docenti": [{"cognome": "TEST", "nome": "Simulazione"}],
            "notePubbliche": "Test E2E temporaneo",
            "evento": {
                "id": "test-evento-id-sconosciuto",
                "dettagliDidattici": [
                    {
                        "codice": "ECO0069",
                        "codiceAF": "ECO0069",
                        "nome": "MATHEMATICS",
                        "nome_EN": "MATHEMATICS",
                        "corsoId": CORSO_ID,
                    }
                ],
                "tipoAttivita": {
                    "codice": "ESE",
                    "descrizione": "Esercitazione",
                },
            },
        }
    )
    return risultato


def main(now_utc: datetime | None = None) -> list[Notifica]:
    if "--test-notifica" in sys.argv:
        topic = os.environ.get("NTFY_TOPIC", "").strip()
        server = os.environ.get("NTFY_SERVER", DEFAULT_NTFY_SERVER).strip() or DEFAULT_NTFY_SERVER
        if not topic:
            print("Errore: imposta la variabile d'ambiente NTFY_TOPIC prima di testare.", file=sys.stderr)
            sys.exit(1)
        test_n = Notifica(
            titolo="aggiunta TEST ORARI",
            messaggio="Tipo: Lezione\nData: Test configurazione\nOrario: 09:00 - 11:00",
            tags=("white_check_mark", "calendar"),
            priorita=3,
        )
        send_ntfy_notification(test_n, topic=topic, server=server)
        print(f"Notifica di test inviata al topic '{topic}' su {server}.")
        return [test_n]

    now_utc = now_utc or datetime.now(timezone.utc)
    oggi_roma = now_utc.astimezone(ROME_TZ).date()
    data_inizio = datetime.combine(oggi_roma, datetime.min.time(), tzinfo=ROME_TZ)
    data_fine = FINE_PERIODO.replace(tzinfo=ROME_TZ)

    impegni = _applica_simulazione_test_e2e(fetch_impegni_chunked(data_inizio, data_fine))
    new_lezioni = parse_lezioni(impegni)

    loaded = load_state(STATE_FILE)
    is_bootstrap = loaded is None
    old_lezioni, old_meta = loaded if loaded is not None else ({}, {})

    new_meta = compute_metadata(old_lezioni, old_meta, new_lezioni, now_utc)
    notifiche = [] if is_bootstrap else compute_notifications(old_lezioni, new_lezioni, now_utc)

    ics_content = build_ics_from_lezioni(new_lezioni, new_meta, now_utc)

    ics_changed = True
    if os.path.exists(ICS_FILE):
        with open(ICS_FILE, "r", encoding="utf-8") as f:
            if f.read() == ics_content:
                ics_changed = False

    if ics_changed:
        with open(ICS_FILE, "w", encoding="utf-8", newline="") as f:
            f.write(ics_content)

    state_changed = is_bootstrap or (old_lezioni != new_lezioni) or (old_meta != new_meta)
    if state_changed:
        save_state(new_lezioni, new_meta, STATE_FILE)

    if is_bootstrap:
        print(
            f"Bootstrap iniziale completato: {len(impegni)} impegni scaricati, "
            f"{len(new_lezioni)} lezioni attive salvate (nessuna notifica inviata al primo avvio)."
        )
    else:
        print(
            f"Scaricati {len(impegni)} impegni totali, {len(new_lezioni)} attivi per i corsi seguiti. "
            f"Variazioni rilevate: {len(notifiche)}."
        )
        topic = os.environ.get("NTFY_TOPIC", "").strip()
        server = os.environ.get("NTFY_SERVER", DEFAULT_NTFY_SERVER).strip() or DEFAULT_NTFY_SERVER
        send_notifications(notifiche, topic=topic, server=server)

    return notifiche


if __name__ == "__main__":
    main()
