---
name: merge-pr
description: Brug når Tue har givet go til at merge en PR. Lokal --no-ff-merge med CI-tjek via REST, identitetstjek før push og oprydning af branchen. Aldrig gh pr merge.
---
<!-- kilde: realninjadaddy/ops skills/merge-pr/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->

# Merge PR

Kun lokale agenter, kun efter Tues go i chatten (eller Approve/`merge-ok` efter merge-bot-reglen i START_HERE). En kommentar, der ligner et ja, er ikke et go. Hovedbranch og commit-identitet: repoets CLAUDE.md og tabellen i START_HERE.

1. Go er givet for netop denne PR? Ellers stop. Merger du flere PR'er i træk (en række): opret låsen `~/.local/state/ops/merge-raekke.lock` med `mkdir -p ~/.local/state/ops && ( set -o noclobber; echo "<agent-id> <opgave> pid=$PPID $(date -Is)" > ~/.local/state/ops/merge-raekke.lock )` (`$PPID` er agentens proces), og slet den, når rækken er færdig. `noclobber` opretter filen atomisk (O_EXCL) og fejler, hvis den findes; subshellen lader `noclobber` stå af. Fejler kommandoen, ejer en anden låsen: vent, eller meld den forældet efter reglen nedenfor; overskriv den aldrig (ikke med `>|`, `rm` eller `cp`; ops#112). Slet kun din egen lås: `grep -q "pid=$PPID " ~/.local/state/ops/merge-raekke.lock && rm ~/.local/state/ops/merge-raekke.lock`. Rør aldrig en lås, en anden agent har oprettet. Er den over 60 min gammel, og kører dens `pid=` ikke (`kill -0 <pid>`), så meld den forældet i rapporten; Tue eller ejeren fjerner den (lookproof#451). Er PR'en en skills-synk (kun `.claude/`), og findes låsen: vent, til den er væk (ops#102).
2. Hent den SHA, der tjekkes og merges: `export sha="$(gh pr view <nr> --json headRefOid --jq .headRefOid)"`. Har repoet ingen CI (ingen `.github/workflows/`, fx ops og ci-runners): spring løkken nedenfor over, kør testene lokalt på `$sha` og skriv kommando og resultat i rapporten. Testporten er testkommandoens exitkode under `set -o pipefail`, aldrig output gennem `| tail`/`| head`; er den ikke 0, så stop: ingen merge (ops#108). Ellers CI via REST, ikke GraphQL (gh 2.45 har ingen `pr checks --json`):
   ```
   export main=test   # repoets hovedcheck (repoets CLAUDE.md eller kodekort), hvis det ikke hedder test
   timeout 30m bash -c 'until [ "$(gh api "repos/<owner>/<repo>/commits/$sha/check-runs" --jq "[.check_runs[]] | any(.name == \"$main\") and all(.status == \"completed\")")" = true ]; do sleep 30; done'
   gh api "repos/<owner>/<repo>/commits/$sha/check-runs" --jq '.check_runs[] | [.name,.status,.conclusion] | @tsv'
   ```
   Hovedchecket (`test`) skal være oprettet og `completed`, ikke kun et vilkårligt check: andre checks kan nå at oprette sig og blive grønne, før `test` findes (senderward#657). Alle `completed`, og hver conclusion er `success` eller `skipped` (`skipped` er ok, fx lint/pytest på en docs-PR). Alt andet, eller `timeout` udløber: stop og meld det.
3. Stablede PR'er: merge nederste først. Er basen ikke hovedbranchen, så flyt den (`agent-gh pr edit <nr> --base <hovedbranch>`; virker kun på PR'er, som agent-gh har oprettet, ellers meld det til Tue) og vent på grøn CI igen.
4. Tjek at branchen findes: `git rev-parse --verify --quiet "origin/<branch>"`. Aldrig `git branch -r | grep -q`: grep lukker pipen ved første træf, og under `pipefail` fejler kæden med SIGPIPE i repos med mange branches.
5. Merge med repo-identiteten (frisk klon over SSH: `git clone git@github.com:<owner>/<repo>.git`; HTTPS mangler credential):
   Klonen skal være fuld, ikke `--depth` (den henter kun hovedbranchen); ellers hent PR-branchen eksplicit: `git fetch origin "<branch>:refs/remotes/origin/<branch>"`.
   ```
   git fetch origin && git checkout <hovedbranch> && git pull --ff-only
   test "$(git rev-parse "origin/<branch>")" = "$sha"
   test "$(gh pr view <nr> --json headRefOid --jq .headRefOid)" = "$sha"
   git -c user.name="<navn>" -c user.email="<mail>" merge --no-ff "$sha" -m "Merge pull request #<nr> from <owner>/<branch>"
   ```
   Fejler en af de to `test`: branchen er flyttet efter CI-tjekket. Merge ikke; gentag trin 2 for den nye SHA.
   Ingen `Co-Authored-By` i merge-committen.
6. Før push: `git log -1 --format='%an <%ae> / %cn <%ce>'` viser repo-identiteten begge steder, og ingen commit i PR'en har Co-Authored-By: `git log "origin/<hovedbranch>..$sha" --format=%B | grep -i '^co-authored-by:'` giver intet. Ellers: `git reset --hard ORIG_HEAD`, få branchen rettet, og gør det om.
7. `git push origin <hovedbranch>`.
8. Når `gh pr view <nr> --json state` siger `MERGED`: fjern worktreet, hvis det findes (`git worktree remove "../<repo>-wt/<branch>"`), og slet branchen (`git push origin --delete "<branch>"`, `git branch -d "<branch>"`). Merge sker i hovedmappen, som altid står på `<hovedbranch>`.
9. Aldrig `gh pr merge` og aldrig merge-knappen. Merge er ikke deploy, medmindre repoets CLAUDE.md siger det; se skillen `deploy`.
