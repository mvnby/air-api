<script setup lang="ts">
import { ArrowUpRight, ChevronDown, ChevronUp, GripVertical, Pencil, Plus, Star, Trash2 } from 'lucide-vue-next';
import { useCatalogAccess } from "../../composables/useCatalogAccess";
const { canDeleteCatalog } = useCatalogAccess();
import type { ManagerBrand, ManagerBrandSeries } from "../../api";

const props = defineProps<{
  brand: ManagerBrand;
  items: ManagerBrandSeries[];
  loading: boolean;
  error: string;
  reordering: boolean;
  reorderDisabled: boolean;
  featuredSeriesId: number | null;
  draggedId: number | null;
  dropTargetId: number | null;
  expandedIds: Set<number>;
}>();

const emit = defineEmits<{
  create: [];
  edit: [series: ManagerBrandSeries];
  delete: [series: ManagerBrandSeries];
  openProducts: [series: ManagerBrandSeries];
  toggleFeatured: [series: ManagerBrandSeries];
  toggleExpanded: [seriesId: number];
  toggleFromCard: [series: ManagerBrandSeries];
  dragStart: [event: DragEvent, series: ManagerBrandSeries];
  dragOver: [event: DragEvent, series: ManagerBrandSeries];
  dragLeave: [seriesId: number];
  drop: [series: ManagerBrandSeries];
  dragEnd: [];
}>();

const isExpanded = (seriesId: number) => props.expandedIds.has(seriesId);
const hasDetails = (series: ManagerBrandSeries) =>
  Boolean(
    series.tagline ||
    series.short_description ||
    series.description ||
    series.hero_image ||
    series.gallery_images?.length ||
    series.brand_features?.length ||
    series.content_blocks?.length ||
    series.footnotes?.length ||
    series.seo_title ||
    series.seo_description ||
    series.source_url,
  );
const onCardClick = (series: ManagerBrandSeries) => {
  if (hasDetails(series)) emit("toggleFromCard", series);
};
const productLabel = (count: number | undefined) => {
  const value = Math.max(0, Number(count) || 0);
  const mod100 = value % 100;
  const mod10 = value % 10;
  const noun =
    mod100 >= 11 && mod100 <= 14
      ? "товаров"
      : mod10 === 1
        ? "товар"
        : mod10 >= 2 && mod10 <= 4
          ? "товара"
          : "товаров";
  return `${value} ${noun}`;
};
</script>

<template>
  <div
    class="mx-3 my-3 rounded-2xl border border-brand-100 bg-white p-4 shadow-sm dark:border-brand-900/60 dark:bg-slate-900"
  >
    <div
      class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between"
    >
      <div class="min-w-0">
        <p
          class="text-xs font-bold uppercase tracking-[0.18em] text-brand-600 dark:text-brand-300"
        >
          Серии бренда
        </p>
        <h2 class="text-lg font-bold text-gray-900 dark:text-white">
          {{ brand.title }}
        </h2>
        <p
          v-if="brand.description"
          class="mt-1 max-w-4xl text-sm text-gray-500 dark:text-slate-400"
        >
          {{ brand.description }}
        </p>
        <p class="mt-1 text-xs text-gray-500 dark:text-slate-400">
          Описания и фичи попадут на брендовые страницы и в блок связанных
          моделей. Порядок меняется перетаскиванием карточек.
        </p>
      </div>
      <div class="flex shrink-0 flex-wrap items-center gap-2">
        <div
          v-if="reordering"
          class="text-xs font-semibold text-brand-600 dark:text-brand-300"
        >
          Сохраняем порядок...
        </div>
        <button
          type="button"
          class="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white transition-all hover:bg-brand-500"
          @click.stop="emit('create')"
        >
          <Plus class="inline-block shrink-0" :size="18" aria-hidden="true" />Новая серия
        </button>
      </div>
    </div>
    <div
      v-if="error"
      class="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900/40 dark:bg-red-900/20 dark:text-red-300"
    >
      {{ error }}
    </div>
    <div v-if="loading" class="py-6 text-sm text-gray-500 dark:text-slate-400">
      Загрузка серий...
    </div>
    <div
      v-else-if="items.length === 0"
      class="mt-3 rounded-xl border border-dashed border-gray-300 px-4 py-8 text-sm text-gray-500 dark:border-slate-700 dark:text-slate-400"
    >
      У бренда пока нет серий. Можно добавить первую вручную.
    </div>
    <div v-else class="mt-3 space-y-2">
      <article
        v-for="series in items"
        :key="series.id"
        class="relative rounded-xl border border-gray-200 bg-slate-50 px-3 py-2.5 pr-20 transition-shadow dark:border-slate-700 dark:bg-slate-900/50 lg:pr-3"
        :class="[
          draggedId === series.id ? 'opacity-50' : '',
          hasDetails(series) ? 'cursor-pointer lg:cursor-default' : '',
        ]"
        :draggable="!reorderDisabled"
        @click="onCardClick(series)"
        @dragstart="emit('dragStart', $event, series)"
        @dragover="emit('dragOver', $event, series)"
        @dragleave="emit('dragLeave', series.id)"
        @drop.prevent="emit('drop', series)"
        @dragend="emit('dragEnd')"
      >
        <span
          v-if="dropTargetId === series.id"
          aria-hidden="true"
          class="pointer-events-none absolute -top-2 left-3 right-3 h-1 rounded-full bg-brand-400 shadow-[0_0_18px] shadow-brand-500/75 dark:bg-brand-300"
        />
        <div
          class="absolute right-2 top-2 z-10 inline-flex items-center gap-1 lg:hidden"
          @click.stop
        >
          <button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-gray-200 bg-white/85 text-gray-600 shadow-sm backdrop-blur hover:text-brand-700 dark:border-slate-700 dark:bg-slate-900/85 dark:text-slate-300 dark:hover:text-brand-200"
            title="Изменить серию"
            aria-label="Изменить серию"
            @click.stop="emit('edit', series)"
          >
            <Pencil class="inline-block shrink-0" :size="18" aria-hidden="true" /></button
          ><button
            type="button"
            class="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-red-200 bg-white/85 text-red-500 shadow-sm backdrop-blur hover:bg-red-50 disabled:opacity-40 dark:border-red-900/60 dark:bg-slate-900/85 dark:hover:bg-red-950/30"
            :disabled="(series.products_count ?? 0) > 0"
            title="Удалить серию"
            aria-label="Удалить серию"
            v-if="canDeleteCatalog" @click.stop="emit('delete', series)"
          >
            <Trash2 class="inline-block shrink-0" :size="18" aria-hidden="true" />
          </button>
        </div>
        <div class="flex flex-col gap-2 lg:flex-row lg:items-center lg:gap-3">
          <div class="flex min-w-0 flex-1 items-start gap-2">
            <button
              type="button"
              class="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-gray-200 text-gray-400 transition-colors dark:border-slate-700 dark:text-slate-500"
              :class="
                reorderDisabled
                  ? 'cursor-not-allowed opacity-40'
                  : 'cursor-grab hover:bg-white hover:text-brand-600 active:cursor-grabbing dark:hover:bg-slate-800 dark:hover:text-brand-300'
              "
              :disabled="reorderDisabled"
              title="Перетащите серию выше или ниже"
              @click.stop
            >
              <GripVertical class="inline-block shrink-0"
                 :size="22" aria-hidden="true" /></button
            ><img
              v-if="series.hero_image"
              :src="series.hero_image"
              :alt="series.title"
              class="h-10 w-10 shrink-0 rounded-lg border border-gray-200 bg-white object-cover dark:border-slate-700"
            />
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
                <h3
                  class="min-w-0 break-words font-bold leading-tight text-gray-900 dark:text-slate-100"
                >
                  {{ series.title }}
                </h3>
                <span
                  class="inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold"
                  :class="
                    series.is_published
                      ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300'
                      : 'bg-gray-100 text-gray-600 dark:bg-slate-700 dark:text-slate-300'
                  "
                  >{{ series.is_published ? "Публичная" : "Скрыта" }}</span
                ><button
                  type="button"
                  class="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 disabled:cursor-not-allowed disabled:opacity-40"
                  :class="
                    series.is_featured
                      ? 'bg-brand-100 text-brand-800 hover:bg-brand-200 dark:bg-brand-900/40 dark:text-brand-100 dark:hover:bg-brand-900/60'
                      : 'text-gray-600 hover:bg-gray-100 dark:text-slate-300 dark:hover:bg-slate-800'
                  "
                  :disabled="
                    featuredSeriesId !== null ||
                    (!series.is_published && !series.is_featured)
                  "
                  :title="
                    featuredSeriesId === series.id
                      ? 'Сохраняем подборку'
                      : !series.is_published && !series.is_featured
                      ? 'Сначала опубликуйте серию'
                      : series.is_featured
                        ? 'Убрать из подборки'
                        : 'Добавить в подборку'
                  "
                  :aria-pressed="series.is_featured"
                  @click.stop="emit('toggleFeatured', series)"
                >
                  <Star :fill="series.is_featured ? 'currentColor' : 'none'" class="inline-block shrink-0" :size="14" aria-hidden="true" />В подборке
                </button
                ><button
                  type="button"
                  class="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-semibold text-brand-700 transition-colors hover:bg-brand-50 hover:text-brand-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 dark:text-brand-300 dark:hover:bg-brand-950/40 dark:hover:text-brand-100"
                  :title="`Показать товары серии ${series.title}`"
                  @click.stop="emit('openProducts', series)"
                >
                  {{ productLabel(series.products_count)
                  }}<ArrowUpRight class="inline-block shrink-0"
                     :size="14" aria-hidden="true" />
                </button>
              </div>
              <p class="text-xs font-mono text-gray-500 dark:text-slate-400">
                {{ series.slug }}
              </p>
              <p
                v-if="series.tagline"
                class="mt-0.5 text-sm font-semibold text-gray-700 dark:text-slate-200"
              >
                {{ series.tagline }}
              </p>
              <p
                v-else-if="series.short_description"
                class="mt-0.5 line-clamp-2 text-sm text-gray-500 dark:text-slate-400"
              >
                {{ series.short_description }}
              </p>
            </div>
          </div>
          <div class="hidden shrink-0 items-center gap-1 lg:inline-flex">
            <button
              v-if="hasDetails(series)"
              type="button"
              class="inline-flex items-center gap-1 rounded border border-gray-200 px-2.5 py-1 text-xs font-semibold hover:bg-white dark:border-slate-700 dark:hover:bg-slate-800"
              :aria-expanded="isExpanded(series.id)"
              @click.stop="emit('toggleExpanded', series.id)"
            >
              <component :is="isExpanded(series.id) ? ChevronUp : ChevronDown" class="inline-block shrink-0" :size="16" aria-hidden="true" />Детали</button
            ><button
              type="button"
              class="rounded border border-gray-200 px-2.5 py-1 text-xs font-semibold hover:bg-white dark:border-slate-700 dark:hover:bg-slate-800"
              @click.stop="emit('edit', series)"
            >
              Изменить</button
            ><button
              type="button"
              class="rounded border border-red-200 px-2.5 py-1 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50"
              :disabled="(series.products_count ?? 0) > 0"
              v-if="canDeleteCatalog" @click.stop="emit('delete', series)"
            >
              Удалить
            </button>
          </div>
        </div>
        <div
          v-if="!isExpanded(series.id)"
          class="mt-2 flex flex-wrap gap-1.5 text-[11px] font-semibold"
        >
          <span
            v-if="series.gallery_images?.length"
            class="rounded-full bg-blue-50 px-2 py-0.5 text-blue-700 dark:bg-blue-950/30 dark:text-blue-200"
            >галерея {{ series.gallery_images.length }}</span
          ><span
            v-if="series.brand_features?.length"
            class="rounded-full bg-indigo-50 px-2 py-0.5 text-indigo-700 dark:bg-indigo-950/30 dark:text-indigo-200"
            >из библиотеки {{ series.brand_features.length }}</span
          ><span
            v-if="series.content_blocks?.length"
            class="rounded-full bg-amber-50 px-2 py-0.5 text-amber-700 dark:bg-amber-950/30 dark:text-amber-200"
            >контент {{ series.content_blocks.length }}</span
          ><span
            v-if="series.seo_title || series.seo_description"
            class="rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700 dark:bg-emerald-950/30 dark:text-emerald-200"
            >SEO</span
          >
        </div>
        <div
          v-if="isExpanded(series.id)"
          class="mt-2 border-t border-gray-200 pt-2 text-sm text-gray-600 dark:border-slate-700 dark:text-slate-300"
        >
          <p
            v-if="series.tagline"
            class="font-semibold text-gray-800 dark:text-slate-100"
          >
            {{ series.tagline }}
          </p>
          <p v-if="series.short_description" class="mt-1">
            {{ series.short_description }}
          </p>
          <p v-if="series.description">{{ series.description }}</p>
          <div
            v-if="series.brand_features?.length"
            class="mt-2 grid gap-1.5 sm:grid-cols-2"
          >
            <div
              v-for="feature in series.brand_features"
              :key="`${series.id}-brand-feature-${feature.id}`"
              class="rounded-lg border border-indigo-100 bg-indigo-50/60 px-2 py-1.5 text-xs dark:border-indigo-900/60 dark:bg-indigo-950/20"
            >
              <span
                class="font-semibold text-indigo-800 dark:text-indigo-100"
                >{{ feature.title }}</span
              >
              <p
                v-if="feature.text"
                class="mt-0.5 line-clamp-2 text-indigo-700/70 dark:text-indigo-200/70"
              >
                {{ feature.text }}
              </p>
            </div>
          </div>
        </div>
      </article>
    </div>
  </div>
</template>
