# DataPulse — deutsche Fassung

Diese Datei enthält die deutschen Texte zum Projekt: die Kurzfassung für das
README, den Absatz für Lebenslauf und Anschreiben, den Satz zur
Ausbildungsrichtung und einen optionalen LinkedIn-Absatz. Alle Aussagen sind am
tatsächlich gebauten Stand geprüft; wo etwas nicht umgesetzt oder nicht gemessen
ist, steht das ausdrücklich dabei.

## README-Überblick (Kurzfassung)

**Zweck:** DataPulse verarbeitet tägliche Kassen- und Transaktionsdaten, wie sie
im Einzelhandel anfallen, und macht daraus wiederholbare Tagesauswertungen.
Fehlerhafte Zeilen blockieren den Import nicht, verschwinden aber auch nicht
unbemerkt: Sie werden mit Zeilennummer und Fehlercode aussortiert. Wird eine
konfigurierbare Fehlergrenze überschritten, bricht der Lauf ab und wird als
fehlgeschlagen protokolliert.

**Was das Projekt zeigt:** Prüfung von Kopfzeile und Feldern, die Unterscheidung
zwischen Duplikat und Konflikt, einen Ladevorgang, der Daten und Laufstatistik in
einer Transaktion schreibt und im Fehlerfall vollständig zurückrollt,
Importprotokolle mit Prüfsumme der Datei sowie Kennzahlen zu Nettoumsatz,
Transaktionsanzahl und Datenqualität. Das Dashboard ist schreibgeschützt: Es
verbindet sich mit einer Datenbankrolle, die nur Ansichten lesen und
Auswertungsfunktionen aufrufen darf.

**Trockenlauf ohne Datenbank:** `datapulse check DATEI` prüft eine CSV-Datei
mit denselben Regeln wie der Import und sagt vorher, wie viele Zeilen
angenommen, als Duplikat übersprungen und mit welchem Grund aussortiert würden –
ohne Datenbankverbindung. Dieselbe Prüfung läuft auf der Projektseite direkt im
Browser (Pyodide), sodass eine Datei ohne Installation getestet werden kann.

**Stack:** Python 3.12, pandas 3.1, SQLAlchemy 2.1 mit psycopg 3, PostgreSQL 16,
Alembic 1.20, Typer 0.29, Streamlit 1.68, pytest 9.2, Ruff 0.17. Eine
`compose.yaml` für PostgreSQL und Dashboard ist enthalten; sie wurde in der
Build-Umgebung nicht ausgeführt, weil dort kein Docker-Daemon verfügbar war.

## Für Lebenslauf und Anschreiben

DataPulse ist ein Portfolio-Projekt aus dem Bereich Datenverarbeitung: eine
ETL-Strecke in Python, die tägliche Transaktionsdaten eines fiktiven
Einzelhändlers einliest, prüft und in PostgreSQL für Auswertungen bereitstellt.
Im Mittelpunkt stehen nachvollziehbare Importläufe: ungültige Zeilen werden mit
Zeilennummer und Fehlercode aussortiert, doppelte Datensätze erkannt, und
Geldbeträge werden als `Decimal` beziehungsweise `NUMERIC` geführt statt als
Gleitkommazahl. Ein schreibgeschütztes Dashboard macht daraus wiederholbare
Tageskennzahlen. Das Projekt zeigt, wie Datenvalidierung, wiederholbare Importe
und belastbare Auswertungen zusammenhängen.

## Ausbildungsrichtung

DataPulse stützt die Bewerbung auf die Fachrichtung Daten- und Prozessanalyse des
Ausbildungsberufs Fachinformatiker/in, weil Prüfung der Quelldaten, Messung der
Verarbeitungsschritte und nachvollziehbare Auswertung darin zusammenkommen.

## Optional: Absatz für LinkedIn

DataPulse verarbeitet Beispieldaten mit Python und SQL. Das Projekt zeigt
Datenvalidierung, Duplikaterkennung und nachvollziehbare Auswertungen. Mein
Beitrag: [konkreten Beitrag ergänzen]. GitHub: [Link zum Repository].

## Gemessene Werte (nur was tatsächlich gemessen wurde)

Ein Lauf mit 102.000 Zeilen (100.000 gültige Zeilen, 1.000 Duplikate, 1.000
fehlerhafte Zeilen) ergab auf der Build-Umgebung: 20,09 Sekunden Laufzeit,
rund 5.078 Zeilen pro Sekunde, 47,65 MB Spitzenlast im Python-Heap. Die Summen
stimmten exakt mit dem vorab erzeugten Erwartungswert überein (Nettoumsatz
156.202.093,45 EUR, 55.448 Transaktionen). Diese Zahlen gelten für genau diese
Umgebung; Befehl und Rohdaten stehen in `docs/performance.md`.

Zur Indexmessung, ebenfalls gemessen und nicht behauptet: Der Index auf
`sales_lines(sold_at, store_id)` beschleunigt eine Abfrage über vier Stunden von
6,72 ms auf 0,61 ms, hilft bei einer Abfrage über vier von sieben Tagen aber
nicht, weil PostgreSQL dort zu Recht einen sequenziellen Scan wählt.

## Eigenbeitrag

Der Absatz zum eigenen Beitrag ist bewusst offen gelassen. Die Umsetzung, die
Tests und die Messungen sind mit KI-Unterstützung entstanden; das ist auch im
englischen README unter „License, authorship and credits" so angegeben. Für
Lebenslauf und Anschreiben gehört deshalb ein Satz dazu, was tatsächlich selbst
beigetragen wurde, zum Beispiel: „Eigener Beitrag: Datenmodell, Validierungsregeln
und Testfälle". Bitte erst eintragen, wenn es zutrifft.

## Was dieser Text bewusst nicht behauptet

* Keine Produktionsreife und kein Einsatz mit echten Kundendaten: die Daten sind
  synthetisch, das Dashboard hat keine Anmeldung.
* Keine Zertifizierung und keine Aussage zu Barrierefreiheit.
* Keine Laufzeit- oder Durchsatzversprechen über die gemessene Umgebung hinaus.
* Keine Aussage, dass die Compose-Variante bereits ausgeführt wurde.
