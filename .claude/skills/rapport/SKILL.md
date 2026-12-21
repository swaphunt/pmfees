---
name: rapport
description: Brug når en opgave er færdig, blokeret eller fejlet. Skriver rapporten på dansk som kommentar på PR/issue og slutter med statuslinjen.
---
<!-- kilde: realninjadaddy/ops skills/rapport/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->

# Rapport

Format og regler: afsnittet "Rapporter" i START_HERE. Agent-ID: roster.md.

1. Dansk, kort: hvad er gjort, hvad er testet (kommando + resultat), hvad mangler.
2. Kun antal, ingen navne: ingen domæner, mailadresser eller kunde-/CU-navne.
3. Løsning over ca. 150 linjer (uden tests)? Skriv hvorfor.
4. Læg rapporten som kommentar på PR'en eller issuet med `agent-gh`, aldrig Tues `gh` (ikke kun i chatten).
5. Bed aldrig Tue om at klikke "Ready for review": PR'en er åbnet som klar, og kladde-status betyder intet for lokal merge.
6. Skriv aldrig `@claude` uden backticks.
7. Næste trin? Foreslå et opfølgnings-issue med skabelonen i START_HERE og labels `idea` + `agent:<modtager>`.
8. Afsnittet **Læring** lige før statuslinjen: hvad kan med fordel ændres til næste gang? Højst 3 punkter, hvert med (a) hvad der skete, (b) hvad der ville have hjulpet, (c) hvor det hører hjemme: `prompt`, `skill <navn>`, `CLAUDE.md`, `docs/…`, `test` eller `værktøj`. "Ingen" er et fint svar.
   - Har repoet `docs/laeringer.md`: skriv linjen dér i samme PR med kilden (`rapport #<nr>`), efter forfremmelsesreglen (ops#69). Ellers kun i rapporten.
   - `prompt`-læringer går til chief i rapporten, ikke i repoet.
9. Sidste linje, præcis:
   `status: agent=<id> opgave=#<nr> udfald=<done|pr-open|failed|blocked> [pris=$<x>]`
   `<id>` fra roster.md, aldrig et selvopfundet navn. Ligger issuet i et andet repo end det, du arbejder i: `opgave=<repo>#<nr>` (fx `opgave=ops#71`).
10. Når rapporten er postet som kommentar: dit sidste svar i chatten slutter med præcis én linje i en kodeblok, så Tue kan kopiere den til chief:
    ```
    chief <repo>#<nr>
    ```
    `<repo>` er det korte navn (senderward, lookproof, swaphunt-dev-web, swaphunt-tools, pmfees, swaphunt-content-engine, dmarc-check, ops, ci-runners, social, research-private), og `<nr>` er det issue eller den PR, rapporten står på. Flere rapporter i samme kørsel: én linje pr. rapport.
