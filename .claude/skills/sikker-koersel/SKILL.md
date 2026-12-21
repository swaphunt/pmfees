---
name: sikker-koersel
description: Brug før du starter eller stopper processer, baggrundsjob, ventesløkker, tests eller tungt arbejde på maskinerne. Kun egne PID'er, setsid + timeout, ingen belastningstest på swarm-noderne.
---
<!-- kilde: realninjadaddy/ops skills/sikker-koersel/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->

# Sikker kørsel

Rammer: START_HERE (tidsrum, money-maker, mm2-4). Repoets CLAUDE.md kan stramme dem.

1. Stop kun egne processer, via PID eller procesgruppe: `kill -- -<PGID>`. Aldrig `pkill -f`, `killall` eller mønstre.
2. Start længere job i egen procesgruppe med loft: `setsid -w timeout 45m <kommando>` i forgrunden af et baggrundsjob (`run_in_background`); notér PID/PGID. Altid `-w` (`--wait`), eller vent på PID'en: uden den forker `setsid` og returnerer straks, når den selv er procesgruppeleder, fx i en shell med job-kontrol (`set -m`), hvor hver kommando får sin egen gruppe. Det sker også uden `&`: målt 0 s mod 3 s for `sleep 3`. Jobbet melder sig så færdigt, mens processen kører videre (set to gange 21/12, lookproof#443/#446). Tjek en server på porten (`ss -ltnp`), ikke på jobstatus.
3. Ventesløkker: altid `timeout`, vent på PID (`while kill -0 <pid>; do sleep 5; done`), ikke `pgrep -f` (finder løkken selv). Skjul ikke stderr på det testede kald.
4. Ingen belastnings- eller stresstests på money-maker, mm2, mm3 eller mm4. Brug container med CPU-loft (`docker run --rm --cpus=…`) eller CI-runneren.
5. Intet tungt arbejde på money-maker kl. 14:15-14:45 dansk tid. Kl. 10:00-12:00 er kun Senderward-deploy spærret.
6. Tests fra almindelig Bash, ikke via `ctx_execute` (TMPDIR havner i repoet). Ryd midlertidige filer op før commit.
7. Bagefter: tjek at intet, du startede, stadig kører (`ps -o pid,pgid,etime,cmd -g <PGID>`), og stop det.
8. Brug aldrig `git stash`: stash-listen deles af alle worktrees i repoet, så en agent kan poppe en andens ændringer (lookproof#429, 21/12). Gem i stedet med en commit på egen branch, eller brug `git show origin/<hovedbranch>:<fil>` til før/efter.
