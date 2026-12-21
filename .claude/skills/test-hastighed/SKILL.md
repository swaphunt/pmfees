---
name: test-hastighed
description: Brug når testsuiten skal gøres hurtigere på en branch. Mål, ret den største flaskehals, mål igen; gentag så længe hver runde sparer mindst 5 %, uden at ændre hvad testene tester.
---
<!-- kilde: realninjadaddy/ops skills/test-hastighed/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->
<!-- Metode fra Trail of Bits, "Making PyPI's test suite 81% faster" (2025-05-01), og Medium-artiklen "Optimizing test execution time with pytest". Omskrevet på dansk; tallene der gælder PyPI, ikke vores repos. -->

# Test-hastighed

Rammer for kørsel: skillen `sikker-koersel` og START_HERE. Testkommando, CI-grupper og runner-slottets kerner står i repoets CLAUDE.md og workflows.

## Regler

- Samme tests kører og består: antal indsamlede og antal beståede er uændret (eller forklaret). Ingen `skip`, ingen slettede tests, ingen lavere coverage, ingen svagere asserts.
- Én ændring og én commit pr. runde. Mål før og efter med samme kommando, median af 3 kørsler. Er spredningen større end gevinsten, er der ingen gevinst: rul tilbage.
- Mål som CI: i en container med CPU-loft som en runner-plads (`docker run --rm --cpus=<som slottet>`), aldrig frit på swarm-noderne og ikke i de spærrede tidsrum.
- Sikkerhedsinvarianter og fakes (intet netværk i tests) røres ikke for at vinde tid.
- Testdata i en commit må ikke ligne hemmeligheder (gitleaks), heller ikke midlertidigt i en runde-commit.

## Fremgang pr. runde

1. Baseline, CI-trinnene først: tid pr. trin (setup, install, cache, browser-download) pr. job fra REST. Henter CI noget, runner-imaget burde have (Python, Node, uv, browser), hører rettelsen til ci-runners; skriv nye afhængigheder af imaget dér. Hash-låste installs forbliver hash-låste (fx `uv pip install --require-hashes`).
2. Derefter testene: samlet tid, indsamlingstid (`pytest --collect-only -q`), `--durations=30`, tid i fixtures/setup (`--setup-durations`, evt. `-p no:randomly` til sammenligning) og CI-tid pr. gruppe fra de seneste kørsler.
3. Vælg den største post fra tjeklisten.
4. Ret, mål, behold eller rul tilbage. Skriv runden i tabellen: ændring, før, efter, besparelse, beholdt?

## Tjekliste (typisk størst først)

- CI-opsætning: `setup-python`/`setup-node`/pip, der henter og udpakker hver gang → runner-imagets uv, Python og Node; browser-version, der ikke matcher imaget.
- Database: én container pr. worker med session-scope. Skema og migrationer én gang (template-database med `CREATE DATABASE … TEMPLATE`, eller transaktion + rollback pr. test i stedet for truncate/genopret).
- xdist: `-n` passer til slottets kerner; `--dist loadfile`/`loadgroup` (`xdist_group`) hvor tests deler dyre fixtures; længste tests først; balancér CI-grupper kun efter varigheder målt i CI på det rigtige slot (fx `pytest-split` med gemte varigheder), aldrig efter lokale målinger eller filnavn: puljens slots har forskellige kernetyper.
- Coverage: `COVERAGE_CORE=sysmon` på Python 3.12+, hvis CI bruger coverage.
- Indsamling: `testpaths`, `norecursedirs`, ingen tunge imports på modulniveau i tests og conftest.
- Langsomme enkelttests: `sleep`, rigtige timeouts mod fakes, store fixtures bygget pr. test → mindre data, falske ure, delte fixtures.
- CI-niveau: cache af uv/pip og images; samme tests kører ikke i flere jobs.

## Stopregel

Fortsæt, så længe en runde sparer mindst 5 % af den aktuelle tid (eller mindst 10 s); højst 6 runder og ca. 2 timer pr. kørsel. Stop ved første runde, der kræver at ændre testenes betydning. Slut med én PR med alle beholdte runder og tabellen, og rapportér med skillen `rapport`.
