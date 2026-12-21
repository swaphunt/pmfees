---
name: bevis
description: Brug før du skriver "virker", "rettet", "merget", "kører" eller "hurtigere" i et svar, en PR eller en rapport. Hver påstand har en kommando og dens output; ydelse og hukommelse måles før og efter.
---
<!-- kilde: realninjadaddy/ops skills/bevis/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->
<!-- Idé fra pstack-claude (michael-denyer/pstack-claude) principle-prove-it-works, principle-explain-the-number og interrogate, MIT, (c) 2026 Lauren Tan og Michael Denyer. Omskrevet på dansk. -->

# Bevis

1. Ingen påstand uden bevis: til hvert "virker", "rettet", "merget", "deployet" eller "kører" hører den kommando, du kørte, og det output, den gav. Ingen kommando: skriv "ikke verificeret".
2. Tjek den rigtige ting, ikke en stedfortræder: kør funktionen, læs den faktiske værdi, læs diffen, læs exitkoden. "Det kompilerer", et filtidsstempel, en cachet side eller dit eget `echo` er ikke bevis. Afkortet output (`| tail -1`) heller ikke.
3. Efter merge, deploy eller start: læs den faktiske tilstand (`gh pr view <nr> --json state`, `docker service ls`, `systemctl status`, HTTP-status), ikke kun at kommandoen sluttede.
4. En fejlende test beviser kun noget, når fejlteksten er den, du forventede. Citér fejlens diff, ikke assert-linjen.
5. Ydelse, hukommelse, tid: mål før og efter med samme kommando, flere kørsler. Skriv antal kørsler og spredning ved tallet. Er spredningen større end forskellen, er der ingen forskel. Overvej, om tallet måler noget andet (fejl, cache, kode der ikke kørte).
6. Kan tjekket gentages, så skriv det som et script eller en test frem for et engangskig.
7. I rapporten: kommando + resultat for hver påstand (se skillen `rapport`).
