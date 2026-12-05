# Piano di risoluzione — Issue #1
## "Gerber files in inches are not converted to millimetres"

Stato issue: `OPEN` (`TheAntTeam/gerbyx`, label `bug`)
Versione analizzata: `0.3.0` (`pyproject.toml:7`), branch `main`, commit `e3901af`

> **Stato implementazione: completata** (vedi §10). Test: `tests/test_units_conversion.py`
> (27 test verdi). Suite completa: `200 passed, 1 failed` — l'unico failure resta quello
> preesistente di `tests/test_flashpads.py` (fixture dati mancante).

---

## 1. Sintesi del problema

`GerberProcessor` **legge** l'unità dichiarata nel file (`%MOIN*%` / `%MOMM*%`) e la salva in
`state.units`, ma **non la usa mai**. Tutta la pipeline Gerber lavora implicitamente nelle unità
del file:

* le coordinate decodificate da `%FS%` restano in unità file;
* i parametri delle aperture (`%ADD%`) restano in unità file;
* i parametri delle macro (`%AM%`), gli offset `SR` e i punti delle regioni restano in unità file;
* le geometrie Shapely prodotte sono quindi in pollici per i file in pollici e in millimetri per
  quelli in millimetri.

Risultato: un chiamante che deve combinare layer con unità diverse (caso reale: Gerber in pollici
+ drill Excellon in mm) è costretto a convertire a mano, mentre la pipeline Excellon fa già la
conversione (`ExcellonState(output_units="MM")`).

### Riproduzione verificata (eseguita in venv isolata)

Input del report (quadrato 1 pollice, apertura da 0.010"):

```
%FSLAX34Y34*%
%MOIN*%
%ADD10C,0.010*%
D10*
X0Y0D02*
X10000Y0D01*
...
```

Output attuale (verificato su questo checkout):

```
INCH  Units(code='IN')  (-0.005, -0.005, 1.005, 1.005)          # pollici, atteso invariato col default
MM    Units(code='MM')  (-0.127, -0.127, 25.527, 25.527)        # mm
```

Il file in pollici produce bounds in pollici: **difetto confermato**, identico al report.

Baseline test suite: `173 passed, 1 failed` — l'unico failure è preesistente e non correlato
(`tests/test_flashpads.py`: fixture `data/88640F_Y90/.../Flashpads-F_Cu.gbr` non presente nel repo).

---

## 2. Analisi della causa (punti esatti del codice)

| Elemento | File / riga | Osservazione |
|---|---|---|
| Stato plotter | `src/gerbyx/state.py:16` | `units: Optional[Units]` — memorizza **solo** l'unità di input |
| Setter unità | `src/gerbyx/processor.py:59` | `set_units()` scrive `state.units`, nessuna conversione |
| Parser `%MO%` | `src/gerbyx/parser.py:112` | `parse_units(value).code` → `processor.set_units(...)` |
| Coordinate | `processor.py:266` `parse_value()` | restituisce valori in unità file |
| Punto corrente | `processor.py:303` `update_point()` | memorizza coordinate in unità file |
| Tracciati | `processor.py:316` `draw_to()` | costruisce `LineString` in unità file |
| Flash / macro / blocchi | `processor.py:360` `flash_at()` | usa parametri apertura in unità file |
| Macro | `processor.py:427`, `processor.py:559` | literal e variabili macro in unità file |
| Aperture standard | `processor.py:688`, `processor.py:707` | `aperture.params` in unità file |
| Step & Repeat | `processor.py:184` `_add_shape()` | offset `x_step`/`y_step` in unità file |
| Regioni | `processor.py:173` `end_region()` | poligono dai punti in unità file |
| **Funnel unico di output** | `processor.py:184` `_add_shape()` | **tutte** le shape entrano nei layer da qui (verificato: `layers[-1]['shapes'].append` compare solo qui) |
| Dispatcher Gerber | `src/gerbyx/dispatcher.py:150` `_run_gerber(text)` | ignora `output_units` e `hint_units` |
| CLI | `src/gerbyx/cli.py:41-52` | `--units` e `--output-units` documentati come "Excellon only", ma il banner stampa già "Output units: MM" anche per i Gerber |

Punto chiave sfruttabile: esiste **un solo collo di bottiglia** (`_add_shape`) in cui ogni
geometria (tracciato, flash, macro, blocco apertura, regione, step&repeat) viene inserita nei
layer. Questo permette una conversione unitaria, centralizzata e a costo zero quando non richiesta.

### Perché in Gerber la conversione "in uscita" è corretta

Nello standard Gerber **tutte** le grandezze geometriche sono espresse nell'unità di file,
incluse le primitive delle macro; restano adimensionali solo `exposure`, `num_vertices` e la
rotazione (gradi). Convertire l'intero spazio geometrico con un unico fattore alla fine è quindi
matematicamente equivalente a convertire i singoli input, e non richiede di interpretare la
semantica di ogni parametro (che è invece il punto fragile di una conversione "in ingresso").
Sono invarianti rispetto al fattore di scala: generazione archi, `buffer(0)`, `union`/`difference`,
conteggio segmenti, `translate` di step&repeat (a patto di scalare anche gli offset).

---

## 3. Opzioni di design

### Opzione A — Fattore di conversione applicato in `_add_shape()` ✅ **raccomandata**

`PlotState` acquisisce l'unità di output; `GerberProcessor` calcola un fattore
(`IN→MM` = 25.4, `MM→IN` = 1/25.4, altrimenti 1.0) e lo applica nel funnel di output:
scala della shape + scala degli offset di step&repeat.

* **Pro**: un solo punto di modifica per la geometria; macro/aperture/SR/regioni gestiti
  automaticamente; `processor.layers` e `processor.geometries` restano coerenti; nessun overhead
  quando `output_units is None` (comportamento legacy intatto); nessun rischio di doppia
  conversione nelle macro.
* **Contro**: `state.current_point` e `RegionMode` restano in unità file (documentare); costo di
  una `shapely.affinity.scale` per shape solo quando la conversione è attiva.

### Opzione B — Conversione "in ingresso" (in `parse_value`, `parse_aperture_def`, `SR`, macro)

* **Pro**: stato interno già canonico.
* **Contro**: richiede di classificare ogni parametro macro (lunghezze vs `exposure`/vertici/rotazione),
  duplicazione di logica, alto rischio di regressioni su `test_gerbyx.py`/`test_parser.py`,
  e `state.units` diventerebbe ambiguo (unità file o unità normalizzate?). **Scartata.**

### Opzione C — Scala solo nella property `geometries`

* **Pro**: diff minimo.
* **Contro**: `processor.layers` e le API intermedie restano in unità file → incoerenza,
  e la property restituisce una lista cachata (servirebbe invalidare/riscalare la cache).
  **Scartata** (utile solo come fallback se A si rivelasse problematica).

---

## 4. API proposta (retro-compatibile)

```python
# src/gerbyx/state.py
@dataclass
class PlotState:
    units: Optional[Units] = None              # unità dichiarata dal file (invariato)
    output_units: Optional[Units] = None       # NUOVO: None = nessuna conversione
    hint_units: Optional[Units] = None         # NUOVO: fallback se il file non dichiara %MO%
```

```python
# src/gerbyx/units.py
INCH_TO_MM = 25.4
MM_TO_INCH = 1 / 25.4

def normalize_unit_code(value: str) -> str:      # "IN"|"INCH"|"in" -> "IN"; "MM"|"mm" -> "MM"
def units_conversion_factor(src: str | None, dst: str | None) -> float:
    """1.0 se src/dst mancano o coincidono."""
```

```python
# src/gerbyx/processor.py
class GerberProcessor:
    def __init__(self,
                 output_units: Optional[str] = None,   # "MM" | "INCH" | "IN" | None
                 hint_units: Optional[str] = None):    # idem, usato se manca %MO%
        ...

    @property
    def conversion_factor(self) -> float: ...   # calcolato da state.units (o hint) e output_units
```

Regole di risoluzione (in ordine di precedenza):

| `state.units` (da `%MO%`) | `hint_units` | `output_units` | Fattore / comportamento |
|---|---|---|---|
| `IN` | qualsiasi | `None` | 1.0 → comportamento attuale (inch) |
| `MM` | qualsiasi | `None` | 1.0 → comportamento attuale (mm) |
| `IN` | — | `MM` | 25.4 |
| `MM` | — | `IN` | 1/25.4 |
| `IN`/`MM` | — | uguale all'input | 1.0 (nessuna trasformazione, zero overhead) |
| `None` (file senza `%MO%`) | `IN`/`MM` | qualsiasi | usa `hint_units` come unità di input |
| `None` | `None` | qualsiasi | 1.0 + `warning` "unit not declared, assuming …" |
| `None` | — | `None` | 1.0, nessun warning aggiuntivo |

Note di compatibilità:

* `GerberProcessor()` continua a comportarsi **esattamente** come oggi (default `None`).
* `process_file(..., output_units="MM")` è già il default della firma: applicarlo anche al ramo
  Gerber allinea il comportamento alla documentazione esistente ("desired output coordinate unit")
  e al banner della CLI, che oggi dichiara `Output units: MM` anche per i Gerber.
  I sample del repo (`data/copper_top.gbr`, `data/gerber_x3_correct.gbr`,
  `data/smoker_gerbers/*.gbr`) sono tutti `%MOMM*%` → fattore 1.0, nessuna variazione attesa
  nei test esistenti.
* `hint_units` per Gerber replica `ExcellonParser(hint_units=...)`; utile per file legacy senza
  `%MO%` (che lo standard richiede, quindi caso limite).

---

## 5. Passi di implementazione

1. **`src/gerbyx/units.py`** — costanti `INCH_TO_MM` / `MM_TO_INCH`,
   `normalize_unit_code()`, `units_conversion_factor()`. Nessuna dipendenza nuova.

2. **`src/gerbyx/state.py`** — aggiungere `output_units` e `hint_units`
   (`Optional[Units] = None`), più la property `effective_input_units()`
   (`units or hint_units`). Nessun cambio ai campi esistenti.

3. **`src/gerbyx/processor.py`**
   * `__init__(output_units=None, hint_units=None)`; import di `scale` da `shapely.affinity`.
   * property `conversion_factor`: `units_conversion_factor(effective_input, output)`.
   * `set_units()`: oltre a `state.units`, se `output_units` è impostato e il fattore cambia,
     riscalare le shape già presenti in `self.layers` e svuotare `_aperture_shape_cache`
     (rete di sicurezza per file che dichiarano `%MO%` fuori header).
   * `_add_shape()`:
     ```python
     def _add_shape(self, shape):
         if not shape or shape.is_empty:
             return
         factor = self.conversion_factor
         if factor != 1.0:
             shape = scale(shape, xfact=factor, yfact=factor, origin=(0, 0))
         if self.step_repeat:
             x_step = self.step_repeat.x_step * factor
             y_step = self.step_repeat.y_step * factor
             ...  # translate con x_step/y_step già in unità di output
     ```
   * `_instantiate_aperture_block()` (`processor.py:394`): **non** propagare `output_units` al
     processor temporaneo (deve restare in unità file, la scala avviene una sola volta nel parent
     al momento di `_add_shape`). Aggiungere commento esplicito + test di non-regressione.

4. **`src/gerbyx/dispatcher.py`** — `_run_gerber(text, output_units="MM", hint_units=None)` che
   istanzia `GerberProcessor(output_units=..., hint_units=...)`; `process_file()` inoltra i
   parametri già ricevuti. Nessuna modifica al ramo Excellon.

5. **`src/gerbyx/cli.py`** — aggiornare gli help text: `--units` e `--output-units` non sono più
   "Excellon only"; il banner continua a stampare l'unità di output richiesta.

6. **Docs** — `docs/usage.md` (sezione "Units & conversion" con esempio Gerber inch → mm),
   `README.md` quick start, `HISTORY.md` (voce per la prossima release: nuova opzione + nota che
   `process_file`/CLI ora convertono anche i Gerber), e riferimento incrociato in
   `docs/EXCELLON_SUPPORT.md` alla policy di unità condivisa.

---

## 6. Test da aggiungere (`tests/test_units_conversion.py` + estensioni)

| # | Test | Assert |
|---|---|---|
| 1 | Stesso quadrato in inch e in mm con `GerberProcessor(output_units="MM")` | bounds uguali a meno di `1e-9`; area uguale |
| 2 | File inch con default `GerberProcessor()` | bounds invariati `(-0.005, ..., 1.005)` → retro-compatibilità |
| 3 | File inch con `output_units="INCH"` | nessuna conversione (fattore 1.0) |
| 4 | File mm con `output_units="IN"` | bounds = mm / 25.4 |
| 5 | Flash `C,0.010` inch → MM | diametro 0.254 mm (bounds `±0.127` sul flash) |
| 6 | Aperture `R` e `O` e `P` con params inch → conversione delle dimensioni | dimensioni attese in mm |
| 7 | Tracciato con apertura `R` (`_create_stroked_shape`) inch → mm | larghezza traccia 25.4× |
| 8 | Step & Repeat `SRX2Y2I10000J10000` inch → mm | 4 shape, bbox `25.4×25.4` con passo 25.4 |
| 9 | Macro `AM` con literal in inch (`1,1,0.010,0,0`) → MM | diametro 0.254 mm, rotazione/exposure **non** scalati |
| 10 | Regione (`G36/G37`) con archi in inch → mm | bounds attesi, `Polygon` valido |
| 11 | `hint_units="IN"` su file senza `%MO%`, `output_units="MM"` | conversione applicata |
| 12 | File senza `%MO%` e senza hint | comportamento attuale (fattore 1.0) |
| 13 | Aperture block (AB) con `output_units="MM"` | scala applicata una sola volta (no doppia conversione) |
| 14 | `process_file(inch_gerber, output_units="MM")` | `state is None`, bounds in mm |
| 15 | CLI `--output-units inch` su `data/gerber_x3_correct.gbr` | GeoJSON con coordinate in pollici |
| 16 | Regressione: suite esistente completa | `173 passed` (+ nuovi test), resta solo il failure preesistente di `test_flashpads.py` |

Tolleranze: `pytest.approx(..., abs=1e-6)` sui bounds; confronto geometrico con
`unary_union(...).equals_exact(..., tolerance=1e-6)` dove possibile.

### Fixture disponibile: `data/test_issue_75.gcode`

Nel repository è presente un file di test aggiuntivo: **`data/test_issue_75.gcode`** (145 byte).

* **Contenuto verificato**: è **G-code**, non Gerber (`G21` = unità metriche, `G90` = coordinate
  assolute, `M3 S1000.0`, `G0`/`G1` con quote `X/Y/Z`, cambio utensile `T2`/`M6`, `M5`).
* **Stato git**: il file **non è tracciato** (`git ls-files data/` non lo elenca) e non è coperto da
  `.gitignore`: va aggiunto con `git add` perché i test possano usarlo in CI.
* **Uso previsto nel piano**: va incluso come fixture di smoke test per la *unit policy* del
  dispatcher (file metrico `G21` → nessuna conversione attesa), **non** come input della pipeline
  Gerber: non contiene `%FS%`/`%MO%`/`%ADD%` e non è pertinente alla conversione inch→mm
  dell'issue #1. Il nome `issue_75` suggerisce che appartenga a un'altra issue (supporto G-code),
  quindi il suo utilizzo va confermato con il maintainer prima di cablarlo nei test.
* **Test aggiuntivo proposto (#17)**: `process_file(DATA_DIR / "test_issue_75.gcode")` non deve
  sollevare eccezioni e deve essere instradato in modo deterministico dal detector (G-code non è
  né Gerber né Excellon: se il detector non lo riconosce oggi, il test documenta il comportamento
  atteso e serve da guardia per l'eventuale issue #75).

---

## 7. Rischi e mitigazioni

| Rischio | Impatto | Mitigazione |
|---|---|---|
| Doppia conversione nelle aperture block (processor temporaneo) | Geometria 25.4² errata | Non propagare `output_units` al temp processor + test #13 |
| `%MO%` dopo i primi oggetti grafici | primi shape non convertiti | Riscalatura retroattiva in `set_units()` + invalidazione cache aperture |
| Cambio di output per chi usa `process_file`/CLI su Gerber inch | comportamento diverso tra 0.3.0 e nuova versione | Documentare in `HISTORY.md`; default libreria `None` protegge gli utilizzatori diretti di `GerberProcessor` |
| Overhead sulle performance (obiettivo del progetto: +6% già ottimizzato) | `scale()` per shape | Applicare solo se `factor != 1.0`; nei sample MM il ramo è morto → zero regressione misurabile |
| Cache `_aperture_shape_cache` con fattore variabile | shape con unità miste | Invalidare la cache quando cambia `conversion_factor` |
| Unit test esistenti che assumono pollici impliciti | failure a cascata | `output_units` default `None` in libreria; i fixture sono tutti `%MOMM*%` |

---

## 8. Definition of Done

- [ ] Snippet dell'issue produce `(-0.127, -0.127, 25.527, 25.527)` con `output_units="MM"`.
- [ ] `GerberProcessor()` senza argomenti: output identico a 0.3.0 (verificato dal test #2).
- [ ] Test #1–#16 verdi; suite esistente senza nuove failure.
- [ ] `process_file` e CLI convertono i Gerber in base a `--output-units`; help text aggiornati.
- [ ] `hint_units` documentato e coperto da test.
- [ ] `docs/usage.md`, `README.md`, `HISTORY.md` aggiornati.
- [ ] `data/test_issue_75.gcode` committato e usato come fixture di smoke test (#17), con esito
      confermato dal maintainer (file G-code, non Gerber).
- [ ] Nessuna nuova dipendenza; nessun cambio di firma incompatibile.

**Stima**: ~60–90 righe di codice di produzione, ~250 righe di test, 1 giornata di lavoro
(implementazione + documentazione + verifica di regressione).

---

## 9. Ordine di esecuzione consigliato

1. `units.py` (helper + test unitari puri).
2. `state.py` + `processor.__init__` + `conversion_factor` (nessun cambio di comportamento).
3. `_add_shape` (conversione geometria e step&repeat) → test #1–#10.
4. `set_units` retroattivo + AB non propagato → test #11–#13.
5. `dispatcher` + `cli` → test #14–#15.
6. Documentazione e changelog → suite completa (#16).

---

## 10. Esito dell'implementazione

| File | Modifica |
|---|---|
| `src/gerbyx/units.py` | `INCH_TO_MM`, `MM_TO_INCH`, `normalize_unit_code()`, `coerce_units()`, `units_conversion_factor()` |
| `src/gerbyx/state.py` | `PlotState.output_units`, `PlotState.hint_units`, `effective_input_units()` |
| `src/gerbyx/processor.py` | `__init__(output_units, hint_units)`, property `conversion_factor`, `_rescale_shapes()`, conversione in `_add_shape()` (+ offset SR), riscalatura retroattiva in `set_units()`, commento anti-doppia-scala in `_instantiate_aperture_block()` |
| `src/gerbyx/dispatcher.py` | `_run_gerber(text, output_units, hint_units)`, inoltro da `process_file()`, docstring aggiornata |
| `src/gerbyx/cli.py` | help text di `--units` e `--output-units` estesa a entrambi i formati |
| `tests/test_units_conversion.py` | 27 test (helper, parità inch/mm, retro-compatibilità, aperture C/R/O/P, tracciato con apertura R, macro ruotata, apertura block, step&repeat, regione con arco, hint units, dispatcher, CLI, fixture G-code) |
| `docs/usage.md`, `README.md`, `HISTORY.md` | documentazione e changelog |

### Verifica dell'issue

```text
INCH default  (-0.005, -0.005, 1.005, 1.005)        # comportamento legacy, invariato
INCH -> MM    (-0.127, -0.127, 25.527, 25.527)      # atteso dall'issue
MM   -> IN    (-0.005, -0.005, 1.005, 1.005)        # simmetrico, verificato
```

### Note emerse in implementazione

* Il parser `SR` (`parser.py:163`) legge `I`/`J` come numeri grezzi (`float(m.group(3))`),
  senza decodificarli con il formato `%FS%`: **questo è corretto**. La specifica Gerber
  (Rev. 2024.05, §4.12) impone che le distanze SR siano numeri decimali espressi nell'unità
  `MO` e avverte esplicitamente che *non* sono coordinate data:
  "The step distances are not expressed in coordinate data, but in decimals."
  La voce precedente di questo piano che indicava un difetto era errata: vedi
  `docs/UNSUPPORTED_FORMAT_HANDLING_PLAN.md` §1 per la verifica completa.
* La riscalatura retroattiva in `set_units()` copre i file che dichiarano `%MO%` dopo i primi
  oggetti grafici (non conformi, ma presenti in pratica) ed è coperta dal test dedicato.
