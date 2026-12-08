import { effectScope, ref, type EffectScope } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ManagerOrderDetailResponse } from '../src/client';
import { useOrderCommercialEditor } from '../src/composables/useOrderCommercialEditor';
import { beginLineEdit, cancelLineEdit, committedLines, commitLineEdit } from '../src/components/orders/order-line-drafts';
import { buildKnownProductClientDescription } from '../src/components/orders/product-client-description';

const apiMock = vi.hoisted(() => ({
  searchOrderProducts: vi.fn(),
}));
const feedbackMock = vi.hoisted(() => ({
  confirmDialog: vi.fn().mockResolvedValue(true),
}));

vi.mock('../src/api', () => ({ api: apiMock }));
vi.mock('../src/services/ui-feedback', () => ({
  confirmDialog: feedbackMock.confirmDialog,
}));

const order = ref({ id: 42 } as ManagerOrderDetailResponse);
let scope: EffectScope;

const createEditor = () => {
  scope = effectScope();
  return scope.run(() => useOrderCommercialEditor({
    order,
    setToast: vi.fn(),
    persistDraft: vi.fn(),
  }))!;
};

beforeEach(() => {
  apiMock.searchOrderProducts.mockResolvedValue([]);
});

afterEach(() => {
  scope?.stop();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('useOrderCommercialEditor', () => {
  it('refreshes margin from the combined installer cost without subtracting wages twice', () => {
    const previous = order.value;
    try {
      order.value = { id: 42, installer_cost_byn: 125.25 } as ManagerOrderDetailResponse;
      const editor = createEditor(); editor.addServiceLine(); Object.assign(editor.serviceLines.value[0]!, { title: 'Монтаж', price: 500, cost: 50 });
      commitLineEdit(editor.serviceLines.value[0]!);
      expect(editor.margin.value).toBe(324.75);
      order.value = { ...order.value, installer_cost_byn: 175.75 };
      expect(editor.margin.value).toBe(274.25);
    } finally { order.value = previous; }
  });

  const legacyInstallation = () => ({ id: 10, service_id: null, service_title: 'Установка №1…№5',
    quantity: 1, price: 3300, cost: 0, line_total: 3300, installation_estimate_revision_id: 5,
    installation_projection_mode: 'collapsed', installation_display_lines: [
      { title: 'Монтаж настенного кондиционера', quantity: 5, price: 600, description: 'Трасса 3 м' },
      { title: 'Сборка лесов', quantity: 2, price: 150, description: 'По согласованию' },
    ] });

  it('keeps the service unit when loading and saving an edited description', () => {
    const editor = createEditor();
    editor.loadLines([], [{ id: 10, service_id: null, service_title: 'Ремонт', description: 'Компрессор', unit: 'компл.', quantity: 1, price: 1030, line_total: 1030 }]);
    editor.serviceLines.value[0]!.description = 'Замена компрессора';
    expect(editor.buildLinesPayload(17).services[0]).toMatchObject({ unit: 'компл.', description: 'Замена компрессора' });
  });

  it('adds an arbitrary manual service without equipment or an estimate', () => {
    const editor = createEditor();
    editor.addServiceLine();
    expect(editor.editingServiceLineIndex.value).toBe(0);
    Object.assign(editor.serviceLines.value[0]!, { title: 'Монтаж лесов', price: 600, description: 'Трасса до 5 м' });
    expect(editor.validateLines()).toBe('');
    commitLineEdit(editor.serviceLines.value[0]!);
    expect(editor.buildLinesPayload(17).services[0]).toMatchObject({ title: 'Монтаж лесов', quantity: 1, price: 600, description: 'Трасса до 5 м' });
  });

  it('selects a published standard as an editable commercial row with its scope and cents', () => {
    const editor = createEditor();
    const standard = { code: 'wall.small', title: 'Стандартный монтаж до 4,2 кВт', price: '600.25',
      description: 'Трасса 3 м; проход стены до 80 см; питание 5 м', route_m: '3', holes_by_type: { shared_pass_through: '1' },
      product_kind: 'complete_split_system', indoor_type: 'wall' };
    editor.addServiceLine();
    editor.selectServiceTariffForLine(0, { tariff_id: null, service_kind: 'installation',
      title: standard.title, short_name: standard.title, full_description: standard.description,
      price: standard.price, installation_standard: standard }, 27);
    expect(editor.serviceLines.value[0]).toMatchObject({ title: standard.title, description: standard.description, quantity: 27, price: 600.25 });
    const line = editor.serviceLines.value[0]!;
    expect(line.installation_estimate_revision_id).toBeUndefined();
    Object.assign(line, { title: 'Согласованный монтаж', price: 550.50, description: 'До 5 метров; монтаж лесов' });
    commitLineEdit(line);
    expect(editor.buildLinesPayload(17).services[0]).toMatchObject({ title: 'Согласованный монтаж', price: 550.5, quantity: 27, description: 'До 5 метров; монтаж лесов' });
    expect(editor.validateLines()).toBe('');
    editor.selectServiceTariffForLine(0, { tariff_id: 91, service_kind: 'maintenance',
      title: 'Обслуживание', short_name: 'Обслуживание', price: '150.25' });
    expect(editor.serviceLines.value[0]).toMatchObject({ title: 'Обслуживание',
      price: 150.25, description: null, installation_standard: null });
  });

  it('edits a legacy display group as a manual commercial row without changing the accepted source', () => {
    const editor = createEditor();
    const response = legacyInstallation();
    editor.loadLines([], [response]);
    editor.editInstallationLine(0, 1);
    expect(editor.editingServiceLineIndex.value).toBe(1);
    expect(editor.total.value).toBe(3300);
    expect(editor.serviceLines.value.every((line) => !line.link_id && !line.installation_estimate_revision_id)).toBe(true);
    const line = editor.serviceLines.value[1]!;
    line.title = 'Монтаж лесов';
    line.description = 'Согласованная формулировка';
    line.price = 125.55;
    const payload = editor.buildLinesPayload(17).services;
    expect(payload[1]).toMatchObject({ title: 'Монтаж лесов', description: 'Согласованная формулировка', quantity: 2, price: 125.55 });
    expect(payload[0]).toMatchObject({ title: 'Монтаж настенного кондиционера', description: 'Трасса 3 м', quantity: 5, price: 600 });
    expect(response.installation_display_lines[1]).toMatchObject({ title: 'Сборка лесов', price: 150 });
  });

  it('deletes only the selected legacy group and leaves the other work in the same proposal', async () => {
    const editor = createEditor();
    editor.loadLines([], [legacyInstallation()]);
    await editor.removeServiceLine(0, 0);
    expect(editor.serviceLines.value).toHaveLength(1);
    expect(editor.buildLinesPayload(17).services[0]).toMatchObject({ link_id: null, title: 'Сборка лесов', quantity: 2, price: 150 });
    expect(editor.total.value).toBe(300);
  });

  it('retains frozen provenance if deletion is cancelled', async () => {
    const editor = createEditor();
    editor.loadLines([], [legacyInstallation()]);
    const original = editor.currentLinesSnapshot(17);
    feedbackMock.confirmDialog.mockResolvedValueOnce(false);
    await editor.removeServiceLine(0, 1);
    expect(editor.currentLinesSnapshot(17)).toBe(original);
    expect(editor.serviceLines.value[0]!.installation_estimate_revision_id).toBe(5);
  });

  it('removes all commercial bindings of the edited revision while keeping other calculations', () => {
    const editor = createEditor();
    const first = legacyInstallation();
    const sibling = { id: 11, service_id: null, service_title: 'Подключение', quantity: 1, price: 100, line_total: 100,
      description: 'Старое согласованное описание', installation_estimate_revision_id: 5 };
    const other = { id: 12, service_id: null, service_title: 'Другая смета', quantity: 1, price: 700, line_total: 700,
      installation_estimate_revision_id: 6 };
    editor.loadLines([], [first, sibling, other]);
    editor.editInstallationLine(1);
    expect(editor.editingServiceLineIndex.value).toBe(2);
    expect(editor.serviceLines.value[2]).toMatchObject({ title: 'Подключение', description: 'Старое согласованное описание', price: 100 });
    expect(editor.serviceLines.value[2]!.installation_estimate_revision_id).toBeUndefined();
    expect(editor.serviceLines.value[3]!.installation_estimate_revision_id).toBe(6);
    expect(editor.total.value).toBe(4100);
  });

  it('includes manual description changes in autosave and preserves explicit clearing through reload', () => {
    const editor = createEditor();
    editor.serviceLines.value = [{ link_id: 10, title: 'Монтаж', description: 'До 3 метров', quantity: 5, price: 600, cost: 0 }];
    const original = editor.currentLinesSnapshot(17);
    editor.serviceLines.value[0]!.description = 'До 5 метров';
    expect(editor.currentLinesSnapshot(17)).not.toBe(original);
    expect(editor.buildLinesPayload(17).services[0]!.description).toBe('До 5 метров');
    editor.serviceLines.value[0]!.description = '';
    expect(editor.buildLinesPayload(17).services[0]!.description).toBeNull();
    editor.loadLines([], [{ id: 10, service_title: 'Монтаж лесов', description: 'До 5 метров', quantity: 5, price: 550, line_total: 2750 }]);
    commitLineEdit(editor.serviceLines.value[0]!);
    expect(editor.buildLinesPayload(17).services[0]).toMatchObject({ title: 'Монтаж лесов', description: 'До 5 метров', price: 550 });
  });

  it('uses canonical catalog price for loaded discounted products and marks unknown fallbacks', () => {
    const editor = createEditor();
    editor.loadLines([
      { id: 1, product_id: 2, product_title: 'MDV', price: 2480, catalog_price: 2690, quantity: 5, line_total: 12400, is_installation_included: false, installation_price: 0 },
      { id: 2, product_id: 3, product_title: 'Без цены', price: 2000, quantity: 1, line_total: 2000, is_installation_included: false, installation_price: 0 },
    ], []);
    editor.syncProductLookupFromLines();
    expect(editor.productLookupById.value[2]).toMatchObject({ price: 2690, catalog_price_known: true });
    expect(editor.productLookupById.value[3]).toMatchObject({ price: 2000, catalog_price_known: false });
    expect(editor.buildLinesPayload(17).products[0]!.price).toBe(2480);
    expect(editor.buildLinesPayload(17).products[0]).not.toHaveProperty('catalog_price');
  });
  it('keeps legacy frozen row bytes in save payload while showing grouped presentation', () => {
    const editor = createEditor();
    editor.loadLines([], [{ id: 10, service_id: null, service_title: 'Установка №1…№5',
      quantity: 1, price: 3000, line_total: 3000, installation_estimate_revision_id: 5,
      installation_projection_mode: 'collapsed', installation_display_lines: [{
        title: 'Монтаж настенного кондиционера', quantity: 5, price: 600, description: 'Трасса 3 м',
      }] }]);
    expect(editor.serviceLines.value[0]?.installation_display_lines?.[0]?.quantity).toBe(5);
    expect(editor.buildLinesPayload(17).services).toEqual([{ link_id: 10, service_id: null,
      title: 'Установка №1…№5', quantity: 1, price: 3000, cost: 0, proposal_id: 17 }]);
  });
  it('preserves cents from estimate import through save and reload', () => {
    const editor = createEditor();
    editor.appendEstimateLines([
      { service_id: null, title: 'Работа 1', quantity: 1, price: 100.4, cost: 0 },
      { service_id: null, title: 'Работа 2', quantity: 1, price: 100.4, cost: 0 },
    ]);
    expect(editor.total.value).toBe(200.8);
    expect(editor.buildLinesPayload(17).services.map((line) => line.price)).toEqual([100.4, 100.4]);

    editor.loadLines([], [
      { id: 1, proposal_id: 17, service_id: null, service_title: 'Работа 1', quantity: 1, price: 100.4, cost: 0, line_total: 100.4 },
      { id: 2, proposal_id: 17, service_id: null, service_title: 'Работа 2', quantity: 1, price: 100.4, cost: 0, line_total: 100.4 },
    ] as any);
    expect(editor.buildLinesPayload(17).services.map((line) => line.price)).toEqual([100.4, 100.4]);
    expect(editor.validateLines()).toBe('');
  });

  it('saves cleared service cost as absent while keeping zero explicit', () => {
    const editor = createEditor();
    editor.serviceLines.value = [{ service_id: 7, title: 'Монтаж', quantity: 1, price: 100.4, cost: 50 }];

    for (const clearedCost of ['', null, undefined]) {
      editor.serviceLines.value[0]!.cost = clearedCost as any; // v-model.number emits '' when cleared.
      expect(editor.validateLines()).toBe('');
      expect(editor.buildLinesPayload(17).services[0]?.cost).toBeNull();
    }

    editor.serviceLines.value[0]!.cost = 0;
    expect(editor.validateLines()).toBe('');
    expect(editor.buildLinesPayload(17).services[0]?.cost).toBe(0);
  });

  it('owns line validation and normalizes the proposal command payload', () => {
    const editor = createEditor();
    editor.productLines.value = [{
      link_id: 5,
      product_id: 9,
      product_query: 'Gree Pular',
      client_description: 'Инвертор; цвет: серебристый',
      quantity: 2,
      price: 1_500.4,
      cost: 1_000.4,
      logistics_components: [{
        title: 'Наружный блок',
        country: '',
        unit: '',
        quantity_per_parent: 0,
        unit_price: -5,
        kind: 'unknown' as any,
      }],
    }];
    editor.serviceLines.value = [{
      service_id: 7,
      title: 'Монтаж',
      quantity: 1,
      price: 500,
      cost: 200,
    }];

    expect(editor.validateLines()).toBe('');
    expect(editor.buildLinesPayload(17)).toEqual({
      products: [{
        product_id: 9,
        client_description: 'Инвертор; цвет: серебристый',
        quantity: 2,
        price: 1_500,
        cost: 1_000,
        logistics_components: [{
          title: 'Наружный блок',
          country: 'Китай',
          unit: 'шт.',
          quantity_per_parent: 1,
          unit_price: 0,
          kind: 'other',
        }],
        link_id: 5,
        proposal_id: 17,
      }],
      services: [{
        service_id: 7,
        title: 'Монтаж',
        quantity: 1,
        price: 500,
        cost: 200,
        link_id: null,
        proposal_id: 17,
      }],
    });
  });

  it('fills only catalog-backed metrics and preserves manual text without confirmation', async () => {
    const catalogProduct = {
      id: 9,
      title: 'Gree Pular',
      price: 3_000,
      cost: 2_000,
      is_inverter: true,
      power_cooling: null,
      availability_status: 'in_stock',
      vitebsk_qty: 1,
      minsk_qty: 0,
      specs: {
        area_m2: '35',
        capacity_cooling_kw: '3.2',
        power_supply: '380-415/50/3',
        color: 'Серебристый',
      },
    };
    expect(buildKnownProductClientDescription(catalogProduct)).toBe(
      'Инвертор; площадь: 35 м²; охлаждение: 3,2 кВт; питание: 380-415 В, 3 ф.; цвет: Серебристый',
    );
    expect(buildKnownProductClientDescription({
      ...catalogProduct,
      is_inverter: false,
      power_cooling: null,
      specs: { inverter: false },
    })).toBe('');
    expect(buildKnownProductClientDescription({
      ...catalogProduct,
      is_inverter: true,
      specs: { compressor_type_norm: 'on_off', inverter: false },
    })).toBe('Инвертор');
    expect(buildKnownProductClientDescription({
      ...catalogProduct,
      is_inverter: false,
      specs: { compressor_type_norm: 'on_off', indoor_type: 'настенный' },
    })).toBe('On/Off; тип внутреннего блока: настенный');

    const editor = createEditor();
    editor.productLines.value = [{
      link_id: 5,
      product_id: 9,
      product_query: 'Gree Pular',
      client_description: 'Ручное уточнение',
      quantity: 1,
      price: 3_000,
      cost: 2_000,
    }];
    editor.productLookupById.value = { 9: catalogProduct };
    feedbackMock.confirmDialog.mockResolvedValueOnce(false);

    await editor.fillProductClientDescription(0);

    expect(feedbackMock.confirmDialog).toHaveBeenCalled();
    expect(editor.productLines.value[0]?.client_description).toBe('Ручное уточнение');
    expect(editor.productLines.value[0]?.product_id).toBe(9);
    expect(editor.productLines.value[0]?.product_query).toBe('Gree Pular');
    feedbackMock.confirmDialog.mockResolvedValueOnce(true);
    await editor.fillProductClientDescription(0);
    expect(editor.productLines.value[0]?.client_description).toContain('питание: 380-415 В, 3 ф.');
  });

  it('autofills a newly selected catalog product but keeps hydration exact', () => {
    const editor = createEditor();
    editor.loadLines([{
      id: 5,
      proposal_id: 17,
      product_id: 9,
      product_title: 'Gree Pular',
      client_description: 'Сохранённый текст',
      quantity: 1,
      price: 3_000,
      cost: 2_000,
      is_installation_included: false,
      installation_price: 0,
      line_total: 3_000,
      product_logistics_components: [],
      logistics_components: [],
    } as any], []);
    expect(editor.productLines.value[0]?.client_description).toBe('Сохранённый текст');

    editor.selectProductForLine(0, {
      id: 10,
      title: 'MDV Aurora',
      price: 3_200,
      is_inverter: true,
      power_cooling: 2.6,
      availability_status: 'in_stock',
      vitebsk_qty: 1,
      minsk_qty: 0,
      specs: { color: 'Белый', power_supply_voltage: '220-240' },
    });
    expect(editor.productLines.value[0]?.client_description).toBe(
      'Инвертор; охлаждение: 2,6 кВт; питание: 220-240 В; цвет: Белый',
    );
  });

  it('ignores a late catalog response after the manager changes the product', async () => {
    let resolveSearch!: (value: unknown[]) => void;
    apiMock.searchOrderProducts.mockReturnValueOnce(new Promise((resolve) => {
      resolveSearch = resolve;
    }));
    const editor = createEditor();
    editor.productLines.value = [{
      link_id: 5,
      product_id: 9,
      product_query: 'Gree Pular',
      client_description: 'Ручное описание',
      quantity: 1,
      price: 3_000,
      cost: 2_000,
    }];

    const filling = editor.fillProductClientDescription(0);
    editor.productLines.value[0]!.product_id = 10;
    editor.productLines.value[0]!.product_query = 'MDV Aurora';
    resolveSearch([{
      id: 9,
      title: 'Gree Pular',
      is_inverter: true,
      specs: { area_m2: 35 },
    }]);
    await filling;

    expect(editor.productLines.value[0]?.client_description).toBe('Ручное описание');
    expect(feedbackMock.confirmDialog).not.toHaveBeenCalled();
    expect(editor.productLookupById.value[9]).toBeUndefined();
  });

  it('copies the selected storefront price from the suggestion into a new proposal row', async () => {
    vi.useFakeTimers();
    apiMock.searchOrderProducts.mockResolvedValue([{ id: 9, title: 'Reader complete', price: 2200 }]);
    const editor = createEditor();
    editor.addProductLine();
    const line = editor.productLines.value[0]!;
    line.product_query = 'Reader';
    editor.onProductQueryInput(0);
    await vi.advanceTimersByTimeAsync(450);
    const [option] = editor.productOptions.value;
    expect(option!.price).toBe(2200);
    editor.selectProductForLine(0, option!);
    commitLineEdit(line);
    expect(editor.buildLinesPayload(17).products[0]).toMatchObject({ product_id: 9, price: 2200 });
  });

  it('keeps a mobile preview out of the draft and discards late results after cancellation or a newer query', async () => {
    vi.useFakeTimers();
    const editor = createEditor();
    editor.addProductLine();
    const line = editor.productLines.value[0]!;
    line.price = 77;
    let resolveOlder!: (items: unknown[]) => void;
    apiMock.searchOrderProducts
      .mockReturnValueOnce(new Promise(resolve => { resolveOlder = resolve; }))
      .mockResolvedValueOnce([{ id: 8, title: 'XAB 12', price: 1100 }]);
    editor.onProductQueryInput(0, 'MDV');
    expect(line.product_query).toBe('');
    expect(line.price).toBe(77);
    await vi.advanceTimersByTimeAsync(450);
    editor.onProductQueryInput(0, 'XAB');
    expect(editor.productOptions.value).toEqual([]);
    await vi.advanceTimersByTimeAsync(450);
    expect(editor.productOptions.value.map(option => option.id)).toEqual([8]);
    editor.stopProductLookup(0);
    resolveOlder([{ id: 9, title: 'MDV', price: 2200 }]);
    await vi.advanceTimersByTimeAsync(450);
    expect(editor.activeSuggestionIndex.value).toBeNull();
    expect(editor.productLookupLoading.value).toBe(false);
    expect(editor.productOptions.value).toEqual([]);
    expect(editor.buildLinesPayload(17).products).toEqual([]);
  });

  it('keeps the existing agreed price on reselecting the original catalog item', async () => {
    vi.useFakeTimers();
    apiMock.searchOrderProducts.mockResolvedValue([{ id: 9, title: 'Каталожный', price: 2200 }]);
    const editor = createEditor();
    editor.productLines.value = [{ product_id: 9, product_query: 'Каталожный', quantity: 1, price: 1800, cost: 1100 }];
    const row = editor.productLines.value[0]!;
    beginLineEdit(row);
    row.product_query = 'Ката';
    editor.onProductQueryInput(0);
    await vi.advanceTimersByTimeAsync(450);
    editor.selectProductForLine(0, editor.productOptions.value[0]!);
    expect(row).toMatchObject({ product_id: 9, product_query: 'Каталожный', price: 1800 });
  });

  it('does not carry a replacement price back to the original catalog item', async () => {
    vi.useFakeTimers();
    const original = { id: 9, title: 'Исходная модель', price: 2750 };
    const replacement = { id: 10, title: 'Другая модель', price: 3600 };
    const editor = createEditor();
    editor.productLines.value = [{ product_id: 9, product_query: original.title, quantity: 2, price: 2350, cost: 1900 }];
    const row = editor.productLines.value[0]!;
    beginLineEdit(row);
    const choose = async (item: typeof original) => {
      apiMock.searchOrderProducts.mockResolvedValueOnce([item]);
      row.product_query = item.title.slice(0, 3);
      editor.onProductQueryInput(0);
      await vi.advanceTimersByTimeAsync(450);
      editor.selectProductForLine(0, editor.productOptions.value[0]!);
    };
    await choose(replacement);
    expect(row).toMatchObject({ product_id: 10, price: 3600 });
    await choose(original);
    expect(row).toMatchObject({ product_id: 9, price: 2350, quantity: 2 });
    await choose(replacement);
    row.price = 3550;
    await choose(replacement);
    expect(row).toMatchObject({ product_id: 10, price: 3550 });
  });

  it('keeps stock filtering and product lookup inside the commercial boundary', async () => {
    vi.useFakeTimers();
    apiMock.searchOrderProducts.mockResolvedValue([
      { id: 1, title: 'Есть на складе', vitebsk_qty: 1, minsk_qty: 0, availability_status: 'in_stock' },
      { id: 2, title: 'Нет на складе', vitebsk_qty: 0, minsk_qty: 0, availability_status: 'out_of_stock' },
    ]);
    const editor = createEditor();
    editor.productLines.value = [{
      link_id: null,
      product_id: 0,
      product_query: 'Gree',
      quantity: 1,
      price: 0,
      cost: 0,
    }];
    editor.searchInStock.value = true;
    editor.onProductQueryInput(0);
    await vi.advanceTimersByTimeAsync(450);

    expect(apiMock.searchOrderProducts).toHaveBeenCalledWith('Gree', 20);
    expect(editor.productOptions.value.map((item) => item.id)).toEqual([1]);
    expect(editor.productLookupById.value[1]?.title).toBe('Есть на складе');
  });
});

describe('local proposal line transactions', () => {
  it('does not validate or submit a new draft until completion', () => {
    const editor = createEditor();
    const baseline = editor.currentLinesSnapshot(17);
    editor.addProductLine();
    editor.addServiceLine();
    expect(editor.validateLines()).toBe('');
    expect(editor.currentLinesSnapshot(17)).toBe(baseline);
    expect(editor.buildLinesPayload(17)).toEqual({ products: [], services: [] });
    Object.assign(editor.productLines.value[0]!, { product_query: 'Ручной экран', price: 350, cost: 200 });
    expect(editor.currentLinesSnapshot(17)).toBe(baseline);
    commitLineEdit(editor.productLines.value[0]!);
    expect(editor.buildLinesPayload(17).products[0]).toMatchObject({ product_id: null, title: 'Ручной экран', price: 350, cost: 200, proposal_id: 17 });
    expect(editor.total.value).toBe(350);
  });
  it('removes catalog facts when the manager changes the name, and cancellation restores them', () => {
    const editor = createEditor();
    editor.productLines.value = [{ product_id: 9, product_query: 'Каталожный', quantity: 1, price: 500, cost: 200, catalog_price: 700, product_country: 'Япония', product_logistics_components: [{ title: 'Блок' }] }];
    const row = editor.productLines.value[0]!;
    beginLineEdit(row);
    row.product_query = 'Ручной';
    editor.onProductQueryInput(0);
    expect(row).toMatchObject({ product_id: 0, catalog_price: null, product_country: null, product_logistics_components: [], logistics_components: null });
    expect(editor.buildLinesPayload(17).products[0]!.product_id).toBe(9);
    cancelLineEdit(editor.productLines.value, row);
    expect(row).toMatchObject({ product_id: 9, product_query: 'Каталожный', product_country: 'Япония' });
  });
  it('rolls back the full conversion of a frozen service group without changing neighbouring services', () => {
    const editor = createEditor();
    editor.loadLines([], [{ id: 10, service_title: 'Группа монтажа', quantity: 1, price: 3300, line_total: 3300, installation_estimate_revision_id: 5, installation_display_lines: [{ title: 'Монтаж', quantity: 5, price: 600 }, { title: 'Леса', quantity: 2, price: 150 }] }, { id: 44, service_title: 'Соседняя услуга', quantity: 1, price: 100, line_total: 100 }]);
    const baseline = editor.currentLinesSnapshot(17);
    editor.editInstallationLine(0, 1, true);
    const draft = editor.serviceLines.value[1]!;
    draft.price = 999;
    expect(editor.currentLinesSnapshot(17)).toBe(baseline);
    cancelLineEdit(editor.serviceLines.value, draft);
    expect(editor.currentLinesSnapshot(17)).toBe(baseline);
    expect(editor.serviceLines.value).toHaveLength(2);
    expect(committedLines(editor.serviceLines.value)[0]!.installation_estimate_revision_id).toBe(5);
  });
});

it('ignores a catalog description response after the line edit was cancelled', async () => {
  const editor = createEditor();
  editor.productLines.value = [{ link_id: 1, product_id: 9, product_query: 'Каталожный', client_description: null, quantity: 1, price: 500, cost: 200 }];
  const row = editor.productLines.value[0]!;
  beginLineEdit(row);
  let respond!: (value: any[]) => void;
  apiMock.searchOrderProducts.mockReturnValueOnce(new Promise(resolve => { respond = resolve; }));
  const filling = editor.fillProductClientDescription(0);
  cancelLineEdit(editor.productLines.value, row);
  respond([{ id: 9, title: 'Каталожный', specs: { area_m2: 35 } }]);
  await filling;
  expect(row.client_description).toBeNull();
});

it('restores agreed equipment and installation prices after cancelling a replacement', () => {
  const editor = createEditor();
  editor.loadLines(
    [{ id: 1, product_id: 9, product_title: 'Исходная модель', quantity: 1, price: 2350, cost: 1900, line_total: 2350, catalog_price: 2750, is_installation_included: false, installation_price: 0 }],
    [{ id: 2, service_title: 'Монтаж', quantity: 1, price: 600, line_total: 600 }],
  );
  const row = editor.productLines.value[0]!;
  beginLineEdit(row);
  editor.selectProductForLine(0, {
    id: 10, title: 'Другая модель', price: 2750, is_inverter: false, power_cooling: null,
    availability_status: 'in_stock_now', vitebsk_qty: 1, minsk_qty: 0, min_cost_byn: null,
  });
  expect(row).toMatchObject({ product_id: 10, price: 2750, cost: 0 });
  cancelLineEdit(editor.productLines.value, row);
  expect(editor.buildLinesPayload(17).products[0]).toMatchObject({ product_id: 9, price: 2350, cost: 1900 });
  expect(editor.buildLinesPayload(17).services[0]!.price).toBe(600);
});
