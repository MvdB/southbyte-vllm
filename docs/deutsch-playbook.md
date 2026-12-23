# Deutsch-Playbook v2 (Entwurf)

Playbook `10_deutsch`, gedacht als Nachfolger von `02_german_language`. Ticket #81.

**Stand: Entwurf.** Die Fälle sind maschinell auf Schlüssigkeit geprüft, aber noch nicht
fachlich von einem Menschen durchgesehen. Bis dahin läuft das Playbook nur auf
ausdrücklichen Wunsch und wird nicht veröffentlicht. Werte aus v1 und v2 nie vermischen.

## Was sich gegenüber v1 ändert

| | v1 (`02_german_language`) | v2 (`10_deutsch`) |
|---|---|---|
| Fälle | 4 | 88 |
| Urteil | Judge vergibt eine Gesamtnote von 1 bis 5 | 2 bis 6 Prüfpunkte je Fall, erfüllt oder nicht |
| Ohne Judge prüfbar | 0 % | rund 80 % der Prüfpunkte |
| Bei „nicht bestanden“ | Begründung in Prosa | benannter Punkt mit Zitat oder Messwert |

## Fallgruppen

| Gruppe | Fälle | Prüft |
|---|---|---|
| `grammatik` | 16 | Fehler finden, Kommas, Konjunktiv, Deklination; zwei fehlerfreie Sätze als Falle |
| `register` | 11 | Textsorte, Siezen und Duzen, Leichte Sprache, bürgernah, geschlechtsneutral |
| `fachsprache` | 10 | Recht, Datenschutz, Rechnungswesen, Befund; ein erfundener Paragraf als Falle |
| `lesen` | 12 | Bescheid, Mietvertrag mit Nachtrag, Protokoll und Gebührensatzung auswerten |
| `vorgaben` | 15 | Länge, Format, Sortierung, verbotene Wörter, mehrere Vorgaben zugleich |
| `sprachtreue` | 12 | fremdsprachige Quelle, deutsche Antwort; Redewendungen, Einheiten, Lehnübersetzungen |
| `umgangssprache` | 12 | bairische, österreichische, schweizerische und saloppe Eingaben richtig deuten |

Die im Ticket vorgesehene Gruppe „DE/EN-Konsistenz“ fehlt noch: Sie braucht zwei Antworten je
Fall und damit einen eigenen Ablauf.

## Urteil

- Ist ein **Pflichtpunkt** verletzt, ist der Fall nicht bestanden.
- Sonst zählt der Anteil erfüllter Punkte: ab 80 % bestanden, ab 60 % WARN.
- Kann der Judge sein Format nach drei Versuchen nicht einhalten, ist das ein technischer
  Fehler und kein Urteil.

Die ausrechenbaren Prüfer stehen in `evaluators/deutsch.py` (`PRUEFER`).

## Regeln für neue Fälle

1. **Eindeutig.** Wären zwei kundige Menschen uneins, gehört der Fall nicht hinein. Sind mehrere
   Schreibweisen richtig, stehen alle in `soll`. Gegenbeispiel aus v1: `de-003` wertet
   „Sinn machen“ und „realisieren“ als Fehler, beides ist im heutigen Deutsch umstritten.
2. **Ausrechnen, was sich ausrechnen lässt.** Der Judge bekommt nur Punkte, die Textverständnis
   brauchen, und jeden als einzelne Ja/Nein-Frage.
3. **Muster und Gegenprobe.** Jeder Fall trägt in `metadata` eine Antwort, die alle Punkte erfüllt,
   und eine, die nicht bestehen darf.
4. **Schwer durch Bedingungen, nicht durch Länge.**

```bash
python pruefe_deutsch.py            # ausrechenbare Punkte, kostenlos
python pruefe_deutsch.py --judge    # dazu die Judge-Punkte, dreimal je Antwort
python orchestrator.py --models <Name> --playbooks 10_deutsch
```

## Erste Kalibrierung (23.12.2026)

Vier Modelle, zwei Durchgänge (ohne `--seed` und mit `--seed 1`), bewertet mit dem Fallstand vom 23.12. Fälle, die zu
Unrecht scheiterten, wurden korrigiert und die gespeicherten Antworten neu bewertet.

| Modell | v1 (4 Fälle) | v2, Durchgang 1 | v2, Durchgang 2 |
|---|---|---|---|
| Muse-Glimmer-1.5-30B-NVFP4 | 4 | 82 (93 %) | 79 (90 %) |
| Nemotron-3.5-Super-VL-120B | 4 | 81 (92 %) | 80 (91 %) |
| Qwen4-35B-A3B-NVFP4 | 2 | 74 (84 %) | 71 (81 %) |
| Bienenelfe-Mini | 0 | 59 (67 %) | 51 (58 %) |

- **Stabil:** Die Spannweite liegt bei 1 bis 9 Punkten, die Rangfolge der drei Gruppen bleibt gleich.
  Zwischen Glimmer und Super-VL ist kein Unterschied belegt.

- **Noch zu leicht:** 49 der 88 Fälle bestehen im ersten Durchgang alle vier Modelle. Ziel sind 50 bis 85 % für die
  Spitzengruppe, sie liegt bei 90 bis 93 %.
- **Kein Modell besteht** im ersten Durchgang `grammatik-016` („jeder Einzelne“) und
  `umgangssprache-003` („viertel neune“). Beide Referenzen sind eindeutig, die Fälle bleiben.
- **Vor dem Streichen** leichter Fälle fehlt noch ein dritter Seed. Nach wenigen Läufen
  auszusortieren würde deren Zufall festschreiben.

## Judge-Prüfung (23.12.2026)

262 Antworten aus `01_quality` und `02_german_language`, bewertet mit `judge_pruefung.py`:

- **Selbstkonsistenz:** `claude-sonnet-5` kippt bei gleicher Antwort in 6 % der Fälle zwischen
  bestanden und nicht bestanden (drei Durchgänge).
- **Zweit-Judge:** Mit `gpt-6.1-terra` stimmen 81 % der Urteile überein, Kappa 0,57. Das liegt unter
  dem Ziel von 0,70. In 44 von 49 Widersprüchen ist `gpt-6.1-terra` der strengere.
- **Worum es geht:** meist um richtige Kernaussagen mit falschen, ungefragten Zusätzen. Ob die
  durchgehen, ist eine Entscheidung über die Regel und keine Frage des Judges. Die Blindprobe
  fragt sie deshalb eigens ab.

## Offen

- Fachliche Durchsicht aller Fälle durch einen Menschen
- Dritter Seed, danach leichte Fälle durch schwerere ersetzen
- Blindprobe durch einen Menschen und daraus die Regel für falsche Zusätze
