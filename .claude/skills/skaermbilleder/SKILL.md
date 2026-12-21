---
name: skaermbilleder
description: Brug når en PR ændrer noget synligt og skal have skærmbilleder (375/1280, lyst og mørkt), eller når skærmbilleder skal ryddes op efter merge.
---
<!-- kilde: realninjadaddy/ops skills/skaermbilleder/SKILL.md. Ret i ops og kør scripts/sync_skills.sh, ikke her. -->

# Skærmbilleder

Repoets CLAUDE.md kan have egne regler (URL, port, sider); de gælder sammen med denne liste.

1. Playwright: brug den, repoets `scripts/smoke_prod.sh` installerer i sin cache uden for repoet (fx `~/.cache/<repo>-smoke`, fast version). Har repoet intet smoke-script: installér på samme måde (`npm install --no-save --prefix ~/.cache/<repo>-smoke playwright@<version>`). Aldrig globalt (ingen `npm -g`, system-pip eller `sudo`), og aldrig i repoet.
   Mangler Playwright-chromium i et venv: brug repoets kendte installation, og skriv stien i repoets docs (lookproof#451).
   Ændres en fælles CSS-klasse, makro eller partial: grep templates efter den, og tag billeder af alle sider, der bruger den, ikke kun opgavens side (swaphunt-dev-web#377).
2. Bredder: 375 og 1280. Temaer: lyst og mørkt. Fire billeder pr. side.
3. Tjek samtidig for vandret overløb på 375 (`document.documentElement.scrollWidth > innerWidth`).
   Mål live i Chromium (`scrollWidth` mod `innerWidth`, `getBoundingClientRect`, lukkede `<details>` ved `#anker`); billeder alene skjuler fejl bag `overflow-x: clip` (swaphunt-dev-web#382, senderward#657).
4. Sider bag Turnstile (fx resultatsider efter en formular): aldrig headless mod prod. Turnstile afviser headless Chromium, og hvert forsøg tæller i afvisningstallene. Kør hovedbranchens kode lokalt med repoets fake-Turnstile (se CLAUDE.md eller README) og rigtige Lookproof-svar, og tag billederne dér.
5. Kun eksempeldata: example.com, example.net, example.org, "Example Co.". Ingen rigtige domæner, adresser eller kundenavne.
6. Læg billederne på en asset-branch (fx `assets/pr-<nr>`), der aldrig merges, og link dem i PR-beskrivelsen. Aldrig i PR'ens egen branch. Branchen er en orphan og må kun indeholde billedmappen: ingen kode, docs eller andre filer fra hovedbranchen (senderward#657).
7. Efter merge: slet asset-branchen (`git push origin --delete "assets/pr-<nr>"`).
