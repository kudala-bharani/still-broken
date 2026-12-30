# A second test of release advice

## Questions fixed before running the candidate

Can a release be tied to the failing call? Can the selected assertion observe the difference the reporter cares about? Our baseline is the original [editor audit](workflow.md). We inspected its 150 reports, including the six upgrade mismatches. They and the earlier development studies count as regression tests from this point on.

On the **30 known pairs**, require these conditions together.

- Remove all six mismatches. The clear report with a missing release attribution must regain the exact version. Keep its matching upgrade only if that release actually fails.
- Retain the eight other correctly supported upgrades, including their versions. No new mismatched upgrade, no reduction in the number of exact clear plans allowed, no net loss in paired success.
- On the earlier 90 cases, require no new mismatched upgrades and retain at least the 21 exact plans that previously qualified. Explain any changed recommendations, including a different eligible release.

### New reports

Use the following samples separately. No raw GitHub body, author, email address or user code belongs in the distributed dataset.

1. **Queue.** Take the newest 30 eligible issues from each of three upstream projects, by creation time. Include both open and closed issues. No topic filter.
2. **Targeted.** Use a separate retrieval plan covering the ten supported behaviors, with GitHub searches in the upstream libraries and downstream projects. Exclude the queue and all known issue IDs. Record shortfalls and relevant limitations.
3. **Additional pairs.** Another AI agent wrote 20 synthetic pairs before implementation, restricted to the four affected test families. This is a diagnostic stress test. Keep it separate from public issues.

Both GitHub samples have a creation cutoff of 2026-12-28 21:08:50 UTC. The raw issue intake is the original title and body. Use the same package hints as the public URL importer. No retrieved comments, linked issues, subsequent edits, hand edits, prompt tuning or model calls on the evaluation path. Never execute code from reports. One public issue is one observation. Older issues may appear when newer ones were previously used.

Two AI reviewers label the public samples independently, with the reviewed test definitions and without planner predictions. A ready label needs a matching symptom and sufficient material inputs. A single explicit affected release must be recorded, even if it is unpinned. A truly omitted release may be null. A choice among unresolved releases requires clarification. An unrelated behavior is unsupported. These are AI judgments, not maintainer labels.

Freeze code and input digests before exposing the implementation author to the new examples and outcomes. Record the first evaluation. Any later change makes that sample development material. Compare both raters separately and report their exact agreement, including parameters and release when ready. For a conservative primary result, require both to endorse the full plan before calling it supported. Count disagreements separately. An uncertain label alone cannot establish a wrong recommendation.

### How we count

Run the old and revised offline default planners, automatic Claim check, real TypeScript selection and scope functions, pinned release workers and actual decision policy on the same inputs. Keep the original target hints with a 3.12 fallback. Leave contradictory or unsupported Python targets unresolved. Simulate accepting every available suggestion unchanged. Also verify that an unconfirmed candidate stays hidden. Preserve local-only and agreement-only results on the original audit.

Report proposals, allowed exact plans, upgrades, mismatches and coverage. Show paired changes, including supported advice lost. Count a wrong test, input or reported release as a mismatched plan even if the version suggested happens to be useful. Separate recommendation precision from ability to find eligible reports. A zero denominator is undefined. If no positive reports are present, the sample tests abstention only. A convincing improvement on public issues would require fewer mismatched upgrades with no loss of previously correct ones. A tie is not an improvement.

### Starting record

The previous archive reproduced the complete prior workflow result before edits. The digests are local integrity records. They are not third-party timestamps.

| Input | SHA-256 |
| --- | --- |
| Previous offline ZIP | `0cc96d24fdc4e65cb0f9465a4990edeeaac41bd22188533c3bed9e8a5f221037` |
| Original 150-case scorecard | `bd5550bb7bd83053dc4f7ef1e590faccc05e153ba32da75b15df37a37356363e` |
| Original service | `595ef7175a0b60825b62d373bec0ccc209773d523f1bb846eabebf93e96dcb1b` |
| Original input review | `5477e26f2e5a82397f23c66ff9b0abab7694e86fee686b90ac7d481717ed7c48` |
| Browser policy | `d946570e3cfc619070ba4ebe2ad0e04987587a4673d46a335e173c6fd3fc2ee2` |
| Queue exclusions | `dbd86f9e0266422b1f34a95ba41e72708f12726587022216875cd02a3efba6c5` |
| Queue reports | `1b921b5f9a33e95d58a3247225e14833c90235a33198dd5080ab4f4831b9c73c` |
| New diagnostic pairs | `25a97f22d3b4a8f32985f397afa1940118ae4c14d6cf1cdbf3ac36fab6bf91f2` |
| Corresponding reference plans | `c03238577c3bc9293d7e917adefba6ea1ae3d8168ac0f8e6bcbf8db239f60bed` |
