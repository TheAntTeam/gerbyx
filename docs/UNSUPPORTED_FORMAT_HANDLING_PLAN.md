# Analisi difetti Gerber/Excellon — formati non riconosciuti e offset SR

Data analisi: verifica sulle specifiche ufficiali (Gerber Layer Format Specification
Rev. 2024.05, Ucamco; EXCELLON Automation *Programmer's Manual*, copia archiviata).
Fixture di riferimento: `data/test_issue_75.gcode` (tracciato con `git add`).

> **Stato: implementato.** Difetto D2 risolto (strict di default + `allow_unknown`
> + exit code 2); D1 verificato come *non* difetto e ritirato. Test suite:
> `229 passed, 1 skipped` (lo skip è il sample locale di `test_flashpads.py`,
> non distribuito con il repo — prima era un failure permanente).

---

## 0. Sintesi

| # | Presunto difetto | Verdetto | Azione |
|---|---|---|---|
| **D1** | Gli offset `I`/`J` del comando `%SR%` vengono letti come numeri grezzi (`float()`), senza decodifica `%FS%`: sarebbe un difetto | ❌ **NON è un difetto** — la specifica Gerber impone esplicitamente che le distanze SR siano numeri decimali in unità `MO`, *non* coordinate data | Ritirare la nota, aggiungere test/commento che impedisca future "correzioni" |
| **D2** | Un file che non è né Gerber né Excellon (es. G-code) viene instradato nel pipeline Gerber e restituito come `format="gerber"`, 0 geometrie, CLI "Success!", exit code 0 | ✅ **È un difetto reale** di robustezza/contratto API (non di conformità Gerber: la specifica lascia liberi i reader sui file invalidi) | Piano in §6 |

---

## 1. D1 — Offset `%SR%`: verifica con la specifica Gerber

### Implementazione attuale

`src/gerbyx/parser.py:163` `_parse_step_repeat()`:

```python
m = re.match(r'X(\d+)Y(\d+)I([\d\.\+\-]+)J([\d\.\+\-]+)', body)
...
x_step=float(m.group(3)),
y_step=float(m.group(4))
```

Ovvero: `X`/`Y` = interi, `I`/`J` = numeri decimali **letterali** in unità di file.
Nessun passaggio da `parse_value()` (che applica il formato `%FS%`).

### Cosa dice la specifica

Gerber Layer Format Specification Rev. 2024.05, **§4.12 "Step and Repeat (SR)"**, pag. 116:

> `<Distance> is a decimal number ≥ 0, expressed in the unit of the MO command.`
>
> **Warning: The step distances are not expressed in coordinate data, but in decimals.
> The unit is the one defined in the MO command.**

E §1.6 "Definitions" (pag. 22):

> **Coordinate data**: A number whose interpretation is determined by the FS command.
> It is used to specify the X and Y coordinates of a point in the image plane **and a
> distance or offset in the X and Y direction.**

Il `%FS%` definisce quindi *solo* i coordinate data; l'offset SR è dichiarato
esplicitamente fuori da quella categoria. Gli esempi della specifica lo confermano:
`%SRX2Y3I2.0J3.0*%` = passo 2.0 e 3.0 unità di file, con punto decimale esplicito.

### Verdetto D1

**Non è un difetto**: `float(m.group(3))` è il comportamento corretto.
La nota inserita in `docs/GERBER_UNIT_CONVERSION_PLAN.md` §10 ("L'allineamento di SR al
formato %FS% è un difetto distinto") era **errata** ed è stata corretta in questo documento
e nel piano stesso.

Nota operativa: la conversione di unità introdotta per l'issue #1 moltiplica anche
`x_step`/`y_step` per il fattore (`processor.py:_add_shape`), il che è corretto proprio
perché le distanze sono in unità `MO`.

### Azioni consigliate (D1)

1. Correggere la nota nel piano dell'issue #1 (fatto).
2. Aggiungere in `_parse_step_repeat()` un commento con il riferimento §4.12 e un test
   che fissi il comportamento: `%SRX2Y2I1.0J1.0*%` con `%FSLAX34Y34*%` → passo 1.0 unità
   (non 0.0001). — **fatto** (docstring con citazione §4.12 e docstring del test).
3. Difetti SR verificati e **non corretti** (nessun difetto reale):
   * `The current point is undefined after an SR statement` (§4.12): gerbyx lascia
     deterministicamente l'ultimo punto del blocco; la specifica dichiara il punto
     *indefinito* (non impone un valore) e le geometrie non sono influenzate.
   * `%SR*%` al posto di `M02` e SR non chiusi (usi deprecati §8): in gerbyx la replica
     avviene per singola shape in `_add_shape()`, quindi il risultato non dipende dalla
     chiusura esplicita dell'SR.
   * Segni `+`/`-` accettati nelle distanze (la specifica impone ≥ 0): §2.12 (Postel's
     rule) consente reader tolleranti; una distanza negativa produce solo copie
     sovrapposte, senza corrompere le geometrie.

---

## 2. D2 — Formati non riconosciuti: riproduzione

```bash
$ python -m gerbyx.cli data/test_issue_75.gcode
Processing file: data/test_issue_75.gcode
Format: auto  |  Output units: MM
INFO - Starting Gerber parsing
INFO - Gerber pipeline: 0 geometries
Success! Generated 0 geometries.
Warning: No geometries generated.
$ echo $?
0
```

```python
>>> from gerbyx.excellon.detector import detect_format
>>> from gerbyx.dispatcher import process_file
>>> detect_format(Path('data/test_issue_75.gcode').read_text(), path='data/test_issue_75.gcode')
DetectionResult(format='unknown', confidence=0.05, hints={},
                reason='score=1: insufficient evidence')
>>> process_file('data/test_issue_75.gcode')
ProcessResult(format='gerber', primitives=0, geometries=0)
```

Il file è G-code GRBL/CNC (fixture dell'issue
[TheAntFarm#75](https://github.com/TheAntTeam/TheAntFarm/issues/75), cambio utensile con `M6`):

```
G21
G90
M3 S1000.0
G0 X1.000 Y1.000 Z1.000
G1 F300.0
G1 X5.000 Y1.000 Z1.000
G0 X5.000 Y1.000 Z5.000
T2
M6
G0 X6.000 Y2.000 Z1.000
M5
```

### Punto esatto del codice

`src/gerbyx/dispatcher.py:79`:

```python
fmt = detection.format if detection.format != "unknown" else "gerber"
```

Il risultato `unknown` (confidence 0.05, reason "insufficient evidence") è **scartato** e
sostituito con `"gerber"`; il file prosegue nel pipeline Gerber, che non riconosce alcun
comando e produce zero geometrie. La CLI stampa `Success!` (`cli.py:139`) e termina con
exit code `0` (il ramo `count == 0` emette solo un warning, `cli.py:141-142`).
Lo stesso accade forzando `--format gerber`/`--format excellon`.

---

## 3. D2 — Verifica con le specifiche

### 3.1 Il file non è un Gerber valido

Gerber Layer Format Specification Rev. 2024.05:

| Requisito | Riferimento | Presente nel file? |
|---|---|---|
| `%FS%` "must be used once and only once, in the header, before the first operation command" | §4.2.2 | ❌ assente |
| `%MO%` "must be used once and only once, in the header of the file, before the first operation command" | §4.2.1 | ❌ assente |
| `%ADD%` + selezione `Dnn` prima di ogni operazione | §4.4 / §4.6 | ❌ assente |
| "The last command in a Gerber file must be the M02 command. No data is allowed after an M02" | §4.9 (end of file) | ❌ assente |
| "A file violating any requirement of the specification or with constructs not defined in it is **wholly invalid**" | §2.12 Conformance | ❌ file invalido |

### 3.2 Il file non è un Excellon valido

EXCELLON Automation *Programmer's Manual* (archivio ufficiale):

| Requisito | Riferimento | Presente nel file? |
|---|---|---|
| `M48` "Defines the start of an M48 part program header. This command **must appear on the first line** of the part program header." | comando `M48` | ❌ assente |
| `M95` oppure `%` chiude l'header | comando `M95` | ❌ assente |
| `METRIC` / `INCH` per unità e convenzione zeri (LZ/TZ) | capitolo "Leading and Trailing Zeros" | ❌ assente |
| Definizione utensili `TnnCd…` (obbligatoria per forare) | §tool definition | ❌ assente (c'è solo `T2` come selezione) |
| `M30` fine programma | comando `M30` | ❌ assente |

Il detector, d'altra parte, ha già la risposta giusta (`format='unknown'`): il difetto è
**nell'uso** che il dispatcher fa di quel risultato.

### 3.3 La specifica Gerber impone di fallire? No — ma il difetto resta

§2.12 Conformance:

> "there is no mandatory behavior on reading an invalid Gerber file. It is not mandatory to
> report any other errors – this would impose an unreasonable burden on readers … A reader
> is allowed to attempt to reverse engineer the intended image and display it"

Quindi gerbyx **non viola** la specifica Gerber restituendo un'immagine vuota (Postel's rule).
Il difetto è di natura diversa, e riguarda il contratto del software:

1. **Metadati falsi**: `ProcessResult.format == "gerber"` per un file che il detector stesso
   dichiara `unknown`. Il consumatore non ha modo di sapere che l'output è vuoto *perché il
   formato non è supportato*.
2. **Silent failure**: exit code `0` + "Success!" + GeoJSON vuoto valido. In un batch
   (`for f in layers/*; gerbyx "$f" -o out/$(basename "$f").json`), un file spurio o
   rinominato passa inosservato e produce un layer vuoto a valle.
3. **Indistinguibilità**: un vero Gerber che fallisce il parsing (es. `%FS%` corrotto) e un
   file G-code finiscono nello stesso stato osservabile (0 geometrie).
4. **Hint ignorati**: `--units inch` su un file non riconosciuto viene accettato senza
   segnalare che non ha alcun effetto.

Classificazione: **difetto reale di robustezza/UX API** (severità media), non di conformità.

---

## 4. Ambito dell'impatto

| Superficie | Effetto attuale |
|---|---|
| `process_file(path)` | Nessuna eccezione, `format='gerber'`, `geometries=[]` |
| `process_file(..., format_hint='gerber'/'excellon')` | Identico: nessun controllo dei marker minimi |
| `detect_format()` (API pubblica del detector) | Corretto: `format='unknown'`, `confidence=0.05`, `reason` esplicita |
| CLI | "Success! Generated 0 geometries", exit `0` |
| Input vuoto / solo spazi | `unknown` → stesso percorso silenzioso |
| Testo non PCB (`README.md`, `.csv`, JSON) | Stesso percorso silenzioso |

Non impattati: Gerber/Excellon validi (marker forti, confidence ≥ 0.3 o score ≤ -3).

---

## 5. Opzioni di design

### Opzione A — Strict di default con eccezione dedicata ✅ raccomandata

`process_file()` solleva `UnsupportedFormatError` quando `detect_format()` restituisce
`unknown` e nessun `format_hint` è fornito. La CLI traduce l'eccezione in messaggio rosso
con hint ed **exit code 2**.

* **Pro**: elimina il silent failure; il tipo di errore è distinguibile da un bug interno;
  semplice da documentare; il detector resta invariato.
* **Contro**: cambio di comportamento per chi oggi passa file non riconosciuti e si aspetta
  una lista vuota; mitigato da `allow_unknown=True` e da un bump di minor + changelog.

### Opzione B — Validazione dei marker quando il formato è forzato

Anche con `format_hint`/`--format`, controllare i marker minimi
(Gerber: `%FS%`, `%MO%`, `%ADD%`/`Dnn`, `M02`; Excellon: `M48` o `METRIC|INCH`, `TnnC`, `M30`)
e emettere `warning()` se mancano (o eccezione in modalità strict). Serve a preservare
l'escape hatch senza tornare al silent failure.

### Opzione C — Flag esplicita `allow_unknown` (`--allow-unknown`)

Mantiene il comportamento permissivo per pipeline legacy; con `allow_unknown=True` il
`ProcessResult` espone comunque `detection` con `format='unknown'` così il chiamante può
decidere.

### Opzione D — Warning su 0 geometrie da file non vuoto

Rete di sicurezza a basso costo in `process_file()` (e già parzialmente nella CLI), utile
anche per Gerber troncati che non arrivano a `unknown`.

Combinazione proposta: **A + B + C + D**.

Scartata: rendere `unknown` un `format` di `ProcessResult` con `geometries=[]`
(alternativa non-breaking, ma lascia esattamente il silent failure che si vuole eliminare;
accettabile solo come modalità `allow_unknown`).

---

## 6. Piano di risoluzione

### Fase 1 — Eccezioni e validazione dei marker

1. **`src/gerbyx/errors.py`** (nuovo):
   ```python
   class GerbyxError(Exception): ...
   class UnsupportedFormatError(GerbyxError):
       def __init__(self, path, detection, message=None): ...
       # .path, .detection, .reason
   ```
   Esportare in `src/gerbyx/__init__.py`.

2. **`src/gerbyx/formats.py`** (nuovo) — validatori leggeri e condivisi (evita di gonfiare
   `excellon/detector.py`):
   ```python
   def gerber_markers(text) -> list[str]   # ["FS", "MO", "ADD", "M02"] come stringhe mancanti
   def excellon_markers(text) -> list[str] # ["M48", "UNITS", "TOOL", "M30"]
   def looks_like_gerber(text) -> bool
   def looks_like_excellon(text) -> bool
   ```
   Regex tolleranti (righe `%FS…%`, `%MO(MM|IN)%`, `%ADD\d+`, `D0[123]`, `M02*`;
   per Excellon `^M48\b`, `^(METRIC|INCH)`, `^T\d+C`, `^M30\b`).

3. **`src/gerbyx/dispatcher.py`**:
   ```python
   def process_file(..., allow_unknown: bool = False, warn_empty: bool = True):
       ...
       if fmt == "auto":
           detection = detect_format(text, path=path_str)
           if detection.format == "unknown":
               if not allow_unknown:
                   raise UnsupportedFormatError(path_str or "<string>", detection)
               warning(f"Unsupported/undetected format, parsing as Gerber: {detection.reason}")
               fmt = "gerber"
       else:
           missing = gerber_markers(text) if fmt == "gerber" else excellon_markers(text)
           if missing:
               warning(f"{fmt} forced but markers missing: {', '.join(missing)}")
               if not allow_unknown and len(missing) == _all_markers(fmt):
                   raise UnsupportedFormatError(path_str or "<string>", detection)
   ```
   `ProcessResult` invariato (per `allow_unknown=True` resta `format='gerber'` + `detection`).

4. **Input vuoto**: `text.strip() == ""` → `UnsupportedFormatError` con messaggio dedicato
   ("empty input"), prima ancora della detection.

### Fase 2 — CLI

5. **`src/gerbyx/cli.py`**:
   * nuovo flag `--allow-unknown/--no-strict` (default: strict);
   * `except UnsupportedFormatError` → messaggio:
     ```
     Error: unsupported file format for data/test_issue_75.gcode (detection: unknown,
     confidence 5%, score=1: insufficient evidence). Neither Gerber nor Excellon markers
     were found. Use --format gerber|excellon to force parsing, or --allow-unknown to get
     an empty result.
     ```
     ed **exit code 2**;
   * `allow_unknown` inoltrato a `process_file`;
   * quando `count == 0` e il file non è vuoto: warning esplicito (già presente) + nota che
     il file potrebbe non essere del formato dichiarato.

### Fase 3 — Test

Nuovo `tests/test_unsupported_format.py`:

| # | Test | Atteso |
|---|---|---|
| 1 | `process_file(data/test_issue_75.gcode)` | `UnsupportedFormatError`, `.detection.format == 'unknown'` |
| 2 | `process_file("")`, `process_file("   \n\n")` | `UnsupportedFormatError` (empty input) |
| 3 | `process_file("README.md")` / testo CSV | `UnsupportedFormatError` |
| 4 | `process_file(gcode, allow_unknown=True)` | `geometries == []`, `detection.format == 'unknown'` |
| 5 | `process_file(gcode, format_hint='gerber')` | warning sui marker mancanti + `geometries == []` (oppure eccezione se si sceglie la variante strict, da decidere) |
| 6 | `process_file(gcode, format_hint='excellon')` | warning/idem |
| 7 | `process_file(data/copper_top.gbr)` | nessuna eccezione, geometrie > 0 (regressione) |
| 8 | `process_file(data/excellon_samples/kicad_metric_drill.drl)` | nessuna eccezione (regressione) |
| 9 | `process_file(gerber_inch, format_hint='gerber')` | nessun warning sui marker (regressione) |
| 10 | CLI su G-code | exit code `2`, stderr/stdout con "unsupported file format" |
| 11 | CLI `--allow-unknown` su G-code | exit `0`, "Generated 0 geometries" |
| 12 | CLI su Gerber valido | exit `0` (regressione, già coperto) |
| 13 | `tests/test_units_conversion.py::test_issue_75_gcode_fixture_is_handled_gracefully` | **da riscrivere**: deve ora attendersi `UnsupportedFormatError` |
| 14 | `tests/test_units_conversion.py` (SR) | asserzione esplicita che `I1.0` = 1.0 unità di file (blocca il falso difetto D1) |

### Fase 4 — Documentazione

6. `docs/usage.md`: sezione "Unsupported or unknown input" (eccezione, exit code 2,
   `--allow-unknown`, `--format` come escape hatch).
7. `README.md`: nota nella sezione feature/CLI.
8. `HISTORY.md`: voce "Unreleased" con **behaviour change** (`unknown` → eccezione;
   CLI exit code 2) e nuova eccezione esportata.
9. `docs/EXCELLON_SUPPORT.md`: rimando alla policy (M48/METRIC obbligatori per il
   riconoscimento).
10. `docs/README.md`: indice con questo documento.

---

## 7. Rischi e mitigazioni

| Rischio | Mitigazione |
|---|---|
| Pipeline esistenti che passano file non PCB e si aspettano `geometries=[]` | `allow_unknown=True` / `--allow-unknown`; changelog esplicito; bump minor |
| Falsi negativi: Gerber legacy senza `%MO%`/`%ADD%` scambiati per sconosciuti | La soglia resta la detection (marker Gerber forti con peso negativo) + `--format`; i marker sono valutati solo come *warning* quando il formato è forzato |
| Excellon headerless (alcuni CAM omettono `M48`) | `--format excellon` + `--allow-unknown`; il warning elenca i marker mancanti senza bloccare |
| Doppia responsabilità detector/validatori | `formats.py` riusa le regex del detector dove possibile; un solo punto di verità |
| Exit code 2 confuso con errori di I/O (1) | Documentare la tabella exit code: `0` ok, `1` errore I/O/parsing, `2` formato non supportato |

---

## 8. Definition of Done

- [x] `process_file()` solleva `UnsupportedFormatError` su `unknown` (default) e su input vuoto.
- [x] `allow_unknown=True` ripristina il comportamento permissivo, con `detection` esposta.
- [x] Modalità forzata (`--format`) emette warning con l'elenco dei marker mancanti.
- [x] CLI: exit code `2` + messaggio con hint; `--allow-unknown` documentato.
- [x] Test #1–#14 verdi; suite completa senza nuove failure (`229 passed, 1 skipped`).
- [x] Fixture `data/test_issue_75.gcode` **tracciata** (`git add`, fatto) e usata dal test #1.
- [x] Nota D1 corretta in `docs/GERBER_UNIT_CONVERSION_PLAN.md` §10 (fatto).
- [x] Docs + changelog aggiornati.
- [x] Nessuna nuova dipendenza.

---

## 9. Riferimenti

* Ucamco, *Gerber Layer Format Specification*, Rev. 2024.05 —
  <https://www.ucamco.com/files/downloads/file_en/456/gerber-layer-format-specification-revision-2024-05_en.pdf>
  (consultate: §1.6 Definitions, §2.12 Conformance, §4.2.1 MO, §4.2.2 FS, §4.9 End of file,
  §4.12 Step and Repeat).
* EXCELLON Automation Co., *Programmer's Manual* (copia archiviata) —
  <https://web.archive.org/web/20150920001043/http://www.excellon.com/manuals/program.htm>
  (consultate: M48, M95/% header end, METRIC/INCH, Leading and Trailing Zeros, G85, M30).
* De-facto implementation reference: `gerbv` `src/drill.c`, `pcb-tools` `gerber/excellon.py`.
* Issue di origine della fixture: <https://github.com/TheAntTeam/TheAntFarm/issues/75>
  (G-code, non Gerber/Excellon: usata solo come caso di test per formati non supportati).

---

## 10. Esito dell'implementazione

| File | Modifica |
|---|---|
| `src/gerbyx/errors.py` (nuovo) | `GerbyxError`, `UnsupportedFormatError` (`.source`, `.detection`, `.reason`) |
| `src/gerbyx/formats.py` (nuovo) | `gerber_markers()`, `excellon_markers()`, `looks_like_gerber/excellon()`, `is_pcb_path()`, costanti marker/estensioni |
| `src/gerbyx/dispatcher.py` | parametro `allow_unknown`; `unknown` → eccezione; input vuoto → eccezione; formato forzato → warning + eccezione se nessun marker; `FileNotFoundError` per path PCB inesistenti; `detection` propagata anche al ramo Gerber |
| `src/gerbyx/cli.py` | `--allow-unknown`; `UnsupportedFormatError` → exit code `2`; `FileNotFoundError` → `1`; warning su 0 geometrie più esplicito |
| `src/gerbyx/__init__.py` | export di `GerbyxError`, `UnsupportedFormatError` |
| `src/gerbyx/parser.py` | docstring `_parse_step_repeat()` con riferimento §4.12 (D1) |
| `tests/test_unsupported_format.py` (nuovo) | 29 test: marker, strict, `allow_unknown`, formati forzati, regressioni, CLI |
| `tests/test_units_conversion.py` | fixture G-code: ora attende `UnsupportedFormatError`; test SR esplicito (D1) |
| `tests/test_flashpads.py` | `pytest.skip` quando il sample locale non è presente (era un failure permanente) |
| Docs | `usage.md`, `README.md`, `HISTORY.md`, `EXCELLON_SUPPORT.md`, `docs/README.md` |

Verifica manuale degli exit code:

```text
exit_unsupported=2      # data/test_issue_75.gcode
exit_allow_unknown=0    # data/test_issue_75.gcode --allow-unknown
exit_valid_gerber=0     # data/copper_top.gbr
exit_valid_excellon=0   # data/excellon_samples/kicad_metric_drill.drl
exit_missing=1          # nonexistent.gbr
```
