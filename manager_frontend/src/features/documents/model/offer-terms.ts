import type { NativeTemplateVersionItem, OfferTermsPatch } from '../../../client';

export const offerBlocks = {
  payment: 'Условия оплаты',
  performance: 'Срок выполнения работ',
  delivery: 'Условия поставки',
  special: 'Особые условия',
  introduction: 'Вводный абзац',
} as const;

export const offerBlockKeys = Object.keys(offerBlocks) as (keyof typeof offerBlocks)[];

export const offerTermsError = (terms: OfferTermsPatch) => {
  const blank = offerBlockKeys.find((key) => terms[key]?.mode === 'custom' && !terms[key]?.text?.trim());
  return blank ? `Заполните блок «${offerBlocks[blank]}»` : '';
};

export const supportsOfferBlocks = (version?: NativeTemplateVersionItem) => {
  const schema = version?.placeholder_schema;
  return Boolean(schema && Array.isArray(schema.fields) && Array.isArray(schema.conditions)
    && ['line_title', 'equipment', ...offerBlockKeys].every((key) => schema.fields.includes(`offer.${key}`))
    && ['equipment', ...offerBlockKeys].every((key) => schema.conditions.includes(`offer.has_${key}`)));
};
