# Local knowledge base update workflow

The customer chat has no policy reload button. Policy CSV changes are made by the project owner from the terminal.

## Validate the active CSV

From the project folder, run:

```powershell
python knowledge_base_manager.py validate
```

The CSV needs policy_id, title, and policy_text columns. Optional metadata columns are version, product, region, access_level, effective_date, and expiry_date. Missing metadata gets demo-safe defaults. Policy IDs should look like RET-001.

## Activate a new CSV

Save the candidate CSV anywhere convenient, then run:

```powershell
python knowledge_base_manager.py update "C:\path\to\candidate.csv"
```

The manager checks required columns and metadata, skips exact duplicate rows, quarantines invalid rows and suspected embedded instructions, saves the previous active CSV under `data/knowledge_versions/`, and replaces `data/knowledge_base.csv` only if at least one valid row remains. The app checks the CSV content hash and rebuilds its FAISS index the next time a customer asks a question.

## Roll back

```powershell
python knowledge_base_manager.py rollback
```

This restores the latest saved version and preserves the CSV being replaced as a separate `current_before_rollback_*.csv` file.

All policy records in this project are fictional demo content. This local workflow does not connect to a real company knowledge system or schedule automatic updates.

## Scheduled document workflow

Start `python pipeline_worker.py --watch` to enable scheduled processing.
See README.md for the inbox format and pipeline_config.json for timing.
The worker must remain running. CSV updates can also be performed manually
using the commands above.
