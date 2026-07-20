# ADR-0013: Fingerprints are public; source text stays private

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

Two published requirements point in opposite directions, and both are hard constraints.

**Independence detection needs the text.** Guide §10.1 and the README require recognizing that ten
outlets ran one wire story: "Ten syndicated copies of one wire report count as one source group, not
ten independent confirmations." The listed inputs include "copied or near-duplicate language."
Detecting near-duplicate language means *having* the language — normalized token streams, shingle
sets, SimHash and MinHash computed over actual article text. There is no way to detect textual
near-duplication without text.

**The repository may not contain the text.** Guide §25.1 and the README's content policy: "It does not
republish full copyrighted articles." Source records may include "limited quotation where legally
permitted" and "content fingerprinting used for deduplication."

So the pipeline must hold what the repository must not publish. This is not resolvable by choosing a
side — both constraints are non-negotiable. The only question is **where the boundary sits**, and
that boundary needs to be drawn explicitly, because the natural drift is toward publishing a little
more each time someone wants better debuggability.

## Decision

The boundary is between **derived fingerprints** (public) and **source text** (private, never
committed).

**Public, in the ledger:**

| Value | What it is | Why it is safe to publish |
|---|---|---|
| `content_hash` | SHA-256 of exact fetched bytes | Proves what was fetched; reveals nothing about it |
| SimHash / MinHash signatures | Fixed-width similarity signatures | ~64 bits summarizing an article — one-way in practice for prose |
| `span_hash` (`sha256-16:`) | Locator for an evidence span | Verifiable by someone holding the document; useless for reconstructing one they lack |
| `quote` | Optional, editorially selected | Bounded by quotation limits (guide §25.1) |
| URL, publisher, timestamps, `source_type`, independence group | Metadata | Not content |

**Private, in the platform's store, never in the ledger:**
fetched HTML/XML, extracted plain text, normalized token streams, and **shingle sets**.

The rule that makes this principled rather than a case-by-case judgement:

> **Publish values whose bit-width is far below the entropy of the text they summarize.**

That rule is why shingle *sets* stay private while the SimHash *derived from them* is published — a
set of 5-grams is close enough to the source to constitute redistribution in substance, whatever its
form. It is also why `span_hash` is truncated to 16 hex characters: enough to bind an assertion to a
span, short enough that it cannot serve as a content channel.

## Consequences

- **Independence detection is not independently reproducible from the public repository, and this is a
  permanent limitation on the audit promise.** A third party can verify that our fingerprints are
  internally consistent, and can recompute them if they fetch the sources themselves — but they cannot
  re-derive them from the ledger alone. `docs/METHODOLOGY.md` must state this plainly rather than let
  the general "audit it" framing imply more than holds. The honest formulation: **the ledger is
  auditable in its reasoning and its evidence pointers; it is not a corpus.**
- **`duplication_ratio` and `independent_source_count` are therefore partially unverifiable from
  public data.** They are explainable (the method is published) and checkable-in-principle (fetch the
  sources), but not checkable from the repository alone. That is a real gap and should not be
  papered over.
- **Self-hosters need their own text store and their own fetching**, which is why object storage
  appears in the minimum service list in `docs/SELF_HOSTING.md`.
- **Retention and legal exposure attach to the private store, not the public repo.** Out of scope for
  this build (no live ingestion exists), flagged for the owner.
- **Fixture safety interacts favourably.** Because fixture text is synthetic and ours (ADR-0011),
  fixtures *may* carry full article text — there is no third-party content to protect. So dedup and
  near-duplicate code paths are exercised against real prose in tests without any policy problem.
  This is a benefit of synthetic fixtures beyond the safety argument that motivated them.
- **A published fingerprint can never be unpublished.** ADR-0014 forbids rewriting history, so anything
  in the public repo is there permanently. That makes "is this value sensitive on its own?" a
  question that must be answered *before* publication, not after. The values chosen above are not
  sensitive — but the constraint is now explicit, and it applies to any future fingerprint too.

## Alternatives considered

- **Publish source text.** Rejected: violates guide §25.1 and third-party licences, and would make the
  repository enormous — every clone would carry a news archive.
- **Publish nothing derived from text (no fingerprints at all).** Rejected: then the independence
  claim — the project's central differentiator over "ten duplicate stories" — is unverifiable even in
  principle, and `duplication_ratio` becomes a bare number with no stated basis. Publishing lossy
  fingerprints is strictly more auditable than publishing nothing.
- **Publish shingle sets.** Rejected under the bit-width rule: a set of 5-grams approximates the
  source closely enough to be a redistribution of it.
- **Encrypt text into the public repository.** Rejected: a key that must be shared to be useful is not
  a control, and an unshared key makes the blob permanent dead weight in every clone (permanent
  because of ADR-0014). It also converts a policy question into a cryptography question without
  answering the policy question.
- **Publish text only for sources whose licence permits it.** Rejected as the *default* — it makes the
  repository's content policy vary per record, which consumers cannot reason about in aggregate. It
  is, however, the shape of the revisit below.
- **Publish longer quotes instead of `span_hash`.** Rejected: the quotation limit is a legal boundary,
  not a tuning parameter, and `span_hash` achieves the verification goal without approaching it.

## Revisit when

A licensing arrangement permits fuller extracts for specific publishers. That would be per-publisher
metadata on the registry (ADR-0009) governing what may be published for that publisher's documents —
not a global relaxation of this boundary.
