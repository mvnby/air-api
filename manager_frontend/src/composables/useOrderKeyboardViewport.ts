import { computed, onMounted, onScopeDispose, ref, shallowRef, watch, type InjectionKey, type Ref } from 'vue';

const KEYBOARD_HEIGHT_DIFFERENCE_PX = 120;
const editable = 'input:not([type="checkbox"]):not([type="radio"]), textarea, [contenteditable="true"]';

export const orderLineKeyboardFooterKey: InjectionKey<{
  activeForm: Readonly<Ref<HTMLElement | null>>;
  target: Readonly<Ref<HTMLElement | null>>;
}> = Symbol('order-line-keyboard-footer');

/** Keep geometry stable from keyboard opening until its viewport actually restores. */
export function useOrderKeyboardViewport(workspace: Ref<HTMLElement | null>, scope?: () => unknown, isPage = () => false) {
  const mobile = ref(window.innerWidth <= 767);
  const mobilePage = computed(() => mobile.value && isPage() && Boolean(workspace.value));
  watch(mobilePage, (active, _, onCleanup) => {
    if (!active) return;
    const meta = document.querySelector<HTMLMetaElement>('meta[name="viewport"]');
    if (!meta || !meta.hasAttribute('content')) return;
    const original = meta.content;
    const directives = original.split(',').filter(part => !/^\s*interactive-widget\s*=/i.test(part));
    const applied = [...directives, ' interactive-widget=resizes-content'].join(',');
    meta.content = applied;
    onCleanup(() => {
      if (meta.content === applied) meta.content = original;
    });
  }, { immediate: true, flush: 'sync' });
  const maxHeight = ref<string>();
  const keyboardOpen = ref(false);
  const activeForm = shallowRef<HTMLElement | null>(null);
  const lineKeyboardOpen = computed(() => activeForm.value !== null);
  // Touch can open the IME without any observable viewport change. In that
  // case dock only the line actions; leave keyboard and viewport state alone.
  const touchedForm = shallowRef<HTMLElement | null>(null);
  const footerForm = computed(() => activeForm.value ?? touchedForm.value);
  let layoutWidth = 0;
  let restingHeight = 0;
  let removalObserver: MutationObserver | null = null;
  const clearTouch = () => {
    removalObserver?.disconnect();
    removalObserver = null;
    touchedForm.value = null;
  };
  let touchEntry = false;
  const dockTouchedForm = (form: HTMLElement) => {
    if (touchedForm.value === form || !workspace.value) return;
    clearTouch();
    touchedForm.value = form;
    removalObserver = new MutationObserver(() => {
      if (!workspace.value?.contains(form)) clearTouch();
    });
    removalObserver.observe(workspace.value, { childList: true, subtree: true });
  };
  const onPointerDown = (event: PointerEvent) => {
    const target = event.target;
    touchEntry = false;
    if (!(target instanceof Element) || !workspace.value?.contains(target)
      || event.pointerType !== 'touch' || window.innerWidth > 767) return;
    const form = target.matches(editable) && target.closest<HTMLElement>('.order-line-form');
    if (form) dockTouchedForm(form);
    // The add/edit button focuses the first field programmatically after render.
    touchEntry = Boolean(target.closest('[data-order-usage="order_product_add"], [data-order-usage="order_product_edit"], [data-order-usage="order_service_add"], [data-order-usage="order_service_edit"]'));
  };
  const onFocusIn = (event: FocusEvent) => {
    const target = event.target;
    if (target instanceof Element) {
      const form = target.matches(editable) && target.closest<HTMLElement>('.order-line-form');
      if (touchEntry && form && workspace.value?.contains(form)) {
        dockTouchedForm(form);
        touchEntry = false;
      } else if (!touchedForm.value?.contains(target) && !target.closest('[data-line-editor-actions]')) {
        clearTouch();
      }
    }
    update();
  };
  const onKeyDown = () => { touchEntry = false; };
  const viewportHeight = ref(0);
  let frame = 0;
  let observer: ResizeObserver | null = null;

  const reset = () => {
    cancelAnimationFrame(frame);
    frame = 0;
    keyboardOpen.value = false;
    activeForm.value = null;
    maxHeight.value = undefined;
  };
  const revealFocusedField = () => {
    frame = 0;
    const viewport = window.visualViewport;
    const root = workspace.value;
    const field = document.activeElement;
    if (!keyboardOpen.value || !viewport || !(field instanceof HTMLElement)
      || !root?.contains(field) || !field.matches(editable)) return;
    // Full-window search stays at the visual viewport edge, not the order scrollport.
    if (field.closest('[data-order-mobile-search-active]')) return;
    const scroll = field.closest<HTMLElement>('[data-order-scroll]');
    if (!scroll) return;
    const area = scroll.getBoundingClientRect();
    const actions = field.closest('.order-line-form')?.parentElement
      ?.querySelector<HTMLElement>('[data-line-editor-actions]')?.getBoundingClientRect();
    const top = Math.max(area.top, viewport.offsetTop) + 8;
    const bottom = Math.min(area.bottom, viewport.offsetTop + viewport.height,
      actions && actions.bottom > top && actions.top < area.bottom ? actions.top : area.bottom) - 8;
    if (bottom <= top) return;
    const box = field.getBoundingClientRect();
    const suggestion = field.parentElement?.querySelector<HTMLElement>('[data-line-suggestions] button');
    const revealBottom = suggestion && window.matchMedia('(max-width: 767px)').matches
      ? Math.min(suggestion.getBoundingClientRect().bottom, box.top + bottom - top)
      : box.bottom;
    const delta = box.top < top || box.height > bottom - top
      ? box.top - top : revealBottom > bottom ? revealBottom - bottom : 0;
    if (Math.abs(delta) > 1) scroll.scrollTop += delta;
  };
  const scheduleReveal = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(revealFocusedField);
  };
  const update = () => {
    const viewport = window.visualViewport;
    const root = workspace.value;
    const field = document.activeElement;
    mobile.value = window.innerWidth <= 767;
    const editing = field instanceof HTMLElement && Boolean(root?.contains(field)) && field.matches(editable);
    const line = editing ? field.closest<HTMLElement>('.order-line-form') : null;
    if (layoutWidth !== window.innerWidth) {
      layoutWidth = window.innerWidth;
      restingHeight = window.innerHeight;
      clearTouch();
    }
    const layoutResized = window.innerWidth <= 767 && (line || activeForm.value)
      && restingHeight - window.innerHeight > KEYBOARD_HEIGHT_DIFFERENCE_PX;
    if (!editing && !keyboardOpen.value) restingHeight = window.innerHeight;
    if (!viewport || !root || viewport.scale !== 1 || viewport.height <= 0
      || (!layoutResized && window.innerHeight - viewport.height <= KEYBOARD_HEIGHT_DIFFERENCE_PX)) {
      if (keyboardOpen.value) clearTouch();
      reset();
      return;
    }
    // A button/BODY focusout does not mean the OS has finished dismissing the
    // keyboard. Releasing here moves a touched action before its click arrives.
    if (editing) {
      keyboardOpen.value = true;
      activeForm.value = field.closest<HTMLElement>('.order-line-form');
    }
    if (!keyboardOpen.value) return;
    viewportHeight.value = viewport.height;
    const browserSized = mobilePage.value && layoutResized && Math.abs(window.innerHeight - viewport.height) <= 1 && viewport.offsetTop === 0;
    maxHeight.value = browserSized ? undefined : `${Math.max(0, viewport.height + viewport.offsetTop - root.getBoundingClientRect().top)}px`;
    scheduleReveal();
  };

  watch(workspace, (root, previous) => {
    previous?.removeEventListener('input', update);
    reset();
    clearTouch();
    layoutWidth = window.innerWidth;
    restingHeight = window.innerHeight;
    root?.addEventListener('input', update);
    observer?.disconnect();
    if (root && typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(scheduleReveal);
      observer.observe(root);
      const scroll = root.querySelector('[data-order-scroll]');
      if (scroll) observer.observe(scroll);
    }
  }, { immediate: true, flush: 'post' });
  watch(activeForm, (form, previous) => {
    if (previous) observer?.unobserve(previous);
    if (form) observer?.observe(form);
  }, { flush: 'post' });
  if (scope) watch(scope, () => { reset(); clearTouch(); }, { flush: 'sync' });
  onMounted(() => {
    window.visualViewport?.addEventListener('resize', update);
    window.visualViewport?.addEventListener('scroll', update);
    window.addEventListener('resize', update);
    // The browser can scroll the document to the focused field without changing visualViewport.offsetTop.
    window.addEventListener('scroll', update, { passive: true });
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('focusin', onFocusIn);
    document.addEventListener('focusout', update);
  });
  onScopeDispose(() => {
    reset();
    observer?.disconnect();
    window.visualViewport?.removeEventListener('resize', update);
    window.visualViewport?.removeEventListener('scroll', update);
    window.removeEventListener('resize', update);
    window.removeEventListener('scroll', update);
    clearTouch();
    document.removeEventListener('pointerdown', onPointerDown, true);
    document.removeEventListener('keydown', onKeyDown);
    document.removeEventListener('focusin', onFocusIn);
    document.removeEventListener('focusout', update);
    workspace.value?.removeEventListener('input', update);
  });
  return {
    keyboardOpen,
    lineKeyboardOpen,
    activeForm,
    footerForm,
    keyboardStyle: computed(() => ({
      maxHeight: maxHeight.value,
      '--order-visible-height': maxHeight.value,
      '--order-line-suggestions-height': lineKeyboardOpen.value ? `${Math.min(240, Math.max(88, viewportHeight.value * 0.4))}px` : undefined,
      '--order-line-field-max-height': lineKeyboardOpen.value ? `${Math.max(64, viewportHeight.value * 0.35)}px` : undefined,
    })),
  };
}
