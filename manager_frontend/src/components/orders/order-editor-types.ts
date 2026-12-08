import type { ServiceDescriptionLine } from './service-description-mode';

export type ProductOption = {
  id: number;
  title: string;
  price: number;
  main_image?: string | null;
  search_features?: import('../../client').ProductSearchFeatures | null;
  min_cost_byn?: number | null;
  recommended_price_byn?: number | null;
  catalog_price_known?: boolean;
  cost?: number;
  product_kind?: string;
  is_inverter: boolean;
  power_cooling: number | null;
  availability_status: string;
  vitebsk_qty: number;
  minsk_qty: number;
  specs?: Record<string, any>;
};

export type LogisticsComponentKind = 'indoor' | 'outdoor' | 'accessory' | 'other';

export type ProductLogisticsTemplateComponent = {
  title: string;
  country?: string | null;
  unit?: string | null;
  quantity_per_parent?: number | null;
  price_weight?: number | null;
  kind?: LogisticsComponentKind | null;
};

export type OrderLogisticsComponent = {
  title: string;
  country?: string | null;
  unit: string;
  quantity_per_parent: number;
  unit_price: number;
  kind?: LogisticsComponentKind | null;
};

export type ProductLine = {
  editor?: { original: Omit<ProductLine, 'editor'> | null };
  link_id?: number | null;
  product_id: number;
  product_query: string;
  client_description?: string | null;
  catalog_price?: number | null;
  quantity: number;
  price: number;
  cost: number;
  product_country?: string | null;
  product_logistics_components?: ProductLogisticsTemplateComponent[];
  logistics_components?: OrderLogisticsComponent[] | null;
};

export type ServiceLine = ServiceDescriptionLine;

export type OrderDrawerDraftScope = {
  tenantId: number;
  account: string;
  storefrontId: number | null;
  storefrontSlug: string | null;
};

export type OrderDrawerDraft = {
  productLines: ProductLine[];
  serviceLines: ServiceLine[];
  scope?: OrderDrawerDraftScope;
  formDraft?: Record<string, unknown>;
  version?: 2;
  orderId?: number;
  proposalId?: number | null;
  baseForm?: Record<string, unknown>;
  baseLines?: { products: unknown[]; services: unknown[] };
  linesDraft?: { products: unknown[]; services: unknown[] };
  resolutions?: import('./order-draft-merge').DraftChoices;
};
