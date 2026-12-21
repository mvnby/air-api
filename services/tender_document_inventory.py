"""Public document inventory metadata, independent of attachments saved in Kitlane."""


def source_document_counts(tender: dict) -> dict:
    """Keep unknown counts absent in legacy snapshots so their fingerprints stay stable."""
    count = tender.get("document_count")
    complete = tender.get("document_inventory_complete") is True
    if type(count) is not int or count < 0 or (count == 0 and not complete):
        return {}
    return {"document_count": count, "document_inventory_complete": complete}


def complete_document_inventory(detail: dict) -> bool:
    """Only explicit confirmation with distinct, usable document IDs proves coverage."""
    documents = detail.get("documents")
    if detail.get("document_inventory_complete") is not True or not isinstance(documents, list):
        return False
    ids = set()
    for doc in documents:
        key = doc.get("id") if isinstance(doc, dict) else None
        if type(key) not in (int, str) or not str(key).strip() or len(str(key)) > 300 or str(key) in ids:
            return False
        ids.add(str(key))
    return True
