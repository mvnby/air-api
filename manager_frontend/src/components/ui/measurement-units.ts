// Common names from the EAEU classifier (Decision 145), using the short forms
// printed in Manager documents. «Услуга» is a business label used in orders.
// https://docs.eaeunion.org/documents/247/5464/
type MeasurementUnit = { label: string; value: string; aliases?: string[] };

const units: MeasurementUnit[] = [
  { label: 'Штука', value: 'шт.', aliases: ['штуки'] },
  { label: 'Комплект', value: 'компл.', aliases: ['комплекты'] },
  { label: 'Услуга', value: 'усл.', aliases: ['услуги'] },
  { label: 'Метр', value: 'м', aliases: ['метры'] },
  { label: 'Погонный метр', value: 'пог. м', aliases: ['м.п.', 'метр погонный'] },
  { label: 'Квадратный метр', value: 'м²', aliases: ['кв. м', 'метр квадратный'] },
  { label: 'Кубический метр', value: 'м³', aliases: ['куб. м', 'метр кубический'] },
  { label: 'Час', value: 'ч', aliases: ['часы'] },
  { label: 'Человеко-час', value: 'чел.ч' },
  { label: 'Сутки', value: 'сут.' },
  { label: 'Упаковка', value: 'упак.', aliases: ['упаковки'] },
  { label: 'Рулон', value: 'рул.' },
  { label: 'Набор', value: 'набор' },
  { label: 'Единица', value: 'ед.' },
  { label: 'Килограмм', value: 'кг' },
  { label: 'Грамм', value: 'г' },
  { label: 'Литр', value: 'л' },
  { label: 'Миллиметр', value: 'мм' },
  { label: 'Сантиметр', value: 'см' },
  { label: 'Километр', value: 'км' },
];

const normalize = (text: string) => text.normalize('NFKC').toLowerCase().replace(/[.\s-]/g, '');

export function matchingMeasurementUnits(query: string) {
  const prefix = normalize(query);
  return units.filter(unit => [unit.label, unit.value, ...(unit.aliases ?? [])]
    .some(term => normalize(term).startsWith(prefix)));
}
