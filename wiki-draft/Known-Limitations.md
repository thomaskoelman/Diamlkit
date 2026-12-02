# Known Limitations

diamlkit is at version 0.0.1. Please be aware of the following.

- **Taxonomy unverified.** The ISO 24617-2:2012 function list was compiled from memory and has not been checked against the standard. Do not rely on it for published work yet.
- **XML names unverified.** The DiAML element and attribute names were written from memory of the standard. A pure-standard DiAML file without diamlkit's `dk:conversation` and `dk:markable` elements cannot be loaded.
- **ELAN export unverified.** It follows EAF 3.0 but has not been opened in ELAN or checked against the schema. Only time-aligned components are supported.
- **XML ids.** For XML output, ids must be valid XML names.
- **XML parsing** uses `xml.etree` and is not hardened against hostile files. Do not load XML from sources you do not trust.
- **Interactive session** is line based. Undo does not edit the text sidecar file, and async plug-ins run through `asyncio.run` per call.
- **Plug-ins run your code.** `--annotator` and `--segmenter` import and execute what you point them at.
- **Segments have no provenance**, so segmenter output is not marked as proposed.
- **Not yet available:** TextGrid and WebVTT/SRT converters, a PyPI release.

The design notes and open questions are in
[`docs/design.md`](https://github.com/thomaskoelman/Diamlkit/blob/main/docs/design.md).
