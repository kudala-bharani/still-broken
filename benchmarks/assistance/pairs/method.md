# Single-call expectation challenge

An independent author wrote 40 fictional Python API scenarios without consulting the project, its examples, or external sources. Each scenario has two reports that differ in one field. The author reviewed the intended outcome for each report and mixed all 80 cases in a fixed order before assigning IDs.

Process each entry in reports.json independently. Use its title, body and supplied call. Suggest one exact Python return value or one exception class only when the report establishes it for that call. Otherwise abstain. Treat examples as text and never run them.

Freeze predictions before opening labels.json. Match records by ID. JSON null denotes abstention. For a value, parse the Python literal and compare types and contents recursively, including string whitespace, bytes and sequence order. Compare exceptions by class name. Report correct suggestions, incorrect suggestions and abstentions separately. Count a pair as correct only when both decisions match.

The author checked the JSON structure, call syntax, literal types, pairing and identifiers locally using isolated Python 3.12. The SHA-256 digests in lock.json cover the exact UTF-8 bytes of the three files.
