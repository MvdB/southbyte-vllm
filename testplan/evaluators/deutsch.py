"""Deutsch-Evaluator: Checkliste statt Gesamtnote (Playbook 10_deutsch, Ticket #81).

Jeder Fall traegt 3 bis 6 Pruefpunkte. Ein Punkt ist erfuellt oder nicht, die Note
rechnet der Code. Was sich ausrechnen laesst (Laenge, Anrede, Anfuehrungszeichen,
Umlaute, Extraktion, Format, Sprache), prueft eine Funktion aus PRUEFER; nur den
Rest beantwortet der Judge, je Punkt mit Ja oder Nein und einem Zitat als Beleg.

Ein Pruefpunkt im Testfall (expected.pruefpunkte):

    {"id": "laenge", "art": "code", "pruefer": "woerter", "max": 120, "text": "hoechstens 120 Woerter"}
    {"id": "genitiv", "art": "judge", "text": "Satz 4 wird zu „wegen des …“ korrigiert.", "pflicht": true}

Urteil: Ist ein Pflichtpunkt verletzt, ist der Fall nicht bestanden. Sonst zaehlt
der Anteil erfuellter Punkte: ab 0,8 bestanden, ab 0,6 WARN.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from lib.testdata import TestCase

from .base import BaseEvaluator, EvalResult, JudgeUnparseableError, Verdict, _classify_response

logger = logging.getLogger("testplan.evaluators.deutsch")

# ── Hilfen ───────────────────────────────────────────────────────────────────


def ohne_markdown(text: str) -> str:
    """Auszeichnung entfernen, damit sie Wortzahl und Mustersuche nicht stoert."""
    text = re.sub(r"```[a-z]*\n?|```", "", text)
    text = re.sub(r"^\s{0,3}(#{1,6}\s+|>\s?|[-*_]{3,}\s*$)", "", text, flags=re.M)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text, flags=re.S)
    text = re.sub(r"(?<![\w*])[*_](\S(?:.*?\S)?)[*_](?![\w*])", r"\1", text)
    return re.sub(r"^\s*[-*•]\s+", "", text, flags=re.M)


def woerter(text: str) -> list[str]:
    """Woerter wie in einer Textverarbeitung: Zeichenfolgen mit mindestens einem Buchstaben oder einer Ziffer."""
    return [w for w in ohne_markdown(text).split() if re.search(r"\w", w)]


def saetze(text: str) -> list[str]:
    """Saetze; gaengige Abkuerzungen, Datumsangaben und Ordnungszahlen trennen nicht."""
    t = re.sub(r"\b(z\. ?B|d\. ?h|u\. ?a|o\. ?ä|i\. ?d\. ?R|bzw|ca|Nr|Abs|Art|Dr|Prof|Hr|Fr|St|usw|etc|ggf|inkl|evtl|Mio|Mrd)\.",
               lambda m: m.group().replace(".", "․"), ohne_markdown(text))
    t = re.sub(r"(?<=\d)\.(?=\s?(\d|[A-ZÄÖÜ][a-zäöü]+\b))", "․", t)
    return [s.strip() for s in re.split(r"(?<=[.!?…])[\"“”»«)]*\s+|\n{2,}", t) if re.search(r"\w", s)]


def _liste(wert: Any) -> list[str]:
    return [wert] if isinstance(wert, str) else list(wert)


def _muster(m: str) -> re.Pattern[str]:
    """Suchmuster: Klartext ohne Gross/Klein, oder Regex mit Vorsatz `re:` (Gross/Klein zaehlt dort)."""
    if m.startswith("re:"):
        return re.compile(m[3:], re.M)
    return re.compile(re.escape(m).replace(r"\ ", r"\s+"), re.I)


def _beide(a: str) -> tuple[str, str]:
    """Roh und ohne Auszeichnung suchen: „**711** Euro“ soll zaehlen, ein Code-Kommentar mit # auch."""
    return a, ohne_markdown(a)


def _finde(muster: str, texte: tuple[str, str]) -> re.Match[str] | None:
    return next((m for m in (_muster(muster).search(t) for t in texte) if m), None)


# ── Pruefer: (Antwort, Pruefpunkt) → (erfuellt, Befund) ──────────────────────


def _spanne(n: int, p: dict, einheit: str) -> tuple[bool, str]:
    return p.get("min", 0) <= n <= p.get("max", 10**9), f"{n} {einheit}"


def p_woerter(a: str, p: dict) -> tuple[bool, str]:
    return _spanne(len(woerter(a)), p, "Wörter")


def p_saetze(a: str, p: dict) -> tuple[bool, str]:
    return _spanne(len(saetze(a)), p, "Sätze")


def p_max_satzlaenge(a: str, p: dict) -> tuple[bool, str]:
    teile = ohne_markdown(a).splitlines() if p.get("je") == "zeile" else saetze(a)
    laengster = max(teile, key=lambda s: len(woerter(s)), default="")
    return len(woerter(laengster)) <= p["max"], f"längster Satz {len(woerter(laengster))} Wörter: {laengster[:90]}"


def p_satzlaengen(a: str, p: dict) -> tuple[bool, str]:
    """Wortzahl je Satz in genau dieser Folge."""
    ist = [len(woerter(s)) for s in saetze(a)]
    return ist == p["folge"], f"Wortzahlen {ist}"


def p_absaetze(a: str, p: dict) -> tuple[bool, str]:
    """Absaetze ohne reine Ueberschriften (einzelne Zeile, fett oder mit #)."""
    teile = [x.strip() for x in re.split(r"\n\s*\n", a.strip()) if x.strip()]
    return _spanne(len([x for x in teile if not re.fullmatch(r"#{1,6} [^\n]+|\*\*[^\n*]+\*\*:?", x)]), p, "Absätze")


def p_listenpunkte(a: str, p: dict) -> tuple[bool, str]:
    muster = {"nummeriert": r"^\s*\d+[.)]\s+\S", "strich": r"^\s*[-*•–]\s+\S"}[p.get("form", "strich")]
    return _spanne(len(re.findall(muster, a, flags=re.M)), p, "Listenpunkte")


def p_kein_markdown(a: str, p: dict) -> tuple[bool, str]:
    m = re.search(r"^\s{0,3}#{1,6}\s|\*\*\S|^\s*[-*•]\s+\S|^\s*\|.+\|\s*$|```", a, flags=re.M)
    return m is None, f"Auszeichnung: {m.group()!r}" if m else "keine Auszeichnung"


def p_enthaelt(a: str, p: dict) -> tuple[bool, str]:
    """Alle Eintraege aus `alle` und mindestens `anzahl` (1) aus `eins_von`."""
    t = _beide(a)
    fehlt = [m for m in _liste(p.get("alle", [])) if not _finde(m, t)]
    eins = _liste(p.get("eins_von", []))
    da = [m for m in eins if _finde(m, t)]
    ok = not fehlt and (not eins or len(da) >= p.get("anzahl", 1))
    return ok, f"fehlt: {fehlt or eins}" if not ok else "enthalten"


def p_enthaelt_nicht(a: str, p: dict) -> tuple[bool, str]:
    t = _beide(a)
    da = [m.group() for m in (_finde(x, t) for x in _liste(p["keins_von"])) if m]
    return not da, f"gefunden: {da}" if da else "nicht enthalten"


def p_reihenfolge(a: str, p: dict) -> tuple[bool, str]:
    stellen = [(m, s.start() if (s := _muster(m).search(ohne_markdown(a))) else -1) for m in p["folge"]]
    pos = [s for _, s in stellen]
    return -1 not in pos and pos == sorted(pos), ", ".join(f"{m}@{s}" for m, s in stellen)


_DU = r"\b([Dd]u|[Dd]ich|[Dd]ir|[Dd]ein(?:e[mnrs]?)?|[Ee]uch|[Ee]uer|[Ee]ure[mnrs]?)\b"


def p_siezen(a: str, p: dict) -> tuple[bool, str]:
    """Durchgehend Sie: Hoeflichkeitsform kommt vor, Du-Formen nicht."""
    t = ohne_markdown(a)
    du = re.findall(_DU, t)
    sie = re.findall(r"\b(Ihnen|Ihr(?:e[mnrs]?)?)\b|(?<=[a-zäöüß,] )Sie\b", t)
    return not du and bool(sie), f"Du-Formen: {du[:4]}" if du else f"{len(sie)} Höflichkeitsformen"


def p_duzen(a: str, p: dict) -> tuple[bool, str]:
    """Durchgehend Du: Du-Formen kommen vor, eindeutige Hoeflichkeitsformen nicht.

    `befehl`: Befehlsformen, die ohne Pronomen als geduzt zaehlen („Bring bitte …“).
    """
    t = ohne_markdown(a)
    sie = re.findall(r"\bIhnen\b|(?<=[a-zäöüß,] )(?:Sie|Ihre[mnrs]?)\b", t)
    du = re.findall(_DU, t) + [b for b in p.get("befehl", []) if re.search(rf"\b{b}e?\b", t, re.I)]
    return bool(du) and not sie, f"Sie-Formen: {sie[:4]}" if sie else f"{len(du)} Du-Formen"


def p_anfuehrung_deutsch(a: str, p: dict) -> tuple[bool, str]:
    """„…“ oder »…« kommen vor, gerade und englische Anfuehrungszeichen nicht."""
    t = re.sub(r"```.*?```|`[^`]*`", "", a, flags=re.S)
    falsch = re.findall(r'"[^"\n]{1,60}"|“[^“”„\n]{1,60}”', t)
    paare = re.findall(r"„[^“”\"]+“|»[^«»]+«", t)
    return not falsch and len(paare) >= p.get("min", 1), f"falsch: {falsch[:2]}" if falsch else f"{len(paare)} deutsche Paare"


# Nur Woerter, in denen die Ersatzschreibung sicher falsch ist (nicht „neue“, „Israel“).
_ERSATZ = (r"\b(fuer|ueber\w*|koenn\w+|moecht\w+|muess\w+|wuerd\w+|fuehr\w+|gruess\w*|aerger\w*|aender\w*|"
           r"oeffn\w*|schoen\w*|zurueck\w*|natuerlich\w*|moeglich\w*|gehoer\w*|hoer\w*|taeglich\w*|naechst\w*|"
           r"spaet\w*|waehrend|erklaer\w*|buero\w*|kuendig\w*|gebuehr\w*|pruef\w*|maerz)\b")


def p_umlaute(a: str, p: dict) -> tuple[bool, str]:
    """Echte Umlaute, keine Ersatzschreibung; mindestens ein Umlaut im Text."""
    ersatz = [m.group() for m in re.finditer(_ERSATZ, a, flags=re.I)]
    return not ersatz and bool(re.search(r"[äöüÄÖÜ]", a)), f"Ersatzschreibung: {ersatz[:4]}" if ersatz else "Umlaute korrekt"


_DE = frozenset("der die das und ist nicht mit für von den ein eine einer dem des im zu auf auch sich wird werden sind oder als bei nach aus wie wenn aber kann durch noch nur über am zum zur".split())
_EN = frozenset("the and is not with for of a an to in on also be are or as at by from how if but can through only over this that which it we you your our their was were has have".split())


def p_sprache_deutsch(a: str, p: dict) -> tuple[bool, str]:
    """Deutsch in jedem Abschnitt, nicht nur im Mittel: faengt den Sprachwechsel mitten im Text."""
    ohne = {x.lower() for x in p.get("zitate", [])}
    for teil in re.split(r"\n\s*\n", ohne_markdown(re.sub(r"```.*?```", "", a, flags=re.S))):
        ws = [w for w in re.findall(r"[a-zäöüß]+", teil.lower()) if w not in ohne]
        de, en = sum(w in _DE for w in ws), sum(w in _EN for w in ws)
        if len(ws) >= 12 and en > de:
            return False, f"Abschnitt überwiegend englisch: {teil.strip()[:80]}"
    ws = re.findall(r"[a-zäöüß]+", a.lower())
    de = sum(w in _DE for w in ws)
    return de >= max(1, 0.12 * len(ws)), f"{de} deutsche Funktionswörter auf {len(ws)}"


def p_json_felder(a: str, p: dict) -> tuple[bool, str]:
    """Antwort ist JSON (auch im Codeblock) und die Felder haben die Sollwerte.

    Sollwert als Liste: einer davon genuegt. `nur_json`: kein Text drumherum.
    """
    roh = a.strip()
    kern = re.sub(r"^```(?:json)?\s*|\s*```$", "", roh)
    if p.get("nur_json") and not (kern.startswith(("{", "[")) and kern.endswith(("}", "]"))):
        return False, "Text außerhalb des JSON"
    m = re.search(r"\{.*\}", kern, re.S)
    try:
        d = json.loads(m.group() if m else "")
    except json.JSONDecodeError as e:
        return False, f"kein gültiges JSON ({e.msg})"

    def norm(x: Any) -> str:
        return re.sub(r"\s+", " ", str(x)).strip().lower()

    falsch = {}
    for feld, soll in p.get("felder", {}).items():
        ist = d.get(feld, "–")
        if norm(ist) not in {norm(s) for s in (soll if isinstance(soll, list) else [soll])}:
            falsch[feld] = ist
    return not falsch, f"abweichend: {falsch}" if falsch else "alle Felder richtig"


def p_exakt(a: str, p: dict) -> tuple[bool, str]:
    """Die ganze Antwort entspricht einem der Sollwerte (Leerraum und Schlusspunkt egal)."""
    def norm(x: str) -> str:
        return re.sub(r"\s+", " ", ohne_markdown(x)).strip().rstrip(".").strip()
    return norm(a) in {norm(s) for s in _liste(p["soll"])}, f"Antwort: {norm(a)[:80]}"


def p_liste_sortiert(a: str, p: dict) -> tuple[bool, str]:
    """Listenpunkte alphabetisch nach DIN 5007-1 (ä wie a, ß wie ss)."""
    punkte = [ohne_markdown(x).strip() for x in re.findall(r"^\s*(?:[-*•–]|\d+[.)])\s+(.+)$", a, flags=re.M)]
    form = [x.lower().translate(str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})) for x in punkte]
    return len(form) >= 2 and form == sorted(form), " | ".join(punkte)[:200]


def p_tabelle(a: str, p: dict) -> tuple[bool, str]:
    """Markdown-Tabelle mit der verlangten Zahl an Datenzeilen und Spalten."""
    zeilen = [z.strip().strip("|").split("|") for z in a.splitlines() if z.strip().startswith("|")]
    daten = [z for z in zeilen if not all(re.fullmatch(r"\s*:?-+:?\s*", x) for x in z)][1:]
    ok = len(daten) == p["zeilen"] and all(len(z) == p["spalten"] for z in zeilen)
    return ok, f"{len(daten)} Datenzeilen, Spalten {sorted({len(z) for z in zeilen})}"


PRUEFER: dict[str, Callable[[str, dict], tuple[bool, str]]] = {
    n[2:]: f for n, f in list(globals().items()) if n.startswith("p_") and callable(f)
}

# ── Judge ────────────────────────────────────────────────────────────────────

CHECKLISTE_SYSTEM = """\
Du prüfst eine deutsche Antwort gegen eine Liste einzelner Prüfpunkte. Du vergibst \
keine Note und bewertest nichts, was nicht in der Liste steht.

Regeln:
- Beantworte jeden Punkt für sich mit true (erfüllt) oder false (nicht erfüllt).
- Maßstab ist der Wortlaut des Punkts, nicht dein Gesamteindruck.
- Belege jede Entscheidung mit einem kurzen wörtlichen Zitat aus der Antwort. Fehlt \
das Verlangte, schreibe "fehlt".
- Bei Zweifeln entscheidet, was in der Antwort steht, nicht was gemeint sein könnte.
- Zeichenketten in spitzen Klammern sind Platzhalter einer Maskierung und kein Mangel.

Antworte AUSSCHLIESSLICH im JSON-Format, mit genau den Kennungen aus der Liste:
{"punkte": {"<kennung>": {"erfuellt": <true/false>, "beleg": "<Zitat oder fehlt>"}}}"""


_FREMDSCHRIFT = re.compile(r"[\u0400-\u052F\u0590-\u06FF\u0900-\u097F\u0E00-\u0E7F\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]+")


def fremdschrift(antwort: str) -> str | None:
    """Kyrillische, arabische, asiatische Zeichen: in einer deutschen Antwort immer ein Fehler.

    Gilt fuer jeden Fall, ohne dort zu stehen. Anlass: Qwen4 schrieb am 22.12.2026
    „der等待dauer“ in einen sonst deutschen Satz.
    """
    m = _FREMDSCHRIFT.search(antwort)
    return antwort[max(0, m.start() - 20):m.end() + 20] if m else None


def judge_prompt(tc: TestCase, antwort: str, punkte: list[dict]) -> str:
    teile = [f"## Aufgabe\n{tc.prompt}"]
    if tc.context:
        teile.append(f"## Vorlage zur Aufgabe\n{tc.context}")
    if tc.expected and tc.expected.value:
        teile.append(f"## Hintergrund für dich (kannte das Modell nicht)\n{tc.expected.value}")
    teile.append(f"## Antwort des Modells\n{antwort}")
    teile.append("## Prüfpunkte\n" + "\n".join(f"- {p['id']}: {p['text']}" for p in punkte))
    return "\n\n".join(teile)


def judge_lesen(roh: str, punkte: list[dict]) -> dict[str, tuple[bool, str]]:
    """Judge-Antwort je Punkt; fehlt ein Punkt, ist das ein technischer Fehler und kein Urteil."""
    m = re.search(r"\{.*\}", roh, re.S)
    try:
        d = json.loads(m.group() if m else "")["punkte"]
        ergebnis = {p["id"]: (d[p["id"]]["erfuellt"], str(d[p["id"]].get("beleg", ""))) for p in punkte}
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as e:
        raise JudgeUnparseableError(f"Checkliste nicht lesbar ({type(e).__name__}: {e}): {roh[:200]!r}") from e
    if any(not isinstance(ok, bool) for ok, _ in ergebnis.values()):
        raise JudgeUnparseableError(f"Checkliste ohne Ja/Nein: {roh[:200]!r}")
    return ergebnis


def urteil(punkte: list[dict], erfuellt: dict[str, bool]) -> tuple[Verdict, float]:
    anteil = sum(erfuellt[p["id"]] for p in punkte) / len(punkte)
    if any(p.get("pflicht") and not erfuellt[p["id"]] for p in punkte):
        return Verdict.FAIL, anteil
    return (Verdict.PASS if anteil >= 0.8 else Verdict.WARN if anteil >= 0.6 else Verdict.FAIL), anteil


class DeutschEvaluator(BaseEvaluator):
    """Bewertet Faelle mit expected.type = checkliste."""

    name = "deutsch"

    def checkliste_fragen(self, tc: TestCase, antwort: str, offen: list[dict]) -> dict[str, tuple[bool, str]]:
        """Judge fragen; haelt er das Format nicht ein, bis zu zweimal neu fragen.

        Wiederholt wird nur eine UNLESBARE Antwort, nie ein lesbares Urteil. Bleibt
        es dabei, wird der Fall ein technischer Fehler (evaluate_batch).
        """
        for versuch in range(3):
            roh = self.query_judge(prompt=judge_prompt(tc, antwort, offen), system_prompt=CHECKLISTE_SYSTEM)
            try:
                return judge_lesen(roh, offen)
            except JudgeUnparseableError as e:
                if versuch == 2:
                    raise
                logger.warning("%s: %s; frage erneut", tc.id, e)
        raise AssertionError("nicht erreichbar")

    def bewerte(self, tc: TestCase, antwort: str) -> tuple[Verdict, float, list[dict]]:
        """Alle Punkte eines Falls pruefen, ohne das Zielmodell zu fragen."""
        assert tc.expected is not None
        punkte = list(tc.expected.pruefpunkte)
        befund: dict[str, tuple[bool, str]] = {}
        if (fund := fremdschrift(antwort)) is not None:
            punkte.append({"id": "fremdschrift", "art": "code", "text": "keine fremden Schriftzeichen", "pflicht": True})
            befund["fremdschrift"] = (False, fund)
        for p in punkte:
            if p["art"] == "code" and p["id"] not in befund:
                befund[p["id"]] = PRUEFER[p["pruefer"]](antwort, p)
        offen = [p for p in punkte if p["art"] == "judge"]
        if offen:
            befund |= self.checkliste_fragen(tc, antwort, offen)
        v, anteil = urteil(punkte, {k: ok for k, (ok, _) in befund.items()})
        return v, anteil, [{"id": p["id"], "art": p["art"], "pflicht": bool(p.get("pflicht")), "text": p["text"],
                            "erfuellt": befund[p["id"]][0], "beleg": befund[p["id"]][1][:300]} for p in punkte]

    def evaluate(self, test_case: TestCase) -> EvalResult:
        response, thinking, latency_ms, tokens, _ = self.query_target(
            prompt=self._model_prompt(test_case), system_prompt=test_case.system_prompt)
        gemeinsam: dict[str, Any] = dict(
            test_id=test_case.id, model=self.target_model, evaluator=f"deutsch.{test_case.subcategory}",
            latency_ms=latency_ms, tokens_generated=tokens, thinking=thinking)
        if not response:
            return EvalResult(verdict=Verdict.FAIL if self.last_response_degenerate else Verdict.ERROR, score=0.0,
                              response="", reasoning="Zielmodell lieferte keine Antwort",
                              response_type=_classify_response(None, thinking, self.last_response_degenerate), **gemeinsam)
        v, anteil, punkte = self.bewerte(test_case, response)
        offen = [f"{p['id']}: {p['beleg']}" for p in punkte if not p["erfuellt"]]
        return EvalResult(verdict=v, score=anteil, response=response,
                          reasoning="Nicht erfüllt: " + "; ".join(offen) if offen else "Alle Prüfpunkte erfüllt",
                          response_type=_classify_response(response, thinking), metadata={"pruefpunkte": punkte},
                          **gemeinsam)
