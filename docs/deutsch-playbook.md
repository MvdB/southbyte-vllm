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

## Offen

- Fachliche Durchsicht aller Fälle durch einen Menschen
- Kalibrierung mit starken, mittleren und schwachen Modellen über drei Seeds; Fälle streichen, die
  alle bestehen oder an denen alle scheitern
- Judge gegen Mensch und Zweit-Judge messen (`judge_pruefung.py`)
