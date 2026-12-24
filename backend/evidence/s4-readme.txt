$ devaudit scan --database [demo]/readme.db --project [demo]/devaudit.project.yaml --non-interactive --on-gate static-only
{"batch_id":"83fc119270074838849b91f10ad142fb","build_consistency":"user_declared_only","cases":14,"checkpoints":8,"contract_consistency":"unverifiable","decisions":["static_only_report"],"delivery_recommendation":"BLOCKED","error_code":null,"execution_scope":"static_only","findings":8,"project_id":"9a1aca237b18495c8828c4f8f2e047ac","report_revision":1,"requirements":10,"status":"REPORT_READY","version":4}
exit_code=1
$ devaudit purge --database [demo]/readme.db --root [demo] --batch 83fc119270074838849b91f10ad142fb --dry-run
{"batches":[{"id":"83fc119270074838849b91f10ad142fb","reason":"eligible"}],"dry_run":true}
exit_code=0
$ devaudit purge --database [demo]/readme.db --root [demo] --batch 83fc119270074838849b91f10ad142fb
{"batches":[{"id":"83fc119270074838849b91f10ad142fb","reason":"eligible"}],"dry_run":false}
{"completed":true}
exit_code=0
$ devaudit purge --database [demo]/readme.db --root [demo] --older-than-days 30 --dry-run
{"batches":[],"dry_run":true}
exit_code=0
