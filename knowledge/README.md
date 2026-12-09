# AEGIS knowledge corpus

Original documents written for the Meridian demo system. AEGIS indexes them for retrieval (runbook steps,
past incidents, service ownership) and cites them by document and section.

| Folder | Contents |
|---|---|
| `architecture/` | How Meridian is built: services, dependencies, SLOs, owners |
| `runbooks/` | Diagnosis and remediation steps per failure mode. Actions named here are Warden catalogue actions |
| `postmortems/` | **Synthetic** example postmortems. They describe fictional incidents in the demo system, not real events |
| `eval/` | Labelled queries for measuring retrieval quality (`aegis eval retrieval`) |

Every document starts with YAML front matter (`id`, `title`, `kind`, `services`, `fault_classes`). Licence: MIT,
as the rest of the repository.
