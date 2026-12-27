# rindscope

*[English version](README.md) · Diese Datei ist die deutsche Fassung.*

Vorhersage der Käsefamilie aus der K-mer-Zusammensetzung des Mikrobioms, durchgängig umgesetzt: ein
Sketcher in Rust, Modelle in Python, ein Go-Inferenzdienst auf ONNX Runtime, ein
TypeScript-Dashboard sowie die Snowflake- und CI/CD-Infrastruktur darum herum.

**Das zentrale Ergebnis ist ein negatives.** Ein vortrainiertes genomisches Sprachmodell unterlag —
eingefroren wie auch nach LoRA-Feinabstimmung — einer logistischen Regression auf gehashten
K-mer-Häufigkeiten. Das wird hier dokumentiert statt verschwiegen, denn bei 98 Proben ist es das
Ergebnis, das die Daten hergeben.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/pipeline-dark.svg">
  <img alt="Die rindscope-Pipeline: ein K-mer-Sketcher in Rust mit 6 881 Mbase in 7,3 s und 446 MB Spitzen-RSS, Modelle in Python mit 63,3 % ausgewogener Genauigkeit gegenüber 41,8 % und 33,3 % beim genomischen Sprachmodell, ein Go-Inferenzdienst mit p50 4,94 ms und 1 659 Anfragen/s sowie ein TypeScript-Dashboard." src="docs/img/pipeline-light.svg" width="100%">
</picture>

## Was es leistet — ehrlich betrachtet

Aus dem K-mer-Profil einer Käse-Mikrobiomprobe sagt das System vorher, aus welcher von **sieben
Käsefamilien mit geschützter Ursprungsbezeichnung (g.U./PDO)** die Probe stammt. Die Familien sind
die technologischen Klassen der Originalstudie:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/families-dark.svg">
  <img alt="Die sieben Klassen mit je 14 Proben: PPC Hartkäse mit erhitztem Bruch (der Schweizer Typ), PPNC gepresster Käse mit nicht erhitztem Bruch, PPS Blauschimmelkäse, PMCF Weichkäse mit Weißschimmelrinde, PMCL Weichkäse mit Rotschmiere, PLCF säuregerinnter Käse mit Weißschimmelrinde, PLCL säuregerinnter Käse mit Rotschmiere." src="docs/img/families-light.svg" width="100%">
</picture>

| Code | Familie | Gerinnung |
| --- | --- | --- |
| `PPC` | Hartkäse, erhitzter Bruch — der Schweizer Typ: Comté, Beaufort, Gruyère | Lab |
| `PPNC` | gepresster Käse, nicht erhitzter Bruch (halbhart) | Lab |
| `PPS` | Blauschimmelkäse (innen geschimmelt) | Lab |
| `PMCF` | Weichkäse mit Weißschimmelrinde | Lab |
| `PMCL` | Weichkäse mit Rotschmiere | Lab |
| `PLCF` | säuregerinnter Käse mit Weißschimmelrinde | Säure |
| `PLCL` | säuregerinnter Käse mit Rotschmiere | Säure |

Die Lochbildung in der PPC-Zeichnung stammt von den Propionsäurebakterien dieser Familie.

**Gemessen: 63,3 % ausgewogene Genauigkeit, Makro-F1 63,8 %** gegenüber einem Zufallsniveau von
14,3 %, validiert mit Leave-one-PDO-out-Kreuzvalidierung über 44 verschiedene Käsesorten. Kein
Modell hat je einen Käse bewertet, mit dem es trainiert wurde.

**Spätblähung, Reifungsfehler oder speziell Emmentaler sagt es nicht vorher.** Zu diesen Labels
existiert kein öffentlicher Datensatz; `data/SOURCES.md` hält diese Recherche und das stattdessen
Gefundene fest.

## Schnellstart

```bash
make onnxruntime        # native Runtime holen (bewusst nicht im Repo: 34-MB-Binary)
make up                 # API und Dashboard bauen und starten
make demo               # die Fünf-Minuten-Demo, live gemessen
open http://localhost:8081
```

`make help` listet alle Targets auf. `make test` führt alle vier Testsuiten aus.

## Gemessene Ergebnisse

Alle Werte wurden auf dieser Maschine gemessen (RTX 5060 Ti, 16 GB VRAM, 31 GB RAM) und sind
samt Messmethode in [`docs/results.md`](docs/results.md) festgehalten.

### Modelle

| Modell | Merkmale | Ausgew. Genauigkeit | Makro-F1 |
| --- | ---: | ---: | ---: |
| **K-mer, logistische Regression (ausgeliefert)** | 8 192 | **63,3 %** | **63,8 %** |
| K-mer, logistische Regression (Forschung) | 703 203 | 58,2 % | 58,9 % |
| K-mer, Gradient Boosting | 703 203 | 53,1 % | 53,3 % |
| DNABERT-S-Embeddings, Mean-Pooling | 768 | 41,8 % | 38,2 % |
| DNABERT-S-Embeddings, Attention-MIL | 768 | 34,7 % | 33,1 % |
| DNABERT-S, LoRA-feinabgestimmt, Attention-MIL¹ | — | 33,3 % | 13,2 % |
| nur Sequenziertiefe (Kontrolle) | 1 | 19,4 % | 11,4 % |
| häufigste Klasse (Kontrolle) | 0 | 0,0 % | 0,0 % |

¹ Nur ein gruppierter Split, nicht 44 Folds; die K-mer-Kontrolle auf demselben Split erreichte 51,6 %.

### Pipeline

| Messung | Wert |
| --- | ---: |
| K-mer-Sketching, 98 Läufe | 6 881 Mbase in **7,3 s** (944 Mbase/s) |
| Spitzen-RSS beim Sketching | **446 MB** (Budget waren 8 GB) |
| Anteil der Dekomprimierung daran | **73 %** — der Grund, warum es keinen GPU-Pfad gibt |
| LM-Inferenz | 554 Reads/s, **1,08 GiB** Spitzen-VRAM |
| LoRA-Feinabstimmung | 0,79 Mio. von 117,9 Mio. Parametern trainierbar, **2,54 GiB** Spitzen-VRAM |
| Inferenzlatenz, 1 Client | p50 **4,94 ms**, p95 6,14 ms |
| Inferenzdurchsatz, 16 Clients | **1 659 Anfragen/s** |
| Übereinstimmung ONNX vs. scikit-learn | max. Abweichung 2,4e-07, 100 % Argmax |

## Vier Erkenntnisse, die den Aufwand wert waren

**1. Weniger Merkmale schnitten besser ab.** Nur die 8 192 informativsten von 703 203 Bins zu
behalten, hob die ausgewogene Genauigkeit von 58,2 % auf 63,3 %. Bei n=98 wirkt das Verwerfen von
99 % der Merkmale regularisierend. Die Auswahl läuft *innerhalb* jedes CV-Folds, der Gewinn ist also
kein Leakage.

**2. Der Engpass war nie die Arithmetik.** Die Gzip-Dekomprimierung macht 5,32 s der 7,30 s langen
Pipeline aus. Ein unendlich schneller GPU-K-mer-Kernel könnte höchstens 27 % der Laufzeit einsparen,
deshalb wurde der im Plan vorgesehene GPU-Pfad nicht gebaut; [ADR
0001](docs/adr/0001-no-gpu-kmer-path.md) hält stattdessen die Messung fest.

**3. Die Latenz steckte in der ONNX-Session, nicht im Graphen.** Eine Session pro Batch anzulegen
kostete bei einer logistischen Regression über sieben Klassen p50 15,9 ms. Eine wiederverwendete
Session plus eine korrigierte Batching-Wartezeit von 1 ms brachte das auf 4,94 ms.

**4. Die ENA bricht Übertragungen stillschweigend ab.** 16 von 89 Downloads kamen unvollständig an,
und ein abgebrochener Transfer sieht aus wie ein sauberes Dateiende. Geschriebene Bytes gegen
`Content-Length` zu prüfen und die md5-Summe zu verifizieren hat es aufgedeckt; ohne diese Kontrolle
hätten die Modelle auf abgeschnittenen Reads trainiert.

## Einschränkungen

- **98 Proben, 44 Käsesorten.** Jede Zahl trägt diese Unsicherheit. Eine ausgewogene Genauigkeit von
  63,3 % über sieben Klassen bei 98 Proben hat ein weites Konfidenzintervall, und die Werte je Klasse
  beruhen auf je 14 Proben.
- **Die Wahrscheinlichkeiten sind nicht kalibriert.** Die mittlere Konfidenz liegt deutlich über der
  Genauigkeit (ECE 0,275 beim Forschungsmodell). Der Dienst weist bei jeder Vorhersage darauf hin,
  statt es zu verbergen.
- **16S-Amplikon, kein Shotgun.** Die Reads stammen aus einem Markergen, „K-mer-Profil“ ist hier also
  eher ein Fingerabdruck der Gemeinschaft als ein Metagenom. Die Architektur verarbeitet
  Shotgun-Reads unverändert; die öffentlichen Daten dazu gibt es noch nicht.
- **Familie, nicht Sorte.** Die g.U.-Familie ist das, was die öffentlichen Metadaten hergeben. Zu
  Emmentaler, Gruyère und Appenzeller existiert überhaupt kein öffentliches Metagenom.
- **Snowflake ist geschrieben, nicht angewendet.** Terraform validiert, der Loader läuft im
  Trockenlauf durch; die SQL-Semantik ist unverifiziert, denn dafür braucht es ein Konto. Die
  Kostenabschätzung steht in [`docs/snowflake.md`](docs/snowflake.md).
- **Kein MLflow-Tracking.** Der Plan sah es vor; die Ergebnisse liegen stattdessen in versioniertem
  JSON und in `docs/results.md`. MLflow läuft in Compose mit, protokolliert aber noch nichts.
- **Die Vorhersageansicht des Dashboards ist In-Sample.** Das ausgelieferte Modell ist auf allen 98
  Proben gefittet, seine Konfidenz dort ist also konstruktionsbedingt zu optimistisch. Die
  Kohortenansicht zeigt Out-of-Fold-Vorhersagen — das sind die ehrlichen.

## Aufbau

| Pfad | Inhalt |
| --- | --- |
| `crates/rindkmer/` | K-mer-Sketcher in Rust: Bibliothek, CLI, 44 Tests, Criterion-Benchmarks |
| `py/` | Training, Evaluation, ONNX-Export, Datenexport fürs Dashboard |
| `go/rindapi/` | Inferenzdienst: HTTP, ONNX Runtime, Batching, Metriken |
| `web/` | Dashboard mit Vite + React + TypeScript, Client aus OpenAPI generiert |
| `api/openapi.yaml` | der API-Vertrag; die CI schlägt fehl, wenn der generierte Client abweicht |
| `sql/` | Snowflake-DDL, Views, Datentests |
| `infra/` | Dockerfiles, Compose, Terraform, Prometheus |
| `docs/` | gemessene Ergebnisse, ADRs, Modelllizenzen, Hardware-Verifikation |
| `data/SOURCES.md` | jede verwendete Accession, verifiziert, mit Lizenz |

## Daten und Lizenzen

ENA-Projekt **PRJEB64600** (MetaPDOcheese), 16S-rRNA-Amplikon, öffentlich. Eine stratifizierte
Teilmenge aus 98 Läufen, 3,66 GB, alle gegen die md5-Prüfsummen der ENA verifiziert. Die
Modelllizenzen sind in [`docs/MODELS.md`](docs/MODELS.md) festgehalten; DNABERT-S steht unter
Apache-2.0. Rohdaten und Modellgewichte liegen nicht in diesem Repository.
