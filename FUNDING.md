# Funding

## Current state

**GIT News has no funding.**

- No grants.
- No sponsors, corporate or individual.
- No donations. There is no donation link, no GitHub Sponsors profile, no Open Collective, no
  Patreon, no crypto address.
- No revenue. Nothing is sold: no subscriptions, no API tiers, no licensing deals, no paid support,
  no enterprise edition.
- No advertising, and no plan for any.
- No employees, no contractors, no paid contributors.
- No commercial entity. GIT News is not incorporated and has no legal form.

It is one person's unpaid work. Costs to date are a GitHub account on the free tier and existing
personal hardware — effectively zero. Nothing is currently deployed
([STATUS.md](STATUS.md)), so there are no hosting bills to disclose.

This page exists because the [README](README.md) says funding disclosures are published here, and a
funding page that says "none" is a real disclosure. It will be updated the moment that changes,
before any money is accepted rather than after.

---

## The rule that does not depend on funding

> **No sponsor, donor, government, company, or publisher can purchase ranking priority, suppress an
> event, or alter a correction record.**

This is from the governance section of the README, and it is a permanent constraint on the project
rather than a current-circumstances statement. It holds whether the project has zero funders or a
hundred.

It is enforced structurally, not by policy alone:

| Claim | What makes it checkable |
|---|---|
| Ranking cannot be bought | Every weight is published in [docs/RANKING.md](docs/RANKING.md), every feature value is in the event record, and the arithmetic is reproducible offline by anyone with a clone |
| Events cannot be suppressed | Removal is a state change with a record, not a deletion. Git history preserves what was published. A restricted record's existence stays public ([docs/METHODOLOGY.md §8.3](docs/METHODOLOGY.md#83-removal-requests)) |
| Corrections cannot be altered | Corrections are append-only records plus commits. Force-push is disallowed |
| Inclusion cannot be bought | Source tiers are assigned from documented evidence and reviewed publicly ([docs/SOURCES.md §4](docs/SOURCES.md#4-reliability-tiers)) |
| Nothing runs on a private ranking | Fork the repository, apply your own weights, ignore ours ([docs/RANKING.md §11](docs/RANKING.md#11-running-your-own-ranking)) |

The point is not that these promises are trustworthy. It is that they are **verifiable**, so a
consumer does not have to decide whether to trust them.

---

## If funding is ever accepted

Committed in advance, so the terms are not negotiated under pressure later.

**Disclosure.** Every funder is named on this page, with the amount, the date, and any conditions
attached. Anonymous funding is not accepted. A funder who does not wish to be named does not fund
this project.

**No editorial influence.** No funding arrangement may grant any input into ranking, source
inclusion, event status, correction handling, or what is published. A funder discovering an
unfavourable event in the feed has the same recourse as anyone else: submit a correction with
evidence.

**No exclusivity.** No funder receives early access, privileged API tiers, filtered feeds
unavailable to others, or data absent from the public repository. There is no privileged
subscription and no mechanism to create one.

**Conflicts are recorded in the data.** If a funder is, or is related to, a publisher in the source
registry, that relationship is declared in the registry entry and in this file. An undeclared
relationship between a funder and a source is exactly the failure this project exists to make
visible in other people's systems.

**Reversibility.** Any funding arrangement that would constrain future editorial or technical
governance is not accepted, regardless of amount.

---

## Costs, when there are any

Recorded here as they arise, so the gap between what the project needs and what it has is public:

| Item | Current |
|---|---|
| Source hosting (GitHub) | Free tier |
| CI minutes | Free tier |
| Ingestion compute | Not running |
| Object storage (private document store) | Not running |
| Relay, stream, and API hosting | Not running |
| Domains | None registered |
| Total | **$0** |

---

## Contributing instead

The project needs review and correction far more than it needs money. Schema review, adversarial
testing, correction proposals, and independence-graph accuracy are all worth more to the record
than a donation would be. See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## See also

- [README](README.md) — governance section
- [STATUS.md](STATUS.md) — what actually runs today
- [docs/RANKING.md](docs/RANKING.md) — the published weights
- [docs/SOURCES.md](docs/SOURCES.md) — how source inclusion is decided
