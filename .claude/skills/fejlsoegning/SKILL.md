---
name: fejlsoegning
description: Brug ved en fejl, en fejlende test, et nedbrud eller uventet adfærd, før du retter noget. Reproducér, find årsagen, ret dér, kør den fejlende sag igen, og skriv reproduktion og bevis i rapporten.
---
<!-- kilde: realninjadaddy/ops skills/fejlsoegning/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->
<!-- Idé fra pstack-claude (michael-denyer/pstack-claude) principle-fix-root-causes og how, MIT, (c) 2026 Lauren Tan og Michael Denyer. Omskrevet på dansk. -->

# Fejlsøgning

Rammer for kørsel og logs: skillen `sikker-koersel` og START_HERE. Repoets CLAUDE.md siger, hvor logs og tests ligger.

1. Reproducér først: én kommando (test, script, request), der viser fejlen. Gem kommandoen og outputtet. Kan den ikke reproduceres: sig det, og ret ikke i blinde.
2. Læs den faktiske tilstand (logs, værdier, `git log` på de berørte filer), før du gætter. Spørg "hvorfor?", indtil svaret er en forkert beslutning i koden eller konfigurationen.
3. Find det første sted, det gik galt, ikke stedet, hvor det blev synligt. Er tilstanden lovlig: håndtér den dér, hvor koden fejlede. Burde den aldrig opstå: find det, der skabte den. En guard, retry, `try/except: pass` eller clamp, der skjuler tilstanden, er ikke en rettelse.
4. Ret årsagen med mindst mulig ændring. Søg efter samme fejl andre steder (`git grep`), og ret mønstret, ikke kun det ene sted.
5. Kør reproduktionen fra trin 1 igen: den skal nu være grøn. Kør derefter repoets tests. Kan det, så gør reproduktionen til en test.
6. Rapport (skillen `rapport`): reproduktionskommando, output før og efter, årsag i én sætning, og hvilket signal (log, alarm, test) der ville have vist fejlen hurtigere.
