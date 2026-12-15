import os
import tempfile
from unittest.mock import patch

import aggiorna_orari

# ID reali da CORSI_SEGUITI
ID_MATH = "69e7cdf54fadab001ec39e71"
ID_HISTORY = "69e7cdf64fadab001ec39e75"
ID_MANAGEMENT = "69e7cdf54fadab001ec39e6f"
ID_ESCLUSO = "000000000000000000000000"  # Corso non seguito


def make_impegno(
    imp_id: str,
    evento_id: str,
    nome_corso: str,
    data_inizio: str,
    data_fine: str,
    aula: str,
    docente_cognome: str,
    docente_nome: str,
) -> dict:
    return {
        "id": imp_id,
        "eventoId": evento_id,
        "dataInizio": data_inizio,
        "dataFine": data_fine,
        "aule": [{"descrizione": aula}],
        "docenti": [{"cognome": docente_cognome, "nome": docente_nome}],
        "evento": {
            "id": evento_id,
            "dettagliDidattici": [{"nome_EN": nome_corso}],
        },
    }


def test_simulazione_variazioni() -> None:
    # Prima risposta: 3 lezioni seguite + 1 corso escluso
    risposta_1 = [
        make_impegno(
            "imp-1",
            ID_MATH,
            "MATHEMATICS",
            "2027-02-01T08:00:00.000Z",
            "2027-02-01T10:00:00.000Z",
            "Aula B7",
            "ROSSI",
            "Mario",
        ),
        make_impegno(
            "imp-2",
            ID_HISTORY,
            "ECONOMIC HISTORY",
            "2027-02-01T10:00:00.000Z",
            "2027-02-01T12:00:00.000Z",
            "Aula A1",
            "LANDONI",
            "Matteo",
        ),
        make_impegno(
            "imp-3",
            ID_MANAGEMENT,
            "PRINCIPLES OF MANAGEMENT",
            "2027-02-02T08:00:00.000Z",
            "2027-02-02T10:00:00.000Z",
            "Aula Magna",
            "GASBARRO",
            "Federica",
        ),
        make_impegno(
            "imp-escluso",
            ID_ESCLUSO,
            "CORSO DA ESCLUDERE",
            "2027-02-02T14:00:00.000Z",
            "2027-02-02T16:00:00.000Z",
            "Aula Z9",
            "BIANCHI",
            "Luca",
        ),
    ]

    # Seconda risposta:
    # - imp-1 (MATHEMATICS) cambia aula e orario
    # - imp-2 (ECONOMIC HISTORY) viene cancellata
    # - imp-4 (MATHEMATICS) viene aggiunta
    # - imp-escluso resta fuori
    risposta_2 = [
        make_impegno(
            "imp-1",
            ID_MATH,
            "MATHEMATICS",
            "2027-02-01T09:30:00.000Z",
            "2027-02-01T11:30:00.000Z",
            "Aula C3",
            "ROSSI",
            "Mario",
        ),
        make_impegno(
            "imp-3",
            ID_MANAGEMENT,
            "PRINCIPLES OF MANAGEMENT",
            "2027-02-02T08:00:00.000Z",
            "2027-02-02T10:00:00.000Z",
            "Aula Magna",
            "GASBARRO",
            "Federica",
        ),
        make_impegno(
            "imp-4",
            ID_MATH,
            "MATHEMATICS",
            "2027-02-03T14:00:00.000Z",
            "2027-02-03T16:00:00.000Z",
            "Aula B2",
            "ROSSI",
            "Mario",
        ),
        make_impegno(
            "imp-escluso",
            ID_ESCLUSO,
            "CORSO DA ESCLUDERE",
            "2027-02-02T14:00:00.000Z",
            "2027-02-02T16:00:00.000Z",
            "Aula Z9",
            "BIANCHI",
            "Luca",
        ),
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        orig_cwd = os.getcwd()
        try:
            os.chdir(tmpdir)

            # Simulazione 1
            with patch("aggiorna_orari.fetch_impegni", return_value=risposta_1):
                aggiorna_orari.main()
            with open("orari.ics", "r", encoding="utf-8") as f:
                ics_1 = f.read()

            assert "UID:imp-1@unibs-orari" in ics_1
            assert "UID:imp-2@unibs-orari" in ics_1
            assert "UID:imp-3@unibs-orari" in ics_1
            assert "CORSO DA ESCLUDERE" not in ics_1
            assert "LOCATION:Aula B7" in ics_1

            # Simulazione 2
            with patch("aggiorna_orari.fetch_impegni", return_value=risposta_2):
                aggiorna_orari.main()
            with open("orari.ics", "r", encoding="utf-8") as f:
                ics_2 = f.read()

            # La lezione cancellata (imp-2) è sparita
            assert "UID:imp-2@unibs-orari" not in ics_2
            assert "ECONOMIC HISTORY" not in ics_2

            # La lezione modificata (imp-1) ha i nuovi orari e aula
            assert "UID:imp-1@unibs-orari" in ics_2
            assert "DTSTART:20270201T093000Z" in ics_2
            assert "DTEND:20270201T113000Z" in ics_2
            assert "LOCATION:Aula C3" in ics_2
            assert "LOCATION:Aula B7" not in ics_2

            # La nuova lezione (imp-4) è presente
            assert "UID:imp-4@unibs-orari" in ics_2
            assert "DTSTART:20270203T140000Z" in ics_2
            assert "LOCATION:Aula B2" in ics_2

            # Il corso escluso resta fuori
            assert "UID:imp-escluso@unibs-orari" not in ics_2
            assert "CORSO DA ESCLUDERE" not in ics_2
        finally:
            os.chdir(orig_cwd)

    print("Tutti i test di simulazione sono stati superati con successo!")


if __name__ == "__main__":
    test_simulazione_variazioni()
