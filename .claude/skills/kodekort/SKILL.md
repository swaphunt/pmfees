---
name: kodekort
description: Brug når du skriver eller opdaterer docs/kodekort.md, eller når en PR flytter eller tilføjer noget på øverste niveau (mappe, side, modul, tal-kilde, fælles komponent). Kortet skal opdateres i samme PR.
---
<!-- kilde: realninjadaddy/ops skills/kodekort/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->

# Kodekort

`docs/kodekort.md` er repoets kort over koden: fast fil, 40-80 linjer. Agenter læser det før de grep'er (skillen `start-opgave`).

## Format

Afsnit i denne rækkefølge, én linje pr. punkt, stier i backticks:

1. **Hvor ligger hvad**: øverste mapper og moduler, hvad hver rummer.
2. **Skal du X, så start i Y**: opgavetype til første fil (fx "ny side" til `src/pages/`).
3. **Én kilde til tal**: hvert tal (pris, grænse, antal) med filen, der ejer det, og testen, der låser det.
4. **Fælles komponenter, der rammer mange sider**: ændres de, ændres mange sider; nævn dem.
5. **Sikkerhedskritiske filer**: auth, betaling, secrets, deploy; ret kun med ekstra omhu.

Ingen værdier, der kan forældes (versionsnumre, linjenumre, antal filer). Kun stier og regler.

## Regel

Flytter eller tilføjer en PR noget på øverste niveau (mappe, side, modul, tal-kilde, fælles komponent, sikkerhedskritisk fil), opdateres kodekortet i samme PR. Reviewer afviser ellers.

## Tjek

`check_kodekort.py` (kopieret ind ved siden af denne fil af `sync_skills.sh`) fejler, hvis en sti i backticks ikke findes. Kør det lokalt og i repoets CI:

```sh
python3 .claude/skills/kodekort/check_kodekort.py
```

Repoer uden CI-trin kører det lokalt før PR og skriver resultatet i rapporten.
