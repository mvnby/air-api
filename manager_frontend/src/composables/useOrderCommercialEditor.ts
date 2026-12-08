import { computed, ref, shallowRef, watch, type Ref } from 'vue';
import { committedLines } from '../components/orders/order-line-drafts';
import { toIntegerMoney } from '../components/orders/order-utils';
import { useDebounceFn } from '@vueuse/core';
import { api } from '../api';
import type {
  ManagerOrderDetailResponse,
  ManagerQuickTariffResponse,
  ManagerServiceEstimateResponse,
  OrderProductLineResponse,
  OrderServiceLineResponse,
} from '../client';
import { confirmDialog } from '../services/ui-feedback';
import { getApiErrorMessage } from '../utils/api-errors';
import {
  useServiceDescriptionMode,
  type ServiceDescriptionMode,
} from '../components/orders/service-description-mode';
import type {
  LogisticsComponentKind,
  OrderLogisticsComponent,
  ProductLine,
  ProductLogisticsTemplateComponent,
  ProductOption,
  ServiceLine,
} from '../components/orders/order-editor-types';
import { buildKnownProductClientDescription } from '../components/orders/product-client-description';
import { createOrderProductDescriptionFiller } from './orderProductDescriptionFiller';
import { manualInstallationLines } from '../components/orders/order-installation-manual-lines';

type ToastHandler = (message: string, type?: 'success' | 'error') => void;

type UseOrderCommercialEditorOptions = {
  order: Readonly<Ref<ManagerOrderDetailResponse | null>>;
  setToast: ToastHandler;
  persistDraft: () => void;
};

const SUPPLY_STATUS_LABELS: Record<string, string> = {
  draft: 'черновик',
  awaiting_reply: 'ждем ответ',
  reserved: 'бронь',
  ordered: 'заказано',
  ready_for_pickup: 'готово к забору',
  picked_up: 'забрано',
  received: 'получено',
  canceled: 'отменено',
};

const LOGISTICS_COMPONENT_KINDS = new Set(['indoor', 'outdoor', 'accessory', 'other']);

const normalizeLogisticsKind = (value: unknown): LogisticsComponentKind => {
  const raw = String(value || '').trim();
  return LOGISTICS_COMPONENT_KINDS.has(raw) ? (raw as LogisticsComponentKind) : 'other';
};

const getProductCountryFromSpecs = (specs?: Record<string, any> | null) => {
  if (!specs) return null;
  return String(
    specs.country
    || specs.country_of_origin
    || specs['Страна производства']
    || specs['Страна-производитель']
    || '',
  ).trim() || null;
};

const normalizePositiveInteger = (value: unknown, fallback = 1) => {
  const parsed = Math.trunc(Number(value));
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
};

const normalizePositiveNumber = (value: unknown, fallback = 0) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback;
};

const normalizeProductLogisticsTemplate = (raw: unknown): ProductLogisticsTemplateComponent[] => {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((item): ProductLogisticsTemplateComponent | null => {
      const source = (item || {}) as Record<string, any>;
      const title = String(source.title || '').trim();
      if (!title) return null;
      return {
        title,
        country: String(source.country || '').trim() || null,
        unit: String(source.unit || '').trim() || 'шт.',
        quantity_per_parent: normalizePositiveInteger(source.quantity_per_parent, 1),
        price_weight: normalizePositiveNumber(source.price_weight, 1),
        kind: normalizeLogisticsKind(source.kind),
      };
    })
    .filter((item): item is ProductLogisticsTemplateComponent => Boolean(item));
};

const normalizeOrderLogisticsComponents = (
  components?: OrderLogisticsComponent[] | null,
): OrderLogisticsComponent[] | null => {
  if (!components?.length) return null;
  const normalized = components
    .map((component) => ({
      title: String(component.title || '').trim(),
      country: String(component.country || '').trim() || 'Китай',
      unit: String(component.unit || '').trim() || 'шт.',
      quantity_per_parent: normalizePositiveInteger(component.quantity_per_parent, 1),
      unit_price: normalizePositiveNumber(component.unit_price, 0),
      kind: normalizeLogisticsKind(component.kind),
    }))
    .filter((component) => Boolean(component.title));
  return normalized.length ? normalized : null;
};

const mapProductLineFromResponse = (line: OrderProductLineResponse): ProductLine => ({
  link_id: line.id,
  product_id: line.product_id || 0,
  product_query: line.product_title || '',
  client_description: line.client_description ?? null,
  catalog_price: line.catalog_price ?? null,
  quantity: line.quantity,
  price: line.price,
  cost: Number(line.cost || 0),
  product_country: (line as any).product_country || null,
  product_logistics_components: Array.isArray((line as any).product_logistics_components)
    ? ((line as any).product_logistics_components as ProductLogisticsTemplateComponent[])
    : [],
  logistics_components: Array.isArray((line as any).logistics_components) && (line as any).logistics_components.length
    ? ((line as any).logistics_components as OrderLogisticsComponent[])
    : null,
});

const mapServiceLineFromResponse = (line: OrderServiceLineResponse): ServiceLine => ({
  link_id: line.id,
  installation_estimate_revision_id: line.installation_estimate_revision_id,
  installation_projection_mode: line.installation_projection_mode,
  service_id: line.service_id,
  title: line.service_title,
  description: line.description,
  unit: line.unit,
  installation_display_lines: line.installation_display_lines,
  quantity: Math.max(1, Number(line.quantity || 1)),
  price: Number(line.price || 0),
  cost: Number(line.cost || 0),
});

export const useOrderCommercialEditor = ({ order, setToast, persistDraft }: UseOrderCommercialEditorOptions) => {
  const productOptions = ref<ProductOption[]>([]);
  const productLookupById = ref<Record<number, ProductOption>>({});
  const productLookupLoading = ref(false);
  const searchInStock = ref(false);
  let productSearchRequestId = 0;

  const productLines = ref<ProductLine[]>([]);
  // Typing disconnects the catalog item before selection, but not its price.
  const pricedProductByRow = new WeakMap<ProductLine, number>();
  const activeProductRow = shallowRef<ProductLine | null>(null);
  const activeSuggestionIndex = computed(() => {
    const index = activeProductRow.value ? productLines.value.indexOf(activeProductRow.value) : -1;
    return index >= 0 ? index : null;
  });
  let activeProductQuery: string | null = null;
  const clearProductLookup = () => {
    productSearchRequestId += 1;
    activeProductRow.value = null;
    activeProductQuery = null;
    productOptions.value = [];
    productLookupLoading.value = false;
  };
  watch(activeSuggestionIndex, index => {
    if (index === null && activeProductRow.value) clearProductLookup();
  });
  const supplyRequests = ref<any[]>([]);
  const supplyActionLoadingLineId = ref<number | null>(null);
  const serviceLines = ref<ServiceLine[]>([]);
  const editingServiceLineIndex = ref<number | null>(null);
  const activeServiceSuggestionIndex = ref<number | null>(null);
  const serviceTariffOptions = ref<ManagerQuickTariffResponse[]>([]);
  const serviceTariffLookupLoading = ref(false);
  const estimateOptions = ref<ManagerServiceEstimateResponse[]>([]);
  const estimateOptionsLoading = ref(false);
  const estimateImportMode = ref<'detailed' | 'collapsed'>('detailed');
  const selectedEstimateId = ref<number | null>(null);
  const estimateSearchQuery = ref('');
  const importingEstimate = ref(false);
  const showEstimateImport = ref(false);
  const {
    preferredMode: serviceDescriptionMode,
    rememberMode: setDefaultServiceDescriptionMode,
    applyTariffTemplate: applyTariffTemplateToLine,
    replaceLineDescription,
  } = useServiceDescriptionMode();

  const total = computed(() => {
    const products = committedLines(productLines.value).reduce((sum, line) => sum + Math.round(line.price * 100) * line.quantity, 0);
    const services = committedLines(serviceLines.value).reduce((sum, line) => sum + Math.round(line.price * 100) * line.quantity, 0);
    return (products + services) / 100;
  });

  const margin = computed(() => {
    const productCost = committedLines(productLines.value).reduce((sum, line) => sum + Math.round(line.cost * 100) * line.quantity, 0);
    const serviceCost = committedLines(serviceLines.value).reduce((sum, line) => sum + Math.round(Number(line.cost || 0) * 100) * line.quantity, 0);
    const installerCost = Math.round(Number(order.value?.installer_cost_byn || 0) * 100);
    return (Math.round(total.value * 100) - productCost - serviceCost - installerCost) / 100;
  });

  const rememberProductOption = (option: ProductOption) => {
    productLookupById.value = { ...productLookupById.value, [option.id]: option };
  };

  const rememberProductOptions = (options: ProductOption[]) => {
    if (!options.length) return;
    const merged = { ...productLookupById.value };
    for (const option of options) merged[option.id] = option;
    productLookupById.value = merged;
  };

  const mapSmartSearchItemToOption = (item: any): ProductOption => ({
    id: Number(item.id),
    title: String(item.title ?? ''),
    price: Number(item.price ?? 0),
    cost: item.min_cost_byn ?? undefined,
    main_image: item.main_image,
    search_features: item.search_features,
    ...('min_cost_byn' in item ? { min_cost_byn: item.min_cost_byn } : {}),
    ...('recommended_price_byn' in item ? { recommended_price_byn: item.recommended_price_byn } : {}),
    product_kind: String(item.product_kind ?? 'unknown'),
    is_inverter: Boolean(item.is_inverter),
    power_cooling: item.power_cooling == null ? null : Number(item.power_cooling),
    availability_status: String(item.availability_status ?? ''),
    vitebsk_qty: Number(item.vitebsk_qty ?? 0),
    minsk_qty: Number(item.minsk_qty ?? 0),
    specs: ((item.specs || {}) as Record<string, any>),
  });

  const syncProductLookupFromLines = () => {
    for (const line of productLines.value) {
      if (!line.product_id || productLookupById.value[line.product_id]) continue;
      rememberProductOption({
        id: line.product_id,
        title: line.product_query,
        price: line.catalog_price ?? line.price,
        catalog_price_known: line.catalog_price != null,
        cost: line.cost,
        product_kind: 'unknown',
        is_inverter: false,
        power_cooling: null,
        availability_status: 'out_of_stock',
        vitebsk_qty: 0,
        minsk_qty: 0,
      });
    }
  };

  const loadOrderSupplyRequests = async (orderId: number) => {
    try {
      const response = await api.listSupplyRequests({ orderId, limit: 100 });
      supplyRequests.value = response.items || [];
    } catch (error) {
      console.warn('Failed to load supply requests for order', error);
      supplyRequests.value = [];
    }
  };
  const supplyBadgeForLine = (line: ProductLine) => {
    if (!line.link_id) return null;
    for (const request of supplyRequests.value) {
      const requestLine = (request.lines || []).find((item: any) => Number(item.order_product_link_id) === Number(line.link_id));
      if (requestLine) {
        return {
          label: SUPPLY_STATUS_LABELS[requestLine.status] || requestLine.status,
          requestId: request.id,
          status: requestLine.status,
        };
      }
    }
    return null;
  };

  const createSupplyFromProductLine = async (line: ProductLine, intent: 'order' | 'reserve') => {
    if (!order.value?.id) return;
    if (!line.product_id || !productLines.value.includes(line)) return;
    const original = line.editor?.original;
    if (original && (line.product_id !== original.product_id || line.quantity !== original.quantity)) {
      setToast('Сначала завершите изменение товара кнопкой «Готово».', 'error');
      return;
    }
    if (!line.link_id) {
      setToast('Сначала сохраните заказ, чтобы создать поставку по строке.', 'error');
      return;
    }
    supplyActionLoadingLineId.value = line.link_id;
    try {
      await api.createSupplyRequestFromOrderLines({
        order_product_link_ids: [line.link_id],
        intent,
      });
      setToast(intent === 'reserve' ? 'Строка отправлена в бронирование.' : 'Строка добавлена в поставки.');
      await loadOrderSupplyRequests(order.value.id);
    } catch (error) {
      setToast(`Не удалось создать поставку: ${getApiErrorMessage(error)}`, 'error');
    } finally {
      supplyActionLoadingLineId.value = null;
    }
  };

  const isCurrentSearch = (row: ProductLine, query: string, requestId: number) => (
    requestId === productSearchRequestId && activeProductRow.value === row
    && activeSuggestionIndex.value !== null && activeProductQuery === query
  );
  const debouncedLoadProductOptions = useDebounceFn(async (query: string, requestId: number, row: ProductLine) => {
    if (!isCurrentSearch(row, query, requestId)) return;
    try {
      const response = await api.searchOrderProducts(query, 20);
      if (!isCurrentSearch(row, query, requestId)) return;
      let options = Array.isArray(response) ? response.map(mapSmartSearchItemToOption) : [];
      if (searchInStock.value) {
        options = options.filter((option) => (
          option.vitebsk_qty > 0
          || option.minsk_qty > 0
          || option.availability_status === 'check_availability'
        ));
      }
      productOptions.value = options;
      rememberProductOptions(options);
    } catch (error) {
      if (isCurrentSearch(row, query, requestId)) {
        setToast(`Ошибка поиска товаров: ${getApiErrorMessage(error)}`, 'error');
      }
    } finally {
      if (isCurrentSearch(row, query, requestId)) productLookupLoading.value = false;
    }
  }, 400);
  const onProductChanged = (index: number, applyCatalogPrice = false) => {
    const row = productLines.value[index];
    if (!row) return;
    const selected = productLookupById.value[row.product_id];
    if (!selected) return;
    row.product_query = selected.title;
    if (applyCatalogPrice) row.price = selected.price;
  };

  const requestProductOptions = (row: ProductLine, query: string) => {
    activeProductRow.value = row;
    activeProductQuery = query;
    productSearchRequestId += 1;
    productOptions.value = [];
    productLookupLoading.value = query.length >= 2;
    if (query.length >= 2) debouncedLoadProductOptions(query, productSearchRequestId, row);
  };

  const onProductQueryInput = (index: number, previewQuery?: string) => {
    const row = productLines.value[index];
    if (!row) return;
    // The full-window mobile search previews candidates without modifying the line
    // until the user chooses a result or explicitly keeps their manual title.
    if (previewQuery === undefined) {
      if (row.product_id) pricedProductByRow.set(row, row.product_id);
      row.product_id = 0;
      row.catalog_price = null;
      row.product_country = null;
      row.product_logistics_components = [];
      row.logistics_components = null;
    }
    requestProductOptions(row, (previewQuery ?? row.product_query).trim());
  };

  watch(searchInStock, () => {
    const row = activeProductRow.value;
    if (row && activeProductQuery !== null && activeSuggestionIndex.value !== null) {
      requestProductOptions(row, activeProductQuery);
    }
  });

  const onProductInputBlur = (index: number) => {
    const row = productLines.value[index];
    const requestId = productSearchRequestId;
    window.setTimeout(() => {
      if (row && activeProductRow.value === row && requestId === productSearchRequestId) clearProductLookup();
    }, 120);
  };

  const onProductInputFocus = (index: number) => {
    const row = productLines.value[index];
    if (row && activeProductRow.value !== row) {
      clearProductLookup();
      activeProductRow.value = row;
    }
  };

  const stopProductLookup = (index: number) => {
    if (activeSuggestionIndex.value === index) clearProductLookup();
  };

  const selectProductForLine = (index: number, option: ProductOption) => {
    const row = productLines.value[index];
    if (!row) return;
    const original = row.editor?.original as ProductLine | null | undefined;
    const pricedProductId = row.product_id || pricedProductByRow.get(row);
    if (pricedProductId !== option.id) {
      row.price = original?.product_id === option.id ? original.price : option.price;
    }
    row.product_id = option.id;
    row.product_query = option.title;
    row.client_description = buildKnownProductClientDescription(option) || null;
    row.product_country = getProductCountryFromSpecs(option.specs);
    row.product_logistics_components = normalizeProductLogisticsTemplate(option.specs?.logistics_components);
    row.logistics_components = null;
    row.cost = option.cost ?? 0;
    rememberProductOption(option);
    clearProductLookup();
    onProductChanged(index, false);
  };

  const fillProductClientDescription = createOrderProductDescriptionFiller({
    order, productLines, productLookupById, mapSmartSearchItemToOption, rememberProductOption, setToast,
  });

  const openSelectedProduct = (index: number) => {
    const row = productLines.value[index];
    if (!row?.product_id) return;
    persistDraft();
    const returnTo = `${window.location.pathname}${window.location.search}`;
    const query = new URLSearchParams({
      editProductId: String(row.product_id),
      editProductQuery: row.product_query || '',
      returnTo,
    });
    window.history.pushState({}, '', `/manager/products?${query.toString()}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
  };

  const addProductLine = () => {
    productLines.value.push({
      editor: { original: null },
      link_id: null,
      product_id: 0,
      product_query: '',
      client_description: null,
      quantity: 1,
      price: 0,
      cost: 0,
      product_country: null,
      product_logistics_components: [],
      logistics_components: null,
    });
  };

  const addServiceLine = () => {
    serviceLines.value.push({ editor: { original: null }, title: '', quantity: 1, price: 0, cost: 0, service_id: null });
    editingServiceLineIndex.value = serviceLines.value.length - 1;
  };

  const addServiceTariff = (option: ManagerQuickTariffResponse) => {
    addServiceLine();
    selectServiceTariffForLine(serviceLines.value.length - 1, option);
    delete serviceLines.value[serviceLines.value.length - 1]!.editor;
    editingServiceLineIndex.value = null;
  };

  const appendEstimateLines = (lines: Array<{ service_id?: number | null; title: string; quantity: number; price: number; cost?: number | null }>) => {
    serviceLines.value.push(...lines.map((line) => ({
      service_id: line.service_id ?? null,
      title: line.title || 'Услуга',
      quantity: Math.max(1, Number(line.quantity || 1)),
      price: Number(line.price || 0),
      cost: Number(line.cost || 0),
    })));
  };

  const addCreatedEstimate = (id: number, lines: Array<{ service_id?: number | null; title: string; quantity: number; price: number; cost?: number | null }>) => {
    appendEstimateLines(lines);
    setToast(`Смета #${id} сохранена и добавлена в заказ`);
  };

  const onServiceTitleInput = (index: number) => {
    const row = serviceLines.value[index];
    if (!row) return;
    activeServiceSuggestionIndex.value = index;
    row.service_id = null;
  };

  const onServiceTitleFocus = (index: number) => {
    activeServiceSuggestionIndex.value = index;
  };

  const onServiceTitleBlur = (index: number) => {
    window.setTimeout(() => {
      if (activeServiceSuggestionIndex.value === index) activeServiceSuggestionIndex.value = null;
    }, 120);
  };

  const selectServiceTariffForLine = (index: number, option: ManagerQuickTariffResponse, quantity?: number) => {
    const row = serviceLines.value[index];
    if (!row) return;
    applyTariffTemplateToLine(row, option);
    if (quantity != null) row.quantity = Math.max(1, Math.trunc(quantity));
    activeServiceSuggestionIndex.value = null;
    serviceTariffOptions.value = [];
  };

  const setServiceLineDescriptionMode = async (index: number, mode: ServiceDescriptionMode) => {
    const row = serviceLines.value[index];
    if (!row) return;
    await replaceLineDescription(row, mode, () => confirmDialog({
      title: 'Заменить изменённое название?',
      description: 'Текст был отредактирован вручную. При замене эти изменения будут потеряны.',
      confirmText: mode === 'full' ? 'Заменить на подробное' : 'Заменить на краткое',
      variant: 'warning',
    }));
  };

  const loadEstimateOptions = async () => {
    estimateOptionsLoading.value = true;
    try {
      const response = await api.listManagerServiceEstimates(1, 100);
      estimateOptions.value = response.items;
      if (!response.items.length) {
        selectedEstimateId.value = null;
        return;
      }
      if (!response.items.some((item) => item.id === selectedEstimateId.value)) selectedEstimateId.value = null;
    } catch (error) {
      console.warn('Failed to load service estimates', error);
      estimateOptions.value = [];
      selectedEstimateId.value = null;
    } finally {
      estimateOptionsLoading.value = false;
    }
  };

  const toggleEstimateImport = async () => {
    showEstimateImport.value = !showEstimateImport.value;
    if (showEstimateImport.value && !estimateOptions.value.length && !estimateOptionsLoading.value) {
      await loadEstimateOptions();
    }
  };

  const applyEstimateToServices = async () => {
    const estimateId = Number(selectedEstimateId.value);
    if (!Number.isFinite(estimateId) || estimateId <= 0) {
      setToast('Выберите смету для добавления', 'error');
      return;
    }
    importingEstimate.value = true;
    try {
      const response = await api.getManagerServiceEstimateOrderLines(
        estimateId,
        estimateImportMode.value,
        serviceDescriptionMode.value,
      );
      if (!response.services.length) {
        setToast('В выбранной смете нет строк', 'error');
        return;
      }
      const mappedLines = response.services;
      appendEstimateLines(mappedLines);
      showEstimateImport.value = false;
      setToast(response.mode === 'collapsed'
        ? `Смета #${response.estimate_id} добавлена одной строкой`
        : `Смета #${response.estimate_id} добавлена: ${mappedLines.length} строк`);
    } catch (error) {
      setToast(`Ошибка импорта сметы: ${getApiErrorMessage(error)}`, 'error');
    } finally {
      importingEstimate.value = false;
    }
  };

  const removeProductLine = async (index: number) => {
    const line = productLines.value[index];
    if (!line) return;
    if (line.editor?.original !== null && !await confirmDialog({ title: 'Удалить товар из предложения?', description: line.product_query, confirmText: 'Удалить', variant: 'danger' })) return;
    const currentIndex = productLines.value.indexOf(line);
    if (currentIndex < 0) return;
    if (activeProductRow.value === line) clearProductLookup();
    productLines.value.splice(currentIndex, 1);
  };

  const editInstallationLine = (index: number, displayIndex = 0, draft = false) => {
    const manual = manualInstallationLines(serviceLines.value, index, displayIndex, draft);
    serviceLines.value = manual.lines;
    editingServiceLineIndex.value = manual.index;
  };

  const removeServiceLine = async (index: number, displayIndex = 0) => {
    const selectedLine = serviceLines.value[index];
    if (!selectedLine) return;
    if ((selectedLine.editor?.original !== null || selectedLine.editor?.group) && !await confirmDialog({ title: 'Удалить услугу из предложения?', confirmText: 'Удалить', variant: 'danger' })) return;
    const currentIndex = serviceLines.value.indexOf(selectedLine);
    if (currentIndex < 0) return;
    const manual = manualInstallationLines(serviceLines.value, currentIndex, displayIndex);
    serviceLines.value = manual.lines;
    serviceLines.value.splice(manual.index, 1);
    editingServiceLineIndex.value = null;
    if (activeServiceSuggestionIndex.value === index) {
      activeServiceSuggestionIndex.value = null;
      serviceTariffOptions.value = [];
    }
  };

  const buildLinesPayload = (proposalId: number | null) => ({
    products: committedLines(productLines.value).map((line) => ({
      product_id: line.product_id || null,
      ...(!line.product_id ? { title: line.product_query.trim() } : {}),
      client_description: line.client_description?.trim() || null,
      quantity: Math.trunc(Number(line.quantity) || 0),
      price: Math.round(Number(line.price) || 0),
      cost: (!line.cost && line.cost !== 0) ? null : toIntegerMoney(line.cost),
      logistics_components: normalizeOrderLogisticsComponents(line.logistics_components),
      link_id: line.link_id ?? null,
      proposal_id: proposalId,
    })),
    services: committedLines(serviceLines.value).map((line) => ({
      link_id: line.link_id ?? null,
      service_id: line.service_id ?? null,
      title: line.title,
      ...(line.description !== undefined && !line.installation_estimate_revision_id
        ? { description: line.description?.trim() || null } : {}),
      ...(line.unit !== undefined && !line.installation_estimate_revision_id ? { unit: line.unit?.trim() || null } : {}),
      quantity: Math.trunc(Number(line.quantity) || 0),
      price: Number(line.price || 0),
      cost: (!line.cost && line.cost !== 0) ? null : Number(line.cost),
      proposal_id: proposalId,
    })),
  });

  const validServiceMoney = (value: number) => {
    const cents = Math.round(value * 100);
    return Number.isFinite(value) && value >= 0 && Number.isSafeInteger(cents)
      && Math.abs(value * 100 - cents) < 1e-7;
  };

  const validOptionalServiceMoney = (value: unknown) => value == null || value === ''
    || (typeof value === 'number' && validServiceMoney(value));

  const validateLines = () => {
    if (committedLines(productLines.value).some((line) => line.quantity <= 0)) return 'Количество товара должно быть больше 0';
    if (committedLines(productLines.value).some((line) => line.price < 0)) return 'Цена товара не может быть отрицательной';
    if (committedLines(productLines.value).some((line) => !line.product_query.trim())) return 'Для товара укажите название';
    if (committedLines(productLines.value).some((line) => (line.client_description?.length || 0) > 2_000)) return 'Описание товара для клиента не может быть длиннее 2000 символов';
    if (committedLines(serviceLines.value).some((line) => line.quantity <= 0)) return 'Количество услуги должно быть больше 0';
    if (committedLines(serviceLines.value).some((line) => !validServiceMoney(line.price))) return 'Цена услуги должна быть указана с точностью до копейки';
    if (committedLines(serviceLines.value).some((line) => !validOptionalServiceMoney(line.cost))) return 'Себестоимость услуги должна быть указана с точностью до копейки';
    if (committedLines(serviceLines.value).some((line) => !line.title?.trim())) return 'Для услуги укажите название';
    if (committedLines(serviceLines.value).some((line) => (line.description?.length || 0) > 10_000)) return 'Описание услуги не может быть длиннее 10000 символов';
    return '';
  };

  const currentLinesSnapshot = (activeProposalId: number | null) => JSON.stringify({
    activeProposalId,
    products: committedLines(productLines.value).map((line) => ({
      link_id: line.link_id ?? null,
      product_id: Number(line.product_id || 0),
      product_query: String(line.product_query || '').trim(),
      client_description: String(line.client_description || '').trim() || null,
      quantity: Number(line.quantity || 0),
      price: Number(line.price || 0),
      cost: Number(line.cost || 0),
      product_country: line.product_country || null,
      product_logistics_components: line.product_logistics_components || [],
      logistics_components: line.logistics_components || null,
    })),
    services: committedLines(serviceLines.value).map((line) => ({
      link_id: line.link_id ?? null,
      service_id: line.service_id ?? null,
      title: String(line.title || '').trim(),
      description: String(line.description || '').trim() || null,
      unit: String(line.unit || '').trim() || null,
      quantity: Number(line.quantity || 0),
      price: Number(line.price || 0),
      cost: Number(line.cost || 0),
    })),
  });

  const loadLines = (products: OrderProductLineResponse[], services: OrderServiceLineResponse[]) => {
    editingServiceLineIndex.value = null;
    productLines.value = products.map(mapProductLineFromResponse);
    serviceLines.value = services.map(mapServiceLineFromResponse);
  };

  const resetLookupState = () => {
    productLookupById.value = {};
    syncProductLookupFromLines();
    clearProductLookup();
    serviceTariffOptions.value = [];
    activeServiceSuggestionIndex.value = null;
    serviceTariffLookupLoading.value = false;
  };

  return {
    activeServiceSuggestionIndex,
    activeSuggestionIndex,
    addProductLine,
    addServiceLine,
    addServiceTariff,
    addCreatedEstimate,
    appendEstimateLines,
    applyEstimateToServices,
    applyTariffTemplateToLine,
    buildLinesPayload,
    createSupplyFromProductLine,
    currentLinesSnapshot,
    editingServiceLineIndex,
    editInstallationLine,
    estimateImportMode,
    estimateOptions,
    estimateOptionsLoading,
    estimateSearchQuery,
    fillProductClientDescription,
    importingEstimate,
    loadEstimateOptions,
    loadLines,
    loadOrderSupplyRequests,
    margin,
    onProductInputBlur,
    onProductInputFocus,
    onProductQueryInput,
    stopProductLookup,
    onServiceTitleBlur,
    onServiceTitleFocus,
    onServiceTitleInput,
    openSelectedProduct,
    productLines,
    productLookupById,
    productLookupLoading,
    productOptions,
    removeProductLine,
    removeServiceLine,
    resetLookupState,
    searchInStock,
    selectProductForLine,
    selectServiceTariffForLine,
    selectedEstimateId,
    serviceDescriptionMode,
    serviceLines,
    serviceTariffLookupLoading,
    serviceTariffOptions,
    setDefaultServiceDescriptionMode,
    setServiceLineDescriptionMode,
    showEstimateImport,
    supplyActionLoadingLineId,
    supplyBadgeForLine,
    syncProductLookupFromLines,
    toggleEstimateImport,
    total,
    validateLines,
  };
};
