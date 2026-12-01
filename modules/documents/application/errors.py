class ManagedDocumentError(ValueError):
    pass


class ManagedDocumentNotFoundError(ManagedDocumentError):
    pass


class ManagedDocumentConflictError(ManagedDocumentError):
    pass


class DocumentRevisionConflictError(ManagedDocumentConflictError):
    def __init__(self, *, document_id: int, revision: str, status: str):
        self.document_id = document_id
        self.revision = revision
        self.status = status
        super().__init__("Редакция или статус документа изменились. Откройте актуальную версию")


class ManagedDocumentGenerationError(ManagedDocumentError):
    pass
