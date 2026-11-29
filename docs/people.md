# People labels and aliases

`/memory/people` stores names you use for people, so searches understand
them: `{"label": "Linda Chen", "aliases": ["Mom", "妈妈"]}`.

- Labels belong to one person's library. Another household member's "Mom"
  is a different label and never resolves for you.
- A name or alias can be used by only one label per person (409 otherwise).
  Equal names across people never merge.
- When a question mentions a label or alias ("What did Mom cook?"), retrieval
  also searches your other names for that person: semantically, and as
  separate full-text lists, so expansion broadens rather than narrows. Latin
  names match whole words; Chinese, Japanese, and Korean names match as
  substrings.
- Labels are retrieval aids, not identities. Vision models do not assign
  them, and photos are not labeled automatically.
- Creating, editing, or deleting a label requires `memory:correct`.

`external_ref` can hold a link to an authoritative profile in Notion or
Obsidian. OmniMemory does not read or sync it.
