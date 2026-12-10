# Schema: node types for this map

Closed set. A new type needs a reason written here first.

| type | Where | Frontmatter |
|---|---|---|
| `object` | `objects/<cluster>/<slug>.md` | `type, cluster, universe, status, entity, description` |
| `process` | `processes/<slug>.md` | `type, status, consumes, produces, description` |

- `cluster` is one of: `storage` (files and tables that persist between
  runs), `contracts` (shared definitions two sides agree on), `strategies`
  (trading rules and their portfolios), `dashboard` (pages and alerts people
  see).
- `universe`: `live`, `leftover`, `ghost` (see [../CONTEXT.md](../CONTEXT.md)).
- `status`: `stub`, `verified` (with date and commit in the body), `stale`.
- `entity`: the path that owns the thing.
- `consumes` / `produces`: relative links to object cards.
- File names are kebab-case slugs. The first heading names the thing.
