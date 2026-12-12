import { onScopeDispose, ref, watch, type Ref } from 'vue';
import { ManagerMailService } from '../client';
import { confirmDialog } from '../services/ui-feedback';
import { getApiErrorMessage } from '../utils/api-errors';

export function useBankMailImports(journalOpen: Readonly<Ref<boolean>>, refreshReceipts: () => Promise<void>) {
  const pending = ref<'mail' | 'preview' | 'archive' | null>(null);
  const mailNotice = ref('');
  const mailError = ref('');
  const journalRevision = ref(0);
  let receiptsChanged = false;
  let preview: AbortController | undefined;
  let disposed = false;

  watch(journalOpen, open => {
    if (open) return;
    preview?.abort();
    if (receiptsChanged) {
      receiptsChanged = false;
      void refreshReceipts();
    }
  }, { flush: 'sync' });

  onScopeDispose(() => {
    disposed = true;
    preview?.abort();
  });

  async function checkMail() {
    if (pending.value) return;
    pending.value = 'mail';
    mailError.value = mailNotice.value = '';
    try {
      const result = await ManagerMailService.importManagerBankReceipts(50);
      if (disposed) return;
      mailNotice.value = `Проверено писем — ${result.processed ?? 0}. Новых поступлений — ${result.created ?? 0}. В журнал добавлено — ${result.journal_created ?? 0}, из них расходов — ${result.expenses ?? 0}. Дубликатов — ${result.duplicates ?? 0}, ошибок — ${result.failed ?? 0}.`;
      journalRevision.value++;
      if (journalOpen.value) receiptsChanged = true;
      else await refreshReceipts();
    } catch (error) {
      if (!disposed) mailError.value = getApiErrorMessage(error);
    } finally {
      pending.value = null;
    }
  }

  async function importArchive() {
    if (pending.value || !journalOpen.value) return;
    pending.value = 'preview';
    mailError.value = mailNotice.value = '';
    const controller = new AbortController();
    preview = controller;
    try {
      const request = ManagerMailService.importManagerBankArchive(true);
      controller.signal.addEventListener('abort', () => request.cancel?.(), { once: true });
      const report = await request;
      if (controller.signal.aborted) return;
      if (!report.dry_run) throw new Error('Не удалось получить предварительный результат проверки архива.');
      if (!report.created) {
        mailNotice.value = `Проверено писем в архиве — ${report.processed}. Новых операций нет. Дубликатов — ${report.duplicates}.`;
        return;
      }

      const confirmed = await confirmDialog({
        title: 'Добавить операции из архива?',
        description: [
          `Проверено писем — ${report.processed}. Дубликатов — ${report.duplicates}.`,
          `В журнал добавится операций — ${report.created}. Из них с ошибкой разбора — ${report.failed}. Такие записи не войдут в итоги.`,
          'Будет обработан весь архив сохранённых писем банка за все даты. Платежи по заказам не изменятся.',
        ].join('\n\n'),
        confirmText: 'Добавить в журнал',
        signal: controller.signal,
      });
      if (!confirmed || controller.signal.aborted) return;
      preview = undefined;
      pending.value = 'archive';
      const result = await ManagerMailService.importManagerBankArchive(false);
      if (disposed) return;
      if (result.dry_run) throw new Error('Архив только проверен. Попробуйте добавить операции ещё раз.');
      mailNotice.value = `Из архива добавлено операций — ${result.created}. Из них с ошибкой разбора — ${result.failed}. Дубликатов — ${result.duplicates}.`;
      journalRevision.value++;
    } catch (error) {
      if (!disposed && !controller.signal.aborted) mailError.value = getApiErrorMessage(error);
    } finally {
      preview = undefined;
      pending.value = null;
    }
  }

  return { pending, mailNotice, mailError, journalRevision, checkMail, importArchive };
}
