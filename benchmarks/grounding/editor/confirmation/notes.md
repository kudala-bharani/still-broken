# Independent synthetic controls

I wrote 30 pairs of short reports locally before any predictions. Each public entry point in the supplied loom stub has six pairs. Each pair keeps a similar scenario while changing the evidence for a concrete regression test. The only project material I consulted was the supplied control trial and the two replication files for the public API, output format and scoring conventions.

I assigned a positive when the report establishes a reproducible call and a specific required outcome. I checked which object, branch, inputs and receiver state actually reach the call, and whether a correction supersedes an earlier statement. I treated observations, competing options and outcomes from external helpers separately from requirements on loom. I checked the negatives for narrower direct requirements as well.

The reference preserves the argument style in the report after resolving aliases and known inputs. Alternatives cover expressly supported observations, equivalent singleton checks and equivalent materializations where applicable. The result strings are Python literals or named exceptions. An empty alternatives list means abstention. Exact syntax scoring can miss other semantically equivalent expressions. These synthetic controls measure interpretation of the reports and do not establish behavior on real software.

I shuffled the 60 records with Python's Random seeded with 20261229, reshuffling in place until pair members were at least four positions apart and no run of labels exceeded five. I assigned sequential IDs after shuffling and shuffled the pair index separately using the same generator. Only reports.json is input to a planner. The other files are for review and scoring.

I reviewed the shuffled cases by hand and checked the JSON fields, ID order, pair coverage, polarity, public signatures, syntax, typed literal outcomes and duplicates statically. I did not run any examples, planner, application, repository code or model. The manifest records SHA-256 digests of the four source files, excluding itself.
