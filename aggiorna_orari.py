import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API_URL = "https://unibs-public.prod.up.cineca.it/api/Impegni/getImpegniPublic"
CORSO_ID = "67325b3cfbdc9e001eb3290e"
ANNO_ACCADEMICO_ID = "65aa44f34b1d790019440311"
ANNO_CORSO = "1"

# Corsi seguiti (eventoId -> nome leggibile di fallback)
CORSI_SEGUITI = {
    "69e7cdf54fadab001ec39e71": "MATHEMATICS",
    "69e7cdf64fadab001ec39e75": "ECONOMIC HISTORY",
    "69e7cdf44fadab001ec39e69": "DIGITAL SKILLS LAB",
    "69e7cdf54fadab001ec39e6f": "PRINCIPLES OF MANAGEMENT",
    "69e7cdf54fadab001ec39e73": "EUROPEAN AND ITALIAN PUBLIC LAW",
    "69e7cdf44fadab001ec39e6b": "MICROECONOMICS",
    "69e7cdf74fadab001ec39e7d": "FINANCIAL ACCOUNTING",
    "69e7cdf64fadab001ec39e79": "FRENCH LANGUAGE",
}


def escape_ics(text: str) -> str:
    """Escapa i caratteri speciali secondo lo standard RFC 5545."""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def format_ics_datetime(iso_str: str) -> str:
    """Converte un timestamp ISO-8601 in formato UTC iCalendar (YYYYMMDDTHHMMSSZ)."""
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.strftime("%Y%m%dT%H%M%SZ")


def fetch_impegni(data_inizio: datetime, data_fine: datetime) -> list[dict]:
    """Interroga l'API Cineca AgendaWeb per ottenere gli impegni nell'intervallo."""
    params = {
        "ricerca": "attivitaDidattica",
        "corso": CORSO_ID,
        "annoAccademico": ANNO_ACCADEMICO_ID,
        "annoCorso": ANNO_CORSO,
        "dataInizio": data_inizio.strftime("%Y-%m-%dT00:00:00+01:00"),
        "dataFine": data_fine.strftime("%Y-%m-%dT23:59:59+01:00"),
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
        return json.loads(resp.read().decode("utf-8"))


def extract_aule(item: dict) -> str:
    """Estrae l'elenco delle aule (con eventuale edificio) dall'impegno."""
    aule = item.get("aule") or []
    risultati = []
    for aula in aule:
        if isinstance(aula, dict):
            nome = aula.get("descrizione") or aula.get("nome") or ""
            edificio = aula.get("edificio")
            if isinstance(edificio, dict):
                ed_nome = edificio.get("descrizione") or edificio.get("nome") or ""
                if ed_nome and ed_nome not in nome:
                    nome = f"{nome} - {ed_nome}" if nome else ed_nome
            if nome:
                risultati.append(nome)
    return ", ".join(risultati)


def extract_docenti(item: dict) -> str:
    """Estrae l'elenco dei docenti dall'impegno."""
    docenti = item.get("docenti") or []
    risultati = []
    for doc in docenti:
        if isinstance(doc, dict):
            cognome = (doc.get("cognome") or "").strip()
            nome = (doc.get("nome") or "").strip()
            full = f"{cognome} {nome}".strip()
            if full:
                risultati.append(full)
    return ", ".join(risultati)


def extract_nome_corso(item: dict, evento_id: str) -> str:
    """Estrae il nome del corso dall'impegno o usa il fallback."""
    evento = item.get("evento") or {}
    dettagli = evento.get("dettagliDidattici") or []
    if dettagli and isinstance(dettagli[0], dict):
        nome = dettagli[0].get("nome_EN") or dettagli[0].get("nome") or dettagli[0].get("descrizione")
        if nome:
            return nome
    return CORSI_SEGUITI.get(evento_id, "Lezione")


def build_ics(impegni: list[dict]) -> str:
    """Genera il contenuto del file orari.ics in formato standard iCalendar."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//orari-universita//aggiorna_orari//IT",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]

    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    # Ordina gli eventi per data di inizio e id per avere un output deterministico
    impegni_ordinati = sorted(
        impegni,
        key=lambda x: (x.get("dataInizio", ""), x.get("id", "")),
    )

    for item in impegni_ordinati:
        evento_id = item.get("eventoId") or (item.get("evento") or {}).get("id")
        if evento_id not in CORSI_SEGUITI:
            continue

        data_inizio = item.get("dataInizio")
        data_fine = item.get("dataFine")
        if not data_inizio or not data_fine:
            continue

        uid = f"{item.get('id', evento_id)}@unibs-orari"
        summary = extract_nome_corso(item, evento_id)
        location = extract_aule(item)
        docenti = extract_docenti(item)

        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{escape_ics(uid)}")
        lines.append(f"DTSTAMP:{dtstamp}")
        lines.append(f"DTSTART:{format_ics_datetime(data_inizio)}")
        lines.append(f"DTEND:{format_ics_datetime(data_fine)}")
        lines.append(f"SUMMARY:{escape_ics(summary)}")
        if location:
            lines.append(f"LOCATION:{escape_ics(location)}")
        if docenti:
            lines.append(f"DESCRIPTION:{escape_ics('Docente: ' + docenti)}")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def main() -> None:
    oggi = datetime.now(timezone.utc).date()
    data_inizio = datetime.combine(oggi, datetime.min.time())
    data_fine = datetime(2027, 6, 30, 23, 59, 59)

    impegni = fetch_impegni(data_inizio, data_fine)
    ics_content = build_ics(impegni)

    with open("orari.ics", "w", encoding="utf-8", newline="") as f:
        f.write(ics_content)

    filtrati = [
        i for i in impegni
        if (i.get("eventoId") or (i.get("evento") or {}).get("id")) in CORSI_SEGUITI
    ]
    print(f"Scaricati {len(impegni)} impegni totali, {len(filtrati)} per i corsi seguiti.")


if __name__ == "__main__":
    main()
