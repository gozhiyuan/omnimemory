# Households and Family sharing

OmniMemory keeps one private library per person. A household adds explicit,
revocable read access for its members. Ownership never changes.

## Membership

- Each person belongs to at most one household.
- `POST /households` creates one; the creator becomes its administrator.
- An administrator issues single-use invitation codes
  (`POST /households/invitations`, valid seven days). Another person redeems one
  with `POST /households/join`.
- `DELETE /households/members/{user_id}` lets a member leave or an administrator
  remove someone. The last administrator cannot leave while others remain.
- Administrators manage membership only. They gain no access to anyone's
  private records.

## Sharing

- Only the owner can share, and only from an interactive session. API keys and
  assistants cannot share; mentioning a spouse in a memory never shares it.
- `POST /memory/grants` with `resource_type` (`source_item`, `processed_context`,
  or `text_memory`) and `resource_id` shares one record with the household.
  Repeating the call returns the same grant.
- Sharing a photo or recording also shares its thumbnails and its own
  single-item description. Episodes and daily summaries that combine several
  items stay private unless they are shared themselves.
- `DELETE /memory/grants/{grant_id}` revokes a grant. Visibility is evaluated at
  query time, so revocation, leaving, or removal takes effect on the next
  request; there is no visibility cache to clear.
- Members can read shared records and download their media; they cannot
  correct, delete, reprocess, or re-share them.

## Current limits

- Semantic (vector) search still returns only the viewer's own records; shared
  records appear in timeline, item, download, and SQL text-search paths.
- Text capture remains private-only at save time; share afterwards.
- The web app does not yet expose household or sharing controls.
- Personal dashboard counts include only the person's own records.
