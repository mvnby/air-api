import {
  BadgeCheck,
  ClipboardCheck,
  FilePenLine,
  FileText,
  Hammer,
  Handshake,
  House,
  Package,
  ReceiptText,
  Route,
  Truck,
  Wrench,
  type LucideIcon,
} from 'lucide-vue-next';
import { REPAIR_DEFECT_DOCUMENT } from './repair-defect';
import type { ManagedDocumentItem } from '../../../client';

const documentIcons = new Map<string, LucideIcon>([
  ['offer', FileText],
  ['participant_statement', FilePenLine],
  ['invoice', ReceiptText],
  ['contract', Handshake],
  ['contract_amendment', FilePenLine],
  ['act', ClipboardCheck],
  ['retail_receipt', ReceiptText],
  ['warranty_certificate', BadgeCheck],
  ['technical_inspection_act', ClipboardCheck],
  ['defect_act', Wrench],
  ['repair_defect_act', Wrench],
  ['tn2', Package],
  ['ttn1', Truck],
  ['b2c_supply_installation_act', House],
  ['b2c_customer_equipment_installation_act', Hammer],
  ['b2c_maintenance_repair_act', Wrench],
  ['b2c_route_laying_act', Route],
]);

export const documentTypeIcon = (type: string) => documentIcons.get(type) ?? FileText;

const warrantyCertificate = { value: 'warranty_certificate', label: 'Гарантийный талон' } as const;
export const ORDER_TECHNICAL_DOCUMENT_TYPES = [
  { value: 'technical_inspection_act', label: 'Акт технического обследования' },
  { value: 'defect_act', label: 'Дефектный акт' },
] as const;
export const hasInitialDocumentForm = (type: string) =>
  ['contract_amendment', 'participant_statement', 'repair_defect_act', 'retail_receipt', 'warranty_certificate'].includes(type)
  || ORDER_TECHNICAL_DOCUMENT_TYPES.some(item => item.value === type);

const amendment = { value: 'contract_amendment', label: 'Дополнительное соглашение' } as const;

export const BUSINESS_NATIVE_DOCUMENT_TYPES = [
  { value: 'offer', label: 'Коммерческое предложение' },
  { value: 'participant_statement', label: 'Заявление участника' },
  { value: 'invoice', label: 'Счёт' },
  { value: 'contract', label: 'Договор' },
  { value: 'act', label: 'Акт' },
  { value: 'tn2', label: 'Товарная накладная ТН-2' },
  { value: 'ttn1', label: 'Товарно-транспортная ТТН-1' },
  warrantyCertificate,
  amendment,
] as const;

export const CONSUMER_NATIVE_DOCUMENT_TYPES = [
  { value: 'b2c_supply_installation_act', label: 'Заказ-акт: продажа с монтажом' },
  { value: 'b2c_customer_equipment_installation_act', label: 'Заказ-акт: монтаж оборудования клиента' },
  { value: 'b2c_maintenance_repair_act', label: 'Заказ-акт: обслуживание и ремонт' },
  { value: 'b2c_route_laying_act', label: 'Заказ-акт: закладка трассы' },
  { value: 'retail_receipt', label: 'Товарный чек' },
  warrantyCertificate,
  amendment,
] as const;

export const NATIVE_DOCUMENT_TYPES = [
  ...BUSINESS_NATIVE_DOCUMENT_TYPES,
  ...CONSUMER_NATIVE_DOCUMENT_TYPES.filter(item => item.value !== warrantyCertificate.value && item.value !== amendment.value),
  REPAIR_DEFECT_DOCUMENT,
  ...ORDER_TECHNICAL_DOCUMENT_TYPES,
] as const;

export const NUMBER_POLICY_TYPES = [
  ...NATIVE_DOCUMENT_TYPES,
  { value: 'maintenance_defect_act', label: 'Дефектный акт ТО' },
  { value: 'invoice_offer', label: 'Счёт-оферта' },
] as const;

export const NUMBER_PERIODS = [
  { value: 'calendar_year', label: 'Каждый год с начала' },
  { value: 'continuous', label: 'Без сброса' },
  { value: 'per_basis', label: 'Отдельно по каждому основанию' },
] as const;

export const documentTypeName = (value: string) => (
  NUMBER_POLICY_TYPES.find((item) => item.value === value)?.label || value
);

export const managedDocumentStatus = (value: string) => ({
  draft: 'Черновик',
  issued: 'Выпущен',
  sent: 'Отправлен',
  signed: 'Подписан',
  void: 'Аннулирован',
  replaced: 'Заменён',
  discarded: 'Черновик закрыт',
}[value] || value);

export const documentArtifactName = (kind: string) => ({
  pdf: 'PDF', rendered_docx: 'DOCX', source_docx: 'Исходный DOCX', signed_pdf: 'PDF с подписью и печатью',
}[kind] || kind);

export const managedDocumentStatusClass = (value: string) => ({
  draft: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300',
  issued: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300',
  sent: 'bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300',
  signed: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300',
  void: 'bg-rose-100 text-rose-800 dark:bg-rose-950/50 dark:text-rose-300',
  replaced: 'bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
}[value] || 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300');

export const officialDocumentTitle = (document: ManagedDocumentItem) => {
  const kind = document.doc_type === 'invoice' && document.business_role === 'offer'
    ? 'Счёт-оферта'
    : documentTypeName(document.doc_type);
  const legacyNumber = String(document.display_number || '').trim();
  const number = String(document.official_full_number || document.official_number || (
    legacyNumber && legacyNumber !== document.internal_reference && !legacyNumber.startsWith('doc_')
      ? legacyNumber : ''
  )).trim();
  if (document.doc_type === 'act' && document.contract_act_number) {
    return `Акт №${document.contract_act_number}${number ? ` · учётный № ${number}` : ''}`;
  }
  return number ? `${kind} № ${number}` : `${kind} · номер ещё не присвоен`;
};
