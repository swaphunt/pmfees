---
name: deploy
description: Brug når Tue har givet go til deploy. Tjekker tidsrum, kører repoets deploykommando, driftslog og røgtest bagefter.
---
<!-- kilde: realninjadaddy/ops skills/deploy/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->

# Deploy

Deploykommando, tidsrum og hvem der må: repoets CLAUDE.md og Deploy-kolonnen i START_HERE. Kopiér dem ikke herind.

1. Tues go i chatten for netop dette deploy? Ellers stop. Tag og release kræver eget go.
   Opret låsen før deploy: `mkdir -p ~/.local/state/ops && ( set -o noclobber; echo "<agent-id> <opgave> pid=$PPID $(date -Is)" > ~/.local/state/ops/merge-raekke.lock )` (`$PPID` er agentens proces). Slet den efter trin 7. `noclobber` opretter filen atomisk (O_EXCL) og fejler, hvis den findes; subshellen lader `noclobber` stå af. Fejler kommandoen, ejer en anden låsen: vent, eller meld den forældet efter reglen nedenfor; overskriv den aldrig (ikke med `>|`, `rm` eller `cp`; ops#112). Slet kun din egen lås: `grep -q "pid=$PPID " ~/.local/state/ops/merge-raekke.lock && rm ~/.local/state/ops/merge-raekke.lock`. Så venter skills-synk-PR'er (ops#102).
   Rør aldrig en lås, en anden agent har oprettet. Er den over 60 min gammel, og kører dens `pid=` ikke (`kill -0 <pid>`), så meld den forældet i rapporten; Tue eller ejeren fjerner den (lookproof#451).
2. Tidsrum: tjek repoets forbudte vinduer mod dansk tid (`TZ=Europe/Copenhagen date`). Senderward: aldrig deploy 10:00-12:00 (Shopify-scanningen) og 14:15-14:45. Tungt arbejde på money-maker: aldrig 14:15-14:45. Deploy af andre repoer er tilladt 10-12. Inden for et vindue: vent og meld det.
3. Deploy fra frisk hovedbranch med præcis den kommando, repoets CLAUDE.md angiver. Improvisér ikke (ingen `:latest`, ingen fuld stack-deploy, hvor CLAUDE.md forbyder det).
4. Tjek, at alle repoets services kører det nye tag/den nye SHA (`docker service ls --format '{{.Name}} {{.Image}}'`, eller den kontrol repoets CLAUDE.md nævner), og at uberørte services er uændrede.
   Vent på, at opdateringen er færdig, med dette mønster (`return`, ikke `exit`: `exit` i `until` afslutter hele `bash -c`). Exit 124 er timeout: tjek `docker service ps "<service>"`.
   ```
   timeout 10m bash -c 'klar() { for s in "$@"; do [ "$(docker service inspect -f "{{.UpdateStatus.State}}" "$s")" = completed ] || return 1; done; }; until klar "$@"; do sleep 5; done' _ "<service>" …
   ```
5. Røgtest: `scripts/smoke_prod.sh`, hvis repoet har det. Ellers de tjek, CLAUDE.md nævner. Ingen login og ingen formularer bag Turnstile.
   Porten er røgtestens exitkode under `set -o pipefail`, aldrig output gennem `| tail`/`| head`; ikke 0 = fejlet (trin 6) (ops#108).
   Ændrer PR'en en H1 eller anden kendt tekst: grep røgtest-scriptet efter den gamle tekst og ret den i samme PR (senderward#654).
   Ændrer PR'en registry-summary o.l.: tjek også manifest og agent-kort, ikke kun `/openapi.json` (lookproof#451).
6. Røgtest fejler: meld det til Tue med det samme, med output; rul tilbage efter repoets procedure, kun hvis den står der.
7. Driftslog (hvis repoet har en): klokkeslættet tages fra `date` lige efter deploy, ikke fra hukommelsen (senderward#652). egen branch `docs/driftslog-<sha>` fra frisk hovedbranch, PR med `agent-gh pr create`, og når CI er grøn, merge med skillen `merge-pr` på samme go som deployet. Kun driftsloggen for dette deploy; andre PR'er kræver eget go. Driftslog-commits har aldrig Co-Authored-By: `git log -1 --format=%B | grep -i co-authored-by` skal give intet før push (lookproof#446).
8. Afslut med skillen `rapport` (hvad, hvornår, røgtestresultat).
