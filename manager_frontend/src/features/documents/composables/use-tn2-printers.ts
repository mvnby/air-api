import { computed, ref } from 'vue';
import { useStorage } from '@vueuse/core';
import { managerSession } from '../../../services/manager-session';
import { validOffset, type PrinterOffset } from '../model/tn2-print';

type Printer = PrinterOffset & { name: string };
type Preferences = { selected: number; printers: Printer[] };

export function useTn2Printers() {
  const storageError = ref(false);
  const scope = computed(() => {
    const user = managerSession.auth.value;
    return `kitlane:tn2:printers:v1:${user?.tenant_id}:${user?.staff_user_id ?? user?.username}`;
  });
  const defaults = (): Preferences => ({ selected: 0, printers: [{ name: 'Основной', x: 0, y: 0 }] });
  const settings = useStorage<Preferences>(scope, defaults, undefined, {
    onError: () => { storageError.value = true; },
    serializer: {
      write: JSON.stringify,
      read: raw => {
        const data = JSON.parse(raw);
        if (!Array.isArray(data?.printers) || !Number.isInteger(data.selected) || !data.printers[data.selected]
          || !data.printers.every((p: Printer) => typeof p?.name === 'string' && validOffset(p.x) && validOffset(p.y))) {
          return defaults();
        }
        return data;
      },
    },
  });
  const printer = computed(() => settings.value.printers[settings.value.selected]!);
  const add = (name: string) => {
    if (!name.trim() || settings.value.printers.some(p => p.name === name.trim())) return;
    settings.value.selected = settings.value.printers.push({ name: name.trim(), x: 0, y: 0 }) - 1;
  };
  return { settings, printer, add, storageError };
}
