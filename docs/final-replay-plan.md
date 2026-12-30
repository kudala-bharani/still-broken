# Does a working comparison make the other version trustworthy?

The [third attempt](confirmation-plan.md) recovered useful coverage on a fresh set of 100 public reports. It still chose two wrong releases among the 98 where the two reviews matched. The public queue and topical set only tested withholding. In 32 separate synthetic pairs there were six mismatches among 24 suggestions. The original comparison in [the first-run record](../benchmarks/confirmation-results.json) stays intact, SHA-256 `2006a20a070f4d944d475967f06d3cd0c654f98ec9252153125ded5500f2c7e2`.

Four of the six failures on these new pairs involve unreliable installation evidence. The program skipped reliability checks whenever a report mentioned a second release. Identifying a working control does not establish that a guess about another run was accurate. Two other errors concern the location of the source lookup and whether a string was used as a list index or was the input itself. Test those obligations separately. Keep agreement and human review in place.

## Final comparison

1. Keep every earlier first attempt. Treat all previously seen cases as regression checks, including the eight deliberately reused historical Click reports.
2. A separate reviewer labels all remaining eligible and previously unseen Click cases from the multiple-version pool. Include a different stratum with one distinct three-part version, the newest 20 eligible reports per upstream repository, taking fewer if exhausted. A lone version could name Python or an unrelated dependency. Use the same prior exclusions, target and second review procedure. Show each stratum, agreement and sensitivity. Estimate release attribution only.
3. Another reviewer without earlier datasets or predictions supplies 24 new pairs evenly split across the four operations and two dimensions. Apply the same browser replay, permission and [exact-match scoring](workflow-plan.md). This tests contrast cases with a known answer, not the frequency of these errors on GitHub. Report correct upgrades lost or gained.
4. Freeze these comparisons before scoring the new groups. Keep error analyses and any subsequent regression testing separate from first-pass numbers. A small gain on real release choices and a cleaner regression score cannot establish live recommendation accuracy.

A useful result must retain all eight supported upgrades on the initial pairs, recover the exact affected release in the clear comparison and withhold the five unjustified upgrades. Keep the risk of missed reports visible. A run with zero recommendations provides no estimate of their precision.
