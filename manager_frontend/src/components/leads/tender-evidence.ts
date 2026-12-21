import type { TenderQualificationFact } from '../../client';

export const fileStatus: Record<string, string> = {
  complete: 'Прочитан',
  partial: 'Прочитан частично',
  unavailable: 'Недоступен',
  unreadable: 'Не удалось прочитать',
  unsupported: 'Формат не поддерживается',
  oversized: 'Превышен размер',
  timeout: 'Истекло время чтения',
  over_analysis_limit: 'Превышен объём разбора',
};
export const labels: Record<TenderQualificationFact['kind'], string> = {
  work_scope: 'Работы',
  execution_address: 'Места выполнения',
  equipment_models: 'Модели оборудования',
  equipment_count: 'Количество',
  maintenance_frequency: 'Периодичность обслуживания',
  maintenance_period: 'Период обслуживания',
  installation_lines: 'Трассы и коммуникации',
  installation_access: 'Доступ на объекте',
  materials: 'Материалы',
  requirements: 'Требования',
  sole_proprietor_eligibility: 'Участие ИП',
  estimated_budget: 'Бюджет',
  offer_price: 'Цена предложения',
  submission_method: 'Способ подачи',
  submission_deadline: 'Срок подачи',
  procedure_type: 'Процедура',
  logistics: 'Доставка',
};
