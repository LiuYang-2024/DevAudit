"""Project-scoped memory operations, called under the existing writer transaction."""

from devaudit.domain.memory import unique_signatures
from devaudit.domain.safety import conflict, require
from .base import pick, now, uid


def candidates(tx, b):
    where = {"batch_id": b["id"]}
    return unique_signatures(
        b,
        tx.rows("findings", **where),
        tx.rows("execution_attempts", **where),
        tx.rows("test_cases", **where),
    )


def verified(tx, rule):
    review = tx.get("human_reviews", id=rule["source_review_id"])
    f = tx.get("findings", id=review["finding_id"])
    batch = tx.get("audit_batches", id=f["batch_id"])
    tx.get("projects", id=batch["project_id"], workspace_id=rule["workspace_id"])
    conflict(
        batch["project_id"] == rule["project_id"]
        and review["promote_to_memory"]
        and review["decision"] == rule["decision"]
    )
    return review


def match(tx, scope, pair):
    fp, signature = pair
    rows = tx.rows("memory_rules", **scope, fingerprint=fp)
    if rows:
        row = rows[0]
        verified(tx, row)
        conflict(row["signature_json"] == signature)
        return row


def freeze(tx, b, workspace):
    scope = dict(workspace_id=workspace, project_id=b["project_id"])
    choices = candidates(tx, b)
    for f in tx.rows("findings", batch_id=b["id"]):
        pair = choices.get(f["id"])
        row = match(tx, scope, pair) if pair else None
        hit = row and row["enabled"]
        if hit or f["memory_rule_id"]:
            tx.update(
                "findings",
                {"id": f["id"]},
                memory_rule_id=row["id"] if hit else None,
                applied_memory_decision=row["decision"] if hit else None,
            )


def promote(tx, b, workspace, fid, review_id, decision):
    scope = dict(workspace_id=workspace, project_id=b["project_id"])
    pair = candidates(tx, b).get(fid)
    require(pair)
    row = match(tx, scope, pair)
    if row:
        require(
            row["enabled"] and row["decision"] == decision,
            "MEMORY_RULE_CONFLICT",
            409,
            "同签名规则已停用或决定不同",
        )
        return row["id"]
    mid, stamp = uid(), now()
    tx.insert(
        "memory_rules",
        **scope,
        id=mid,
        source_review_id=review_id,
        fingerprint=pair[0],
        signature_json=pair[1],
        decision=decision,
        created_at=stamp,
        updated_at=stamp,
    )
    verified(tx, tx.get("memory_rules", id=mid))
    return mid


class Management:
    def rules(self, pid, page):
        self.ordinary(pid)
        with self.store.transaction() as tx:
            self.project(tx, pid)
            rows = tx.rows("memory_rules", workspace_id=self.workspace, project_id=pid)
            rows.sort(key=lambda r: r["id"])
            rows.sort(key=lambda r: r["created_at"], reverse=True)
            result = page.slice(rows)
            result["items"] = [
                dict(
                    memory_rule_id=row["id"],
                    reason=verified(tx, row)["reason"],
                    **pick(
                        row,
                        "project_id decision source_review_id enabled version created_at updated_at",
                    ),
                    **pick(
                        row["signature_json"],
                        "checkpoint_id category operation req_id role",
                    ),
                )
                for row in result["items"]
            ]
            return result

    def manage(self, pid, mid, key, request):
        self.ordinary(pid)
        resource = pid + ":" + mid
        body = request.model_dump()
        with self.store.transaction(True) as tx:
            self.project(tx, pid)
            if replay := self.replay(tx, 37, resource, key, body):
                return replay
            where = dict(workspace_id=self.workspace, project_id=pid, id=mid)
            row = tx.get("memory_rules", **where)
            version = request.expected_version
            require(
                row["version"] == version,
                "MEMORY_RULE_VERSION_CONFLICT",
                409,
                "规则已变化，请刷新后确认",
            )
            enabled = request.action == "enable"
            deleted = request.action == "delete"
            where.update(version=version)
            if deleted:
                conflict(tx.delete("memory_rules", **where) == 1)
                version += 1
            elif enabled != row["enabled"]:
                version += 1
                tx.update(
                    "memory_rules",
                    where,
                    enabled=enabled,
                    version=version,
                    updated_at=now(),
                )
            result = dict(
                memory_rule_id=mid, enabled=enabled, deleted=deleted, version=version
            )
            return self.receipt(tx, 37, resource, key, body, result)
