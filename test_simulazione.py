from __future__ import annotations

import json
import os
import tempfile
import urllib.error
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import aggiorna_orari

# ID reali da CORSI_SEGUITI / CODICI_CORSI_SEGUITI
ID_MATH = "69e7cdf54fadab001ec39e71"
ID_MATH_ESE_NUOVO = "999999999999999999999999"  # Nuovo eventoId sconosciuto ma codice ECO0069
ID_HISTORY = "69e7cdf64fadab001ec39e75"
ID_MANAGEMENT = "69e7cdf54fadab001ec39e6f"
ID_FRENCH = "69e7cdf64fadab001ec39e79"
ID_ESCLUSO = "69e7cdf54fadab001ec39e6d"  # German Language (non seguito)

NOW_DEC17 = datetime(2026, 12, 17, 15, 0, 0, tzinfo=timezone.utc)


def make_impegno(
    imp_id: str,
    evento_id: str,
    nome_corso: str,
    data_inizio: str,
    data_fine: str,
    aule: list[dict] | str | None = "Aula B7",
    docente_cognome: str = "ROSSI",
    docente_nome: str = "Mario",
    stato: str = "P",
    indisponibilita: bool = False,
    tipo_codice: str = "LEZ",
    tipo_descrizione: str = "Lezione",
    codice_corso: str | None = None,
    teledidattica: bool = False,
    link_teledidattica: str | None = None,
    note_pubbliche: str | None = None,
    extra_dettagli: list[dict] | None = None,
) -> dict:
    if isinstance(aule, str):
        aule_list = [{"descrizione": aule}] if aule else []
    elif aule is None:
        aule_list = []
    else:
        aule_list = aule

    dettaglio = {
        "nome": nome_corso,
        "nome_EN": nome_corso,
        "corsoId": aggiorna_orari.CORSO_ID,
    }
    if codice_corso:
        dettaglio["codice"] = codice_corso
        dettaglio["codiceAF"] = codice_corso

    dettagli = [dettaglio]
    if extra_dettagli:
        dettagli = extra_dettagli + dettagli

    item = {
        "id": imp_id,
        "eventoId": evento_id,
        "dataInizio": data_inizio,
        "dataFine": data_fine,
        "stato": stato,
        "indisponibilita": indisponibilita,
        "aule": aule_list,
        "docenti": [{"cognome": docente_cognome, "nome": docente_nome}],
        "evento": {
            "id": evento_id,
            "dettagliDidattici": dettagli,
            "tipoAttivita": {
                "codice": tipo_codice,
                "descrizione": tipo_descrizione,
            },
        },
    }
    if teledidattica:
        item["teledidattica"] = True
    if link_teledidattica:
        item["linkTeledidattica"] = link_teledidattica
    if note_pubbliche:
        item["notePubbliche"] = note_pubbliche
    return item


def run_sync(impegni: list[dict], now_utc: datetime = NOW_DEC17, topic: str = "test-topic") -> tuple[str, list[aggiorna_orari.Notifica]]:
    inviate: list[aggiorna_orari.Notifica] = []

    def fake_send(notifica: aggiorna_orari.Notifica, topic: str, server: str = "", timeout: int = 15) -> None:
        inviate.append(notifica)

    with patch.dict(os.environ, {"NTFY_TOPIC": topic}), \
         patch("aggiorna_orari.fetch_impegni_chunked", return_value=impegni), \
         patch("aggiorna_orari.send_ntfy_notification", side_effect=fake_send), \
         patch("aggiorna_orari.time.sleep"):
        aggiorna_orari.main(now_utc=now_utc)

    with open(aggiorna_orari.ICS_FILE, "r", encoding="utf-8") as f:
        ics = f.read()
    return ics, inviate


def test_bootstrap_e_idempotenza() -> None:
    """1-2. Primo avvio silenzioso (no spam) e nessuna riscrittura se non cambia nulla."""
    risposta = [
        make_impegno(
            "imp-23dic",
            ID_MANAGEMENT,
            "PRINCIPLES OF MANAGEMENT",
            "2026-12-23T08:00:00.000Z",  # 09:00 CET
            "2026-12-23T10:15:00.000Z",  # 11:15 CET
            aule=[{"descrizione": "Aula Magna", "edificio": {"descrizione": "S. Chiara"}}],
            docente_cognome="GASBARRO",
            docente_nome="Federica",
            codice_corso="ECO0071",
        ),
        make_impegno(
            "imp-escluso",
            ID_ESCLUSO,
            "GERMAN LANGUAGE",
            "2026-12-23T12:00:00.000Z",
            "2026-12-23T14:00:00.000Z",
            codice_corso="ECO0067",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)
            ics_1, notif_1 = run_sync(risposta, now_utc=NOW_DEC17)
            assert notif_1 == [], f"Al bootstrap non devono partire notifiche, ricevute: {notif_1}"
            assert "UID:imp-23dic@unibs-orari" in ics_1
            assert "SUMMARY:PRINCIPLES OF MANAGEMENT (Lezione)" in ics_1
            assert "CATEGORIES:Lezione" in ics_1
            assert "SEQUENCE:0" in ics_1
            assert "GERMAN LANGUAGE" not in ics_1
            assert "X-WR-CALNAME:Orari Università" in ics_1
            assert "X-PUBLISHED-TTL:PT1H" in ics_1

            # Seconda run 1 ora dopo senza variazioni: ICS identico byte per byte e 0 notifiche
            ics_2, notif_2 = run_sync(
                risposta,
                now_utc=datetime(2026, 12, 17, 16, 0, 0, tzinfo=timezone.utc),
            )
            assert notif_2 == []
            assert ics_2 == ics_1, "DTSTAMP non dovrebbe cambiare se gli eventi sono invariati"
        finally:
            os.chdir(orig_cwd)


def test_annullamento_cineca_stato_A_e_riattivazione() -> None:
    """3-5. Annullamento tramite stato='A' (caso reale 23 dicembre), indisponibilita=True e riattivazione."""
    base = [
        make_impegno(
            "imp-23dic",
            ID_MANAGEMENT,
            "PRINCIPLES OF MANAGEMENT",
            "2026-12-23T08:00:00.000Z",  # 09:00 - 11:15 ora italiana
            "2026-12-23T10:15:00.000Z",
            aule="Aula Magna Santa Chiara",
            codice_corso="ECO0071",
            stato="P",
        ),
        make_impegno(
            "imp-math",
            ID_MATH,
            "MATHEMATICS",
            "2027-01-07T10:15:00.000Z",  # 11:15 - 13:30 ora italiana
            "2027-01-07T12:30:00.000Z",
            aule="Aula B7",
            codice_corso="ECO0069",
            stato="P",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)
            run_sync(base)

            # Cineca marca il 23 dicembre come stato='A' e imp-math come indisponibilita=True
            annullate = [
                {**base[0], "stato": "A"},
                {**base[1], "indisponibilita": True},
            ]
            ics_ann, notif_ann = run_sync(annullate)

            assert "UID:imp-23dic@unibs-orari" not in ics_ann
            assert "UID:imp-math@unibs-orari" not in ics_ann
            assert len(notif_ann) == 2

            assert notif_ann[0].titolo == "annullamento PRINCIPLES OF MANAGEMENT"
            assert "23/12/2026" in notif_ann[0].messaggio
            assert "09:00 - 11:15" in notif_ann[0].messaggio

            assert notif_ann[1].titolo == "annullamento MATHEMATICS"
            assert "07/01/2027" in notif_ann[1].messaggio
            assert "11:15 - 13:30" in notif_ann[1].messaggio

            # Riattivazione della lezione di Mathematics (torna stato='P' e indisponibilita=False)
            riattivata = [
                {**base[0], "stato": "A"},
                base[1],
            ]
            ics_riatt, notif_riatt = run_sync(riattivata)
            assert "UID:imp-math@unibs-orari" in ics_riatt
            assert len(notif_riatt) == 1
            assert notif_riatt[0].titolo == "aggiunta MATHEMATICS"
            assert "Tipo: Lezione" in notif_riatt[0].messaggio
            assert "11:15 - 13:30" in notif_riatt[0].messaggio
        finally:
            os.chdir(orig_cwd)


def test_spostamento_mattina_pomeriggio_e_cambio_tipo() -> None:
    """8-10. Spostamento orario (stesso ID) e cambio tipo (Lezione -> Esercitazione) -> annullamento + aggiunta."""
    base = [
        make_impegno(
            "imp-spost",
            ID_MATH,
            "MATHEMATICS",
            "2027-02-01T08:00:00.000Z",  # 09:00 - 11:00
            "2027-02-01T10:00:00.000Z",
            aule="Aula B7",
            codice_corso="ECO0069",
            tipo_codice="LEZ",
            tipo_descrizione="Lezione",
        ),
        make_impegno(
            "imp-tipo",
            ID_HISTORY,
            "ECONOMIC HISTORY",
            "2027-02-02T09:00:00.000Z",  # 10:00 - 12:00
            "2027-02-02T11:00:00.000Z",
            aule="Aula A1",
            codice_corso="ECO0063",
            tipo_codice="LEZ",
            tipo_descrizione="Lezione",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)
            run_sync(base)

            # imp-spost si sposta al pomeriggio (14:30 - 16:30) e cambia anche aula
            # imp-tipo resta allo stesso orario ma diventa Esercitazione
            modificate = [
                make_impegno(
                    "imp-spost",
                    ID_MATH,
                    "MATHEMATICS",
                    "2027-02-01T13:30:00.000Z",  # 14:30 - 16:30
                    "2027-02-01T15:30:00.000Z",
                    aule="Aula C3",
                    codice_corso="ECO0069",
                    tipo_codice="LEZ",
                    tipo_descrizione="Lezione",
                ),
                make_impegno(
                    "imp-tipo",
                    ID_HISTORY,
                    "ECONOMIC HISTORY",
                    "2027-02-02T09:00:00.000Z",
                    "2027-02-02T11:00:00.000Z",
                    aule="Aula A1",
                    codice_corso="ECO0063",
                    tipo_codice="ESE",
                    tipo_descrizione="Esercitazione",
                ),
            ]

            ics, notifiche = run_sync(modificate)

            # Verifica aggiornamento ICS e incremento SEQUENCE per Apple Calendar
            assert "DTSTART:20270201T133000Z" in ics
            assert "LOCATION:Aula C3" in ics
            assert "SUMMARY:ECONOMIC HISTORY (Esercitazione)" in ics
            assert "CATEGORIES:Esercitazione" in ics
            assert ics.count("SEQUENCE:1") == 2

            # Verifica notifiche: 2 per imp-spost (annullamento + aggiunta, NO modifica aula duplicata)
            # + 2 per imp-tipo (annullamento + aggiunta con nuovo tipo Esercitazione)
            assert len(notifiche) == 4

            assert notifiche[0].titolo == "annullamento MATHEMATICS"
            assert "09:00 - 11:00" in notifiche[0].messaggio

            assert notifiche[1].titolo == "aggiunta MATHEMATICS"
            assert "Tipo: Lezione" in notifiche[1].messaggio
            assert "14:30 - 16:30" in notifiche[1].messaggio
            assert "Aula: Aula C3" in notifiche[1].messaggio

            assert notifiche[2].titolo == "annullamento ECONOMIC HISTORY"
            assert "10:00 - 12:00" in notifiche[2].messaggio

            assert notifiche[3].titolo == "aggiunta ECONOMIC HISTORY"
            assert "Tipo: Esercitazione" in notifiche[3].messaggio
            assert "10:00 - 12:00" in notifiche[3].messaggio
        finally:
            os.chdir(orig_cwd)


def test_cambio_aula_online_e_multi_aula() -> None:
    """11-12, 18. Cambio aula, passaggio a Online, ordine multi-aula invertito, cambio solo docente."""
    base = [
        make_impegno(
            "imp-aula",
            ID_MANAGEMENT,
            "PRINCIPLES OF MANAGEMENT",
            "2027-02-10T08:00:00.000Z",  # 09:00 - 11:00
            "2027-02-10T10:00:00.000Z",
            aule="Aula B7",
            codice_corso="ECO0071",
        ),
        make_impegno(
            "imp-multi",
            ID_FRENCH,
            "FRENCH LANGUAGE",
            "2027-02-11T10:00:00.000Z",
            "2027-02-11T12:00:00.000Z",
            aule=[
                {"descrizione": "Aula D1", "edificio": {"descrizione": "Brixia"}},
                {"descrizione": "Aula D3", "edificio": {"descrizione": "Brixia"}},
            ],
            codice_corso="ECO0066",
            extra_dettagli=[{"codice": "750510", "nome_EN": "FRENCH LANGUAGE", "corsoId": "altro"}],
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)
            run_sync(base)

            # 1) imp-aula cambia aula -> Aula Magna
            # 2) imp-multi ha le stesse 2 aule in ordine inverso e cambia solo il docente -> 0 notifiche
            step2 = [
                make_impegno(
                    "imp-aula",
                    ID_MANAGEMENT,
                    "PRINCIPLES OF MANAGEMENT",
                    "2027-02-10T08:00:00.000Z",
                    "2027-02-10T10:00:00.000Z",
                    aule="Aula Magna",
                    codice_corso="ECO0071",
                ),
                make_impegno(
                    "imp-multi",
                    ID_FRENCH,
                    "FRENCH LANGUAGE",
                    "2027-02-11T10:00:00.000Z",
                    "2027-02-11T12:00:00.000Z",
                    aule=[
                        {"descrizione": "Aula D3", "edificio": {"descrizione": "Brixia"}},
                        {"descrizione": "Aula D1", "edificio": {"descrizione": "Brixia"}},
                    ],
                    docente_cognome="VERDI",
                    docente_nome="Anna",
                    codice_corso="ECO0066",
                    extra_dettagli=[{"codice": "750510", "nome_EN": "FRENCH LANGUAGE", "corsoId": "altro"}],
                ),
            ]
            ics2, notif2 = run_sync(step2)
            assert len(notif2) == 1
            assert notif2[0].titolo == "modifica aula PRINCIPLES OF MANAGEMENT"
            assert "Nuova aula: Aula Magna" in notif2[0].messaggio
            assert "09:00 - 11:00" in notif2[0].messaggio
            assert "LOCATION:Aula Magna" in ics2
            assert "Docente: VERDI Anna" in ics2

            # 3) imp-aula diventa Online (teledidattica=True, aule=[])
            step3 = [
                make_impegno(
                    "imp-aula",
                    ID_MANAGEMENT,
                    "PRINCIPLES OF MANAGEMENT",
                    "2027-02-10T08:00:00.000Z",
                    "2027-02-10T10:00:00.000Z",
                    aule=[],
                    teledidattica=True,
                    link_teledidattica="https://meet.unibs.it/mgmt",
                    codice_corso="ECO0071",
                ),
                step2[1],
            ]
            ics3, notif3 = run_sync(step3)
            assert len(notif3) == 1
            assert notif3[0].titolo == "modifica aula PRINCIPLES OF MANAGEMENT"
            assert "Nuova aula: Online" in notif3[0].messaggio
            assert "LOCATION:Online" in ics3
            assert "https://meet.unibs.it/mgmt" in ics3
        finally:
            os.chdir(orig_cwd)


def test_nuova_esercitazione_con_nuovo_evento_id_e_ora_legale_cest() -> None:
    """6, 15. Nuova esercitazione con eventoId mai visto (riconosciuta via codice ECO0069) + DST estivo CEST."""
    base = [
        make_impegno(
            "imp-1",
            ID_MATH,
            "MATHEMATICS",
            "2027-05-10T07:00:00.000Z",  # 09:00 CEST (+02:00)
            "2027-05-10T09:00:00.000Z",  # 11:00 CEST (+02:00)
            aule="Aula B7",
            codice_corso="ECO0069",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)
            run_sync(base)

            con_esercitazione = base + [
                make_impegno(
                    "imp-ese-nuova",
                    ID_MATH_ESE_NUOVO,  # NON presente in CORSI_SEGUITI, ma codice ECO0069 è seguito!
                    "MATHEMATICS",
                    "2027-05-12T12:30:00.000Z",  # 14:30 CEST (+02:00)
                    "2027-05-12T14:30:00.000Z",  # 16:30 CEST (+02:00)
                    aule="Aula Lab 1",
                    codice_corso="ECO0069",
                    tipo_codice="ESE",
                    tipo_descrizione="Esercitazione",
                ),
            ]
            ics, notifiche = run_sync(con_esercitazione)
            assert "UID:imp-ese-nuova@unibs-orari" in ics
            assert "SUMMARY:MATHEMATICS (Esercitazione)" in ics
            assert len(notifiche) == 1
            assert notifiche[0].titolo == "aggiunta MATHEMATICS"
            assert "Tipo: Esercitazione" in notifiche[0].messaggio
            assert "12/05/2027" in notifiche[0].messaggio
            assert "14:30 - 16:30" in notifiche[0].messaggio  # CEST +02:00!
        finally:
            os.chdir(orig_cwd)


def test_rollover_mezzanotte_nessun_falso_annullamento() -> None:
    """14. Lezioni del giorno precedente che escono dalla finestra API a mezzanotte NON inviano notifiche."""
    giorno1 = datetime(2026, 12, 23, 8, 0, 0, tzinfo=timezone.utc)
    giorno2 = datetime(2026, 12, 24, 0, 5, 0, tzinfo=timezone.utc)

    lezione_23 = make_impegno(
        "imp-23",
        ID_MANAGEMENT,
        "PRINCIPLES OF MANAGEMENT",
        "2026-12-23T08:00:00.000Z",
        "2026-12-23T10:15:00.000Z",
        codice_corso="ECO0071",
    )
    lezione_28 = make_impegno(
        "imp-28",
        ID_MATH,
        "MATHEMATICS",
        "2026-12-28T08:00:00.000Z",
        "2026-12-28T10:00:00.000Z",
        codice_corso="ECO0069",
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)
            run_sync([lezione_23, lezione_28], now_utc=giorno1)

            # Il 24 dicembre Cineca restituisce solo dal 24 in poi: lezione_23 sparisce naturalmente
            ics2, notif2 = run_sync([lezione_28], now_utc=giorno2)
            assert "UID:imp-23@unibs-orari" not in ics2
            assert "UID:imp-28@unibs-orari" in ics2
            assert notif2 == [], f"Nessun falso annullamento atteso a mezzanotte, ricevute: {notif2}"
        finally:
            os.chdir(orig_cwd)


def test_chunking_e_deduplicazione() -> None:
    """16. fetch_impegni_chunked suddivide intervalli lunghi in blocchi da 28 giorni e deduplica gli ID."""
    chiamate: list[tuple[datetime, datetime]] = []

    def fake_fetch(start: datetime, end: datetime) -> list[dict]:
        chiamate.append((start, end))
        return [
            {"id": f"ev-{len(chiamate)}"},
            {"id": "duplicato"},
        ]

    with patch("aggiorna_orari.fetch_impegni", side_effect=fake_fetch):
        res = aggiorna_orari.fetch_impegni_chunked(
            datetime(2026, 12, 17),
            datetime(2027, 3, 10),
        )

    assert len(chiamate) == 3  # 84 giorni / 28 giorni = 3 blocchi
    ids = [r["id"] for r in res]
    assert ids.count("duplicato") == 1
    assert len(ids) == 4  # ev-1, ev-2, ev-3, duplicato


def test_ntfy_payload_utf8_e_resilienza_errore() -> None:
    """17. Verifica payload JSON UTF-8 per ntfy.sh e resilienza se ntfy restituisce errore."""
    captured_req = {}

    class FakeResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=15):
        captured_req["url"] = req.full_url
        captured_req["body"] = json.loads(req.data.decode("utf-8"))
        captured_req["content_type"] = req.headers.get("Content-type")
        return FakeResp()

    n = aggiorna_orari.Notifica(
        titolo="modifica aula UNIVERSITÀ ÀÈÌÒÙ",
        messaggio="Nuova aula: Città Studi\nData: Lun 01/02/2027\nOrario: 09:00 - 11:00",
        tags=("round_pushpin",),
        priorita=4,
    )
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        aggiorna_orari.send_ntfy_notification(n, topic="mio-topic-segreto")

    assert captured_req["url"] == "https://ntfy.sh"
    assert captured_req["body"]["topic"] == "mio-topic-segreto"
    assert captured_req["body"]["title"] == "modifica aula UNIVERSITÀ ÀÈÌÒÙ"
    assert "Città Studi" in captured_req["body"]["message"]
    assert captured_req["body"]["priority"] == 4

    # Errore rete ntfy non deve far crashare send_notifications
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
        inviate = aggiorna_orari.send_notifications([n], topic="mio-topic-segreto", delay_seconds=0)
        assert inviate == 0


def run_all_tests() -> None:
    tests = [
        test_bootstrap_e_idempotenza,
        test_annullamento_cineca_stato_A_e_riattivazione,
        test_spostamento_mattina_pomeriggio_e_cambio_tipo,
        test_cambio_aula_online_e_multi_aula,
        test_nuova_esercitazione_con_nuovo_evento_id_e_ora_legale_cest,
        test_rollover_mezzanotte_nessun_falso_annullamento,
        test_chunking_e_deduplicazione,
        test_ntfy_payload_utf8_e_resilienza_errore,
    ]
    for fn in tests:
        fn()
        print(f"OK: {fn.__name__}")
    print(f"\nTutti i {len(tests)} test (edge cases inclusi) superati con successo!")


if __name__ == "__main__":
    run_all_tests()
