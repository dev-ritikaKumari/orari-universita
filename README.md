# orari-universita

Sincronizzazione automatica degli orari UNIBS (Cineca UP Public) in formato iCalendar (`orari.ics`) con notifiche push tramite [ntfy.sh](https://ntfy.sh).

## Come funziona

- **GitHub Actions** esegue `aggiorna_orari.py` ogni ora (`.github/workflows/sync.yml`).
- Scarica gli impegni da Cineca suddivisi in blocchi da 28 giorni (evitando il limite di 150 risultati per chiamata dell'API).
- Include automaticamente **Lezioni**, **Esercitazioni** e **Laboratori** dei corsi seguiti tramite codice insegnamento (`CODICI_CORSI_SEGUITI`).
- Esclude automaticamente gli impegni annullati (`stato != "P"` o `indisponibilita == true`), rimuovendoli da `orari.ics` e quindi dal calendario sincronizzato su iPhone.
- Confronta lo stato precedente salvato in `stato_orari.json` e invia notifiche push via `ntfy.sh` solo per variazioni reali su lezioni future:
  - **`annullamento NOME_MATERIA`**: data, ora di inizio e ora di fine della lezione annullata.
  - **`aggiunta NOME_MATERIA`**: tipo (Lezione / Esercitazione / Laboratorio), data, ora di inizio, ora di fine e aula.
  - **`modifica aula NOME_MATERIA`**: nuova aula, data, ora di inizio e ora di fine.
  - Spostamenti di orario/giorno o cambi di tipo vengono gestiti come **annullamento** + **aggiunta**.

## Configurazione notifiche push (`ntfy.sh`)

1. Installa l'app **ntfy** su iPhone (App Store) o Android.
2. Scegli un nome di topic segreto e difficile da indovinare (es. `unibs-orari-tuonome-9x4k2m`) e iscriviti a quel topic nell'app **ntfy**.
3. Su GitHub vai in **Settings → Secrets and variables → Actions → New repository secret**:
   - **Name**: `NTFY_TOPIC`
   - **Secret**: il nome del topic scelto al punto 2.
4. *(Opzionale)* Per testare subito le notifiche in locale:
   ```bash
   NTFY_TOPIC="il-tuo-topic" python3 aggiorna_orari.py --test-notifica
   ```

## Eseguire i test

```bash
python3 test_simulazione.py
```
